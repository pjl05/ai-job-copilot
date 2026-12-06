<script setup lang="ts">
/**
 * LeftPanel — v3 左侧简历预览面板（区域框选方案）
 *
 * 职责：
 *   - 从后端拉取简历的 PNG 预览渲染（docx → LibreOffice → PNG + 坐标）
 *   - 用 <img> 保真展示 PNG，叠加 CoordinateOverlay
 *   - 双模式：
 *     · browse：hover/click 已框选区域 → 高亮该区域所有 block（整组联动）
 *     · box：拖框圈定区域 → 选类型 → 绑定 paragraph_indices → 保存
 *   - 首次（regions==null）自动进 box 模式；之后复用持久化区域
 *   - "编辑区域"进 box 增删；"重新框选"全清重框；"完成"PUT 持久化
 *
 * 数据流：
 *   resumeStore.latestResume.id → useDocumentPreview.ensureDocument
 *   → DocumentData { preview_urls, text_blocks, regions }
 *   → useResumeRegions 管理区域状态 + 持久化
 *   → CoordinateOverlay 按 mode 渲染区域矩形 / 拖框
 */
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import axios from 'axios'
import { useResumeStore } from '@/stores/resume'
import { useWorkspaceStore } from '@/stores/workspace'
import { useDocumentPreview } from '@/composables/useDocumentPreview'
import { useResumeRegions } from '@/composables/useResumeRegions'
import { useRegionChatStore } from '@/stores/regionChat'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import { useResumeVersions } from '@/composables/useResumeVersions'
import CoordinateOverlay from './CoordinateOverlay.vue'
import ResumeGenerateProgress from './ResumeGenerateProgress.vue'
import { REGION_TYPES, type RegionTypeMeta, type ResumeRegion, type TextBlockItem, type ParagraphItem } from '@/types/document'

type Rect = { x0: number; y0: number; x1: number; y1: number }

const resumeStore = useResumeStore()
const workspaceStore = useWorkspaceStore()
const regionChatStore = useRegionChatStore()
const resume = computed(() => resumeStore.currentResume)

// displayedResumeId = 当前要在左侧展示的简历 id。
// 分析区使用简历库当前简历；匹配生成过程中可临时切到生成结果预览。
const displayedResumeId = computed(() => {
  if (currentVersionId.value) return currentVersionId.value
  return resume.value?.id ?? null
})

const {
  document: doc,
  loading,
  rendering,
  error,
  ensureDocument,
  reset: resetDocumentPreview,
} = useDocumentPreview()

const {
  currentVersionId,
  generateProgress,
  selectVersion,
} = useResumeVersions()

// 匹配模式：左侧预览展示当前匹配生成的 JD 适配版简历。
// versionId 来自匹配对话的 RESUME_CARD 消息（jobMatchingChatStore.messages）。
const jobMatchingChatStore = useJobMatchingChatStore()


/** 是否处于生成进度模式：简历生成过程中，左侧显示
 *  步骤进度可视化面板（分析需求 → 匹配定位 → 重写内容 → 校验格式 → 生成预览）。
 *  done 后 generateProgress 清空 → 自动切换到 PNG 预览。 */
const isStreamingPreviewMode = computed(() => generateProgress.value?.active === true)

// —— 匹配模式预览联动 ——
// 分析模式：currentVersionId 始终 null → 走原版预览（区域框选/编辑）。
// 匹配模式：左侧展示当前匹配生成的简历版本；
//   - 有 RESUME_CARD 消息 → selectVersion(vid) → 生成版预览
//   - 无匹配记录 / 尚未生成 → 空状态提示（不展示原简历）
const chatMode = computed(() => regionChatStore.chatMode)
const isMatchingMode = computed(() => chatMode.value === 'matching')
const activeJobMatchingId = computed(() => regionChatStore.activeJobMatchingId)
/** 是否可编辑区域：仅分析模式（匹配模式预览只读）。 */
const canEditRegions = computed(() => !isMatchingMode.value)
/** 当前匹配生成的版本 id（取最新一条 RESUME_CARD 消息）。 */
const matchingVersionId = computed(() => {
  if (!isMatchingMode.value) return null
  const cardMsg = [...jobMatchingChatStore.messages]
    .reverse()
    .find((m) => m.kind === 'RESUME_CARD' && m.resume_version_id)
  return cardMsg?.resume_version_id ?? null
})

// 切回分析区时重新测量舞台；匹配生成结果的临时预览由 matchingVersionId 驱动。
watch(chatMode, (mode) => {
  if (mode === 'analysis') {
    // 重新测量舞台尺寸：LeftPanel 可能在匹配模式下挂载，此时 stageRef
    // 不存在（匹配模式走 lp-matching-empty 分支）→ measureStage 无效；
    // 切到分析模式后 stageRef 出现，需要重新测量才能正确设置
    // displayWidth/displayHeight，否则 lp-page 宽高为 0 看不到简历。
    nextTick(() => measureStage())
  }
})
// 匹配模式下版本 id 变化 → 切换预览。
// 仅当 vid 非空时才 selectVersion —— 避免 MatchingPanel 挂载时 reset() 清空 messages
// 导致 matchingVersionId 暂时为 null → selectVersion(null) 清掉已设好的版本预览。
// selectVersion(null) 的清空操作由 tryToggleMode('analysis') 统一处理。
//
// { immediate: true }：LeftPanel 在匹配模式下挂载时（如从信息墙进入后点匹配），
// jobMatchingChatStore.messages 可能已有残留数据（之前加载过的匹配消息），
// matchingVersionId 立即就有值。不加 immediate → watch 不触发 → selectVersion
// 不被调用 → currentVersionId 保持 null → 版本预览不加载 → 左侧显示空状态。
// 加 immediate 后，挂载时若已有 matchingVersionId，立即加载版本预览。
watch(matchingVersionId, (vid) => {
  if (!isMatchingMode.value) return
  if (vid) selectVersion(vid)
}, { immediate: true })

/** 当前生效的预览数据（2026-09-13 里程碑 6：统一走 doc.value，versionPreview 已废弃）。 */
const activePreview = computed(() => doc.value)

// paragraphs/textBlocks 统一从当前预览取；分析区只使用当前独立简历，
// 匹配区生成过程中可临时展示本次生成结果。
const paragraphs = computed(() => activePreview.value?.paragraphs ?? [])
const textBlocks = computed(() => activePreview.value?.text_blocks ?? [])

// —— 区域状态（取代 useResumeSections）——
const {
  regions,
  saving,
  error: rgError,
  setRegions,
  addRegion,
  removeRegion,
  computeParagraphIndices,
  saveRegions,
  clearRegions,
} = useResumeRegions()

// —— 模式机 ——
// browse：查看已框选区域，hover/click 联动高亮
// box：拖框圈定新区域 / 删单个，完成后保存
const mode = ref<'browse' | 'box'>('browse')

// —— 区域联动状态 ——
const hoveredRegionId = ref<string | null>(null)
const selectedRegionId = ref<string | null>(null)
const activeRegionId = computed(() => selectedRegionId.value ?? hoveredRegionId.value)

const activeRegion = computed<ResumeRegion | null>(
  () => regions.value.find((r) => r.id === activeRegionId.value) ?? null,
)

// —— 类型选择浮层（box-created 后弹出）——
const pendingBox = ref<{ page: number; rect: Rect } | null>(null)
const pendingHitCount = computed(() => {
  if (!pendingBox.value) return 0
  return computeParagraphIndices(pendingBox.value.page, pendingBox.value.rect, textBlocks.value).length
})

// —— 分页 ——
const currentPage = ref(0)
const pageBlocks = computed<TextBlockItem[]>(() =>
  textBlocks.value.filter((b) => b.page === currentPage.value),
)

// —— PNG 显示尺寸自适应 ——
const stageRef = ref<HTMLDivElement | null>(null)
const displayWidth = ref(0)
const displayHeight = ref(0)
// 原版/生成版统一取 activePreview 的尺寸（版本预览也有 page_width/page_height）
const pageWidth = computed(() => activePreview.value?.page_width ?? 0)
const pageHeight = computed(() => activePreview.value?.page_height ?? 0)

function measureStage() {
  if (!stageRef.value) return
  const cw = stageRef.value.clientWidth
  if (cw > 0 && pageWidth.value > 0) {
    displayWidth.value = Math.min(cw, pageWidth.value)
    displayHeight.value =
      pageHeight.value > 0 ? displayWidth.value * (pageHeight.value / pageWidth.value) : 0
  }
}

// —— 加载预览 ——
async function load() {
  if (!displayedResumeId.value) {
    error.value = '未找到简历记录'
    return
  }
  // 临时统一：load() 接受 displayedResumeId，确保调用方传对的 id。
  // 内部仍用 const rid = displayedResumeId.value。
  const rid = displayedResumeId.value
  // 进入/切换简历分析前，先清空上一份简历的预览与区域，避免旧框选「乱出现」：
  // useDocumentPreview 是模块级单例，doc 在 ensureDocument 完成前可能仍是
  // 上一份简历的数据（旧 PNG + 旧 regions 会被模板渲染/同步到共享 store）。
  // - resetDocumentPreview()：doc 置 null → 模板走 loading 分支，不再渲染旧预览
  // - setRegions(null)：清空本地区域（新实例初始即为空，此处保险）
  // - syncActiveRegions(null)/selectRow(null)：清空共享 store 的区域/选择，
  //   避免中栏 RegionListPanel / 右栏 RegionChatPanel 残留旧简历的框选
  resetDocumentPreview()
  setRegions(null)
  mode.value = 'box'
  selectedRegionId.value = null
  hoveredRegionId.value = null
  regionChatStore.syncActiveRegions(null)
  regionChatStore.selectRow(null)
  try {
    // 用 displayedResumeId（匹配生成中可临时为新版本 id）拉预览。
    await ensureDocument(rid)
    // 渲染就绪后初始化区域 + 模式：无框选记录（regions 为 null 或空）
    // 进 box 从头框选，有记录则进 browse 直接查看/对话。
    if (doc.value) {
      setRegions(doc.value.regions)
      mode.value =
        !doc.value.regions || doc.value.regions.length === 0 ? 'box' : 'browse'
      // 同步推送到 regionChatStore，使中部区域列表/对话拿到当前文档与上下文。
      regionChatStore.syncDocument(doc.value)
      regionChatStore.syncRegionChats(resume.value?.id)
    }
    await nextTick()
    measureStage()
  } catch {
    // error 已由 composable 写入
  }
}

// 匹配生成目标变化时重载预览。
watch(
  () => displayedResumeId.value,
  (id) => {
    if (id) load()
  },
)

watch(
  () => doc.value?.id,
  () => nextTick(measureStage),
)

// 区域内容编辑回填后 reloadDocument 会更新 doc（同 id、新 updated_at）。
// 重新拉平本地 regions（paragraph_indices/几何已服务端重算）+ 推送到 store
// （中栏区域列表 / 右栏聊天上下文）+ 重测舞台尺寸。
watch(
  () => doc.value?.updated_at,
  () => {
    if (!doc.value) return
    setRegions(doc.value.regions)
    regionChatStore.syncDocument(doc.value)
    nextTick(measureStage)
  },
)

onMounted(() => {
  window.addEventListener('resize', measureStage, { passive: true })
  if (displayedResumeId.value) {
    load()
  } else {
    resumeStore
      .fetchMyResumes()
      .then(() => {
        if (displayedResumeId.value) {
          load()
        } else {
          error.value = '尚未上传简历'
        }
      })
      .catch(() => {
        error.value = '简历信息获取失败'
      })
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', measureStage)
})

// —— 收起 ——
const collapsed = computed(() => workspaceStore.leftCollapsed)
function toggleCollapse() {
  workspaceStore.toggleLeftPanel()
}

// —— 导出简历 —— 调 GET /documents/{resume_id}/export 拿预签名 OSS URL，
// 后端优先返回修改后的 docx（modified_key），回退到原始上传（original_key）。
// 浏览器直接跳转预签名 URL 触发下载，避免大文件经后端中转。
const exporting = ref(false)
// 悬浮气泡提示状态
const hoveredBtn = ref<string | null>(null)
const tipPos = ref<{ left: number; top: number } | null>(null)
const tipText = ref('')
function showBtnTip(btnKey: string, ev: MouseEvent) {
  const tips: Record<string, string> = {
    'edit-box': '点击后你可以对已框选的区域删除并重新框选',
    'rebox': '清空所有已框选区域，从头开始框选',
    'export': '下载当前简历的 docx 文档（含已应用的修改）',
  }
  tipText.value = tips[btnKey] ?? ''
  if (!tipText.value) return
  const target = ev.currentTarget as HTMLElement
  const rect = target.getBoundingClientRect()
  tipPos.value = {
    left: rect.left + rect.width / 2,
    top: rect.bottom + 8,
  }
  hoveredBtn.value = btnKey
}
function hideBtnTip() {
  hoveredBtn.value = null
  tipPos.value = null
}
// 重新框选确认弹窗状态
const showReboxConfirm = ref(false)
// 导出错误弹窗状态
const showExportError = ref(false)
const exportErrorMsg = ref('')

async function exportResume() {
  const rid = resume.value?.id
  if (!rid || exporting.value) return
  exporting.value = true
  try {
    const { data } = await axios.get<{ url: string; filename: string }>(
      `/api/v1/documents/${rid}/export`,
    )
    // 用 <a download> 触发下载（比 window.open 更可控 filename）
    const a = document.createElement('a')
    a.href = data.url
    a.download = data.filename || 'resume.docx'
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    exportErrorMsg.value = err?.response?.data?.detail || err?.message || '导出失败，请重试'
    showExportError.value = true
  } finally {
    exporting.value = false
  }
}

// —— 区域联动事件（来自 CoordinateOverlay / 底部列表）——
// 双向同步到 regionChatStore：regionChatStore.activeRegionId 是跨组件共享的
// 当前激活区域状态，ResumeCenterPanel/RegionListPanel 高亮 + RegionChatPanel
// panelTitle 都从这里读。
function onRegionHover(id: string | null) {
  hoveredRegionId.value = id
  regionChatStore.hoverRegion(id)
}
function onRegionSelect(id: string | null) {
  selectedRegionId.value = selectedRegionId.value === id ? null : id
  if (id) regionChatStore.selectRow(id)
  else regionChatStore.selectRow(null)
}
function onRemoveRegion(id: string) {
  removeRegion(id)
}

// —— 反向同步：regionChatStore.activeRegionId → LeftPanel 本地 hovered/selected
// 这样 RegionListPanel 选中行也能同步让 LeftPanel PNG 矩形高亮。
watch(
  () => regionChatStore.activeRegionId,
  (id) => {
    if (id == null) return
    // 只在不是当前已选/hover 的情况下覆盖，避免循环
    if (hoveredRegionId.value !== id) hoveredRegionId.value = id
  },
)

// —— 拖框完成 → 弹类型选择 ——
function onBoxCreated(page: number, rect: Rect) {
  pendingBox.value = { page, rect }
}

function colorOf(type: ResumeRegion['type']): string {
  return REGION_TYPES.find((m) => m.type === type)?.color ?? '#6b7280'
}

function confirmType(meta: RegionTypeMeta) {
  if (!pendingBox.value) return
  const { page, rect } = pendingBox.value
  const paragraph_indices = computeParagraphIndices(page, rect, textBlocks.value)
  addRegion({
    type: meta.type,
    type_label: meta.label,
    page,
    x0: rect.x0,
    y0: rect.y0,
    x1: rect.x1,
    y1: rect.y1,
    paragraph_indices,
  })
  pendingBox.value = null
}

function cancelType() {
  pendingBox.value = null
}

// —— 模式切换 / 持久化 ——
function enterBoxMode() {
  selectedRegionId.value = null
  hoveredRegionId.value = null
  mode.value = 'box'
}

async function finishBoxMode() {
  if (!displayedResumeId.value) return
  const rid = displayedResumeId.value
  // 2026-09-13 里程碑 6：finishBoxMode 统一走 documents.regions_json
  // （saveRegions），不再区分原版 vs 版本。后端已统一两个端点写同一字段。
  try {
    await saveRegions(rid)
    // 保存成功后立即同步到 regionChatStore，让中栏 RegionListPanel 显示新区域。
    if (doc.value) {
      regionChatStore.syncDocument({ ...doc.value, regions: regions.value })
    } else {
      regionChatStore.syncActiveRegions(regions.value)
    }
    mode.value = 'browse'
    selectedRegionId.value = null
    hoveredRegionId.value = null
    // regionChats 按当前简历上下文重新拉取（ensureChat 时新 chat 已在本地
    // unshift，但 region-chats 列表也需要刷新以反映归属）。
    regionChatStore.syncRegionChats(resume.value?.id)
  } catch {
    // rgError 已写入
  }
}

function onReboxClick() {
  if (!resume.value?.id) return
  showReboxConfirm.value = true
}
function cancelRebox() {
  showReboxConfirm.value = false
}
async function confirmRebox() {
  showReboxConfirm.value = false
  if (!displayedResumeId.value) return
  const rid = displayedResumeId.value
  // 2026-09-13 里程碑 6：confirmRebox 统一走 documents.regions_json。
  try {
    await clearRegions(rid)
    mode.value = 'box'
    selectedRegionId.value = null
    hoveredRegionId.value = null
    // 清空右侧对话上下文（区域列表与AI对话 §三.6 关联清理）
    regionChatStore.selectRow(null)
  } catch {
    // rgError 已写入
  }
}

// 2026-08-09：原 LeftPanel 监听 window 'frume:rebox-all' 事件并调用 reboxAll()。
// 但 reboxAll 函数本身已被移除（功能并入其它入口），且全仓无任何派发方。
// 故删去 addEventListener/onReboxAllEvent/reboxAll() 调用；此处仅保留历史注释。
</script>

<template>
  <aside class="left-panel" :class="{ collapsed }">
    <!-- 顶栏 -->
    <div class="lp-header">
      <div class="lp-header-left">
        <span class="lp-title">简历预览</span>
        <span v-if="canEditRegions && mode === 'box'" class="lp-mode-tag">框选中</span>
        <span v-else-if="canEditRegions && activeRegion" class="lp-active-section">· {{ activeRegion.type_label }}</span>
      </div>
      <div class="lp-header-right">
        <!-- 收起按钮：移到顶栏右侧，避免中线竖条遮挡中间区域列表 -->
        <button
          v-if="!collapsed"
          type="button"
          class="lp-toggle-collapse"
          title="收起左侧简历预览"
          aria-label="收起左侧简历预览"
          @click.stop="toggleCollapse"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <button
          v-if="canEditRegions && mode === 'browse' && regions.length"
          class="lp-act-btn"
          @click="enterBoxMode"
          @mouseenter="showBtnTip('edit-box', $event)"
          @mouseleave="hideBtnTip"
        >
          编辑框选
        </button>
        <button
          v-if="canEditRegions && mode === 'browse' && regions.length"
          class="lp-act-btn danger"
          @click="onReboxClick"
          @mouseenter="showBtnTip('rebox', $event)"
          @mouseleave="hideBtnTip"
        >
          重新框选
        </button>
        <button v-if="canEditRegions && mode === 'box'" class="lp-act-btn primary" :disabled="saving" @click="finishBoxMode">
          {{ saving ? '保存中…' : '完成' }}
        </button>
        <!-- 导出简历：分析区拉预签名 URL 直接触发下载。 -->
        <button
          v-if="canEditRegions && !currentVersionId && mode === 'browse' && resume?.id"
          type="button"
          class="lp-act-btn lp-export-btn"
          :disabled="exporting"
          @click="exportResume"
          @mouseenter="!exporting && showBtnTip('export', $event)"
          @mouseleave="hideBtnTip"
        >{{ exporting ? '导出中…' : '导出简历' }}</button>
      </div>
    </div>

    <!-- 框选模式提示条（仅分析模式） -->
    <div v-if="canEditRegions && mode === 'box' && doc?.status === 'READY'" class="lp-box-hint">
      拖动鼠标圈定区域 → 选择类型 → 完成保存{{ regions.length ? `（已有 ${regions.length} 个区域）` : '' }}
    </div>

    <!-- 匹配模式生成结果只读提示条 -->
    <div v-if="isMatchingMode && currentVersionId" class="lp-version-hint">
      JD 适配版预览（只读）
    </div>

    <!-- 内容区 -->
    <div class="lp-body">
      <!-- ============ 匹配模式空状态（无生成版） ============ -->
      <div v-if="isMatchingMode && !matchingVersionId && !isStreamingPreviewMode && !currentVersionId" class="lp-matching-empty">
        <div class="lp-matching-empty-icon">📄</div>
        <p v-if="!activeJobMatchingId" class="lp-matching-empty-msg">请先去右侧新建一次匹配</p>
        <template v-else>
          <p class="lp-matching-empty-msg">正在生成 JD 适配简历…</p>
          <div class="lp-spinner"></div>
        </template>
      </div>

      <!-- ============ 生成进度模式（步骤进度可视化，完成后切 PNG） ============ -->
      <template v-else-if="isStreamingPreviewMode">
        <ResumeGenerateProgress
          v-if="generateProgress"
          :steps="generateProgress.steps"
          :current-text="generateProgress.currentText"
          :paragraph-count="generateProgress.paragraphCount"
          :active="generateProgress.active"
        />
      </template>

      <!-- ============ 原版预览模式（含区域框选/编辑） ============ -->
      <template v-else>
      <!-- 加载中 / 渲染中 -->
      <div v-if="loading || rendering" class="lp-loading">
        <div class="lp-spinner"></div>
        <p class="lp-loading-text">
          {{ rendering ? '正在生成预览…（首次约 3-5 秒）' : '正在加载预览…' }}
        </p>
      </div>

      <!-- 错误 -->
      <div v-else-if="error" class="lp-error">
        <div class="lp-error-icon">⚠</div>
        <p class="lp-error-msg">{{ error }}</p>
        <button class="lp-retry" @click="load">重新加载</button>
      </div>

      <!-- 预览区 -->
      <div v-else-if="doc && doc.status === 'READY'" ref="stageRef" class="lp-stage">
        <div
          class="lp-page"
          :style="{ width: displayWidth + 'px', height: displayHeight + 'px' }"
        >
          <img
            v-if="doc.preview_urls[currentPage]"
            :src="doc.preview_urls[currentPage]"
            class="lp-page-img"
            alt="简历预览"
            draggable="false"
          />
          <CoordinateOverlay
            v-if="canEditRegions"
            :blocks="pageBlocks"
            :page="currentPage"
            :page-width="pageWidth"
            :page-height="pageHeight"
            :display-width="displayWidth"
            :display-height="displayHeight"
            :mode="mode"
            :regions="regions"
            :active-region-id="activeRegionId"
            @region-hover="onRegionHover"
            @region-select="onRegionSelect"
            @box-created="onBoxCreated"
            @remove-region="onRemoveRegion"
          />
        </div>

        <!-- 多页分页 -->
        <div v-if="doc.page_count > 1" class="lp-pager">
          <button
            class="lp-pager-btn"
            :disabled="currentPage === 0"
            @click="currentPage = Math.max(0, currentPage - 1)"
          >
            上一页
          </button>
          <span class="lp-pager-info">{{ currentPage + 1 }} / {{ doc.page_count }}</span>
          <button
            class="lp-pager-btn"
            :disabled="currentPage === doc.page_count - 1"
            @click="currentPage = Math.min(doc.page_count - 1, currentPage + 1)"
          >
            下一页
          </button>
        </div>
      </div>
      </template>
    </div>

    <!-- 区域列表（仅原版模式显示；生成版预览无 regions，不渲染）
         版本预览模式下区域框选/编辑功能完全停用，避免误操作。 -->
    <div v-if="canEditRegions && regions.length" class="lp-regions">
      <div
        v-for="r in regions"
        :key="r.id"
        class="lp-region-chip"
        :class="{ active: activeRegionId === r.id }"
        :style="{ borderColor: activeRegionId === r.id ? colorOf(r.type) : undefined }"
        @mouseenter="onRegionHover(r.id)"
        @mouseleave="onRegionHover(null)"
        @click="onRegionSelect(r.id)"
      >
        <span class="chip-dot" :style="{ background: colorOf(r.type) }"></span>
        <span class="chip-label">{{ r.type_label }}</span>
        <span class="chip-pg">P{{ r.page + 1 }}</span>
        <span class="chip-cnt">{{ r.paragraph_indices.length }}段</span>
        <button v-if="mode === 'box'" class="chip-del" title="删除" @click.stop="onRemoveRegion(r.id)">
          ×
        </button>
      </div>
    </div>

    <!-- 保存区域错误提示 -->
    <div v-if="rgError" class="lp-rg-error">{{ rgError }}</div>

    <!-- 类型选择浮层（美化版） -->
    <Teleport to="body">
      <Transition name="lp-tp">
        <div v-if="pendingBox" class="tp-mask" @click.self="cancelType">
          <div class="tp-card sticker-sm">
            <header class="tp-head">
              <span class="mono-tag-accent mono-tag">§ Select</span>
              <h2 class="tp-title-main font-display">选择 <em>区域类型</em></h2>
            </header>
            <div class="tp-body">
              <div class="tp-grid">
                <button
                  v-for="m in REGION_TYPES"
                  :key="m.type"
                  class="tp-btn"
                  @click="confirmType(m)"
                >
                  <span class="tp-dot" :style="{ background: m.color }"></span>
                  <span class="tp-btn-label">{{ m.label }}</span>
                </button>
              </div>
              <div class="tp-hint">
                <span class="tp-hint-icon">📎</span>
                <span class="tp-hint-text">
                  将绑定 <strong>{{ pendingHitCount }}</strong> 个段落
                  <span v-if="pendingHitCount === 0" class="tp-warn">（未命中任何段落，建议重画框选范围）</span>
                </span>
              </div>
            </div>
            <footer class="tp-foot">
              <button class="tp-cancel" @click="cancelType">
                取消，重新框选
              </button>
            </footer>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- 按钮悬浮气泡提示 -->
    <Teleport to="body">
      <Transition name="lp-tip">
        <div
          v-if="tipPos && tipText"
          class="lp-tooltip"
          :style="{ left: tipPos.left + 'px', top: tipPos.top + 'px' }"
        >
          {{ tipText }}
        </div>
      </Transition>
    </Teleport>

    <!-- 重新框选确认弹窗 -->
    <Teleport to="body">
      <Transition name="fade">
        <div
          v-if="showReboxConfirm"
          class="lp-modal-mask"
          @click.self="cancelRebox"
        >
          <div class="lp-modal sticker-sm">
            <header class="lp-modal-head">
              <span class="mono-tag-accent mono-tag">§ Warning</span>
              <h2 class="lp-modal-title font-display">确认 <em>重新框选？</em></h2>
            </header>
            <div class="lp-modal-body">
              <p class="lp-modal-text">
                重新框选将<em>清空所有已框选区域</em>。
                已归档的对话历史保留只读，不会被删除。
              </p>
              <p class="lp-modal-sub mono-tag">
                如需保留当前框选，请点击「取消」。
              </p>
            </div>
            <footer class="lp-modal-foot">
              <button class="btn btn-ghost" @click="cancelRebox">取消</button>
              <button class="btn btn-primary btn-warn" @click="confirmRebox">
                确认清空，重新框选 <span class="arrow">→</span>
              </button>
            </footer>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- 导出失败提示弹窗 -->
    <Teleport to="body">
      <Transition name="fade">
        <div
          v-if="showExportError"
          class="lp-modal-mask"
          @click.self="showExportError = false"
        >
          <div class="lp-modal sticker-sm">
            <header class="lp-modal-head">
              <span class="mono-tag-accent mono-tag">§ Error</span>
              <h2 class="lp-modal-title font-display">导出 <em>失败</em></h2>
            </header>
            <div class="lp-modal-body">
              <p class="lp-modal-text">
                {{ exportErrorMsg }}
              </p>
              <p class="lp-modal-sub mono-tag">
                请稍后重试，或联系技术支持。
              </p>
            </div>
            <footer class="lp-modal-foot">
              <button class="btn btn-primary" @click="showExportError = false">
                我知道了
              </button>
            </footer>
          </div>
        </div>
      </Transition>
    </Teleport>
  </aside>
</template>

<style scoped>
.left-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--bg-deep);
  border-right: 1px solid var(--gray-faint);
  overflow: visible;
  position: relative;
}

/* —— 顶栏右上"收起"按钮（中线竖条遮挡中间区域列表 → 改为顶栏右侧 icon） —— */
.lp-toggle-collapse {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  background: var(--paper);
  color: var(--ink);
  cursor: pointer;
  transition: all 0.18s;
}
.lp-toggle-collapse:hover {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
}
.lp-toggle-collapse svg {
  width: 12px;
  height: 12px;
}

/* —— 顶栏 —— */
.lp-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  height: 40px;
  border-bottom: 1px solid var(--gray-faint);
  flex-shrink: 0;
  background: var(--paper);
  gap: 8px;
}
.lp-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.lp-header-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.lp-title {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.05em;
  white-space: nowrap;
}
.lp-mode-tag {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: #fff;
  background: var(--accent);
  padding: 1px 6px;
  border-radius: 3px;
}
.lp-active-section {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--accent);
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.lp-act-btn {
  padding: 3px 10px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--bg);
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--ink);
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.18s;
}
.lp-act-btn:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.lp-act-btn.primary {
  background: var(--accent);
  color: #fff;
  border-color: var(--accent);
}
.lp-act-btn.primary:hover {
  background: #c93d18;
  border-color: #c93d18;
}
.lp-act-btn.primary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.lp-act-btn.danger {
  color: var(--accent);
  border-color: var(--gray-faint);
}
/* 导出按钮 —— accent 描边但透明底，与 primary（实色）区分，
   作为次级常用操作（用户改完想下载） */
.lp-export-btn {
  color: var(--accent);
  border-color: var(--accent);
  background: transparent;
}
.lp-export-btn:hover:not(:disabled) {
  background: var(--accent);
  color: #fff;
  border-color: var(--accent);
}
.lp-export-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
/* —— 框选提示条 —— */
.lp-box-hint {
  padding: 6px 16px;
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
  background: var(--accent-soft);
  border-bottom: 1px solid var(--gray-faint);
  flex-shrink: 0;
}

/* —— 内容区 —— */
.lp-body {
  /* flex:0 1 auto —— 不强制撑满剩余高度，让区域列表紧贴预览图下方，
     消除预览图与区域按钮之间的空白；内容超高时收缩并滚动。 */
  flex: 0 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 12px;
  display: flex;
  flex-direction: column;
  align-items: center;
}

/* —— 匹配模式空状态（无生成版）—— */
.lp-matching-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 60px 20px;
  width: 100%;
  text-align: center;
}
.lp-matching-empty-icon {
  font-size: 40px;
  opacity: 0.5;
}
.lp-matching-empty-msg {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--muted);
  margin: 0;
  line-height: 1.6;
}

/* —— 流式预览（打字机效果，简历生成过程中实时逐字渲染）——
   LLM 每完成一段改写 → SSE paragraph delta → streamingParagraphs
   → watch 启动定时器逐字增加 shown → 模板 slice 渲染 + 光标闪烁。
   done 后 streamingParagraphs 清空 → 自动切到 PNG 预览。 */
.lp-streaming-preview {
  width: 100%;
  height: 100%;
  min-height: 0;
  padding: 20px 18px;
  box-sizing: border-box;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
}
.lp-streaming-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 18px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--gray-faint);
  flex-shrink: 0;
}
.lp-streaming-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent);
  animation: lp-pulse 1.4s ease-in-out infinite;
  flex-shrink: 0;
}
.lp-streaming-header-text {
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
  color: var(--accent);
  letter-spacing: 0.02em;
}
.lp-streaming-body {
  /* 使用简历正文中文字体，让打字机预览与最终 PNG 预览的排版观感一致 */
  font-family: var(--font-serif-cn);
  font-size: 14px;
  line-height: 1.75;
  color: var(--ink);
  flex: 1 1 auto;
  min-height: 0;
}
.lp-streaming-para {
  margin: 0 0 14px;
  white-space: pre-wrap;
  word-break: break-word;
}
/* 移除最后一段的底部边距，避免底部多余空白 */
.lp-streaming-para:last-child {
  margin-bottom: 0;
}
.lp-streaming-cursor {
  color: var(--accent);
  font-weight: 400;
  margin-left: 1px;
  animation: lp-blink 1s step-end infinite;
}
@keyframes lp-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.85); }
}
@keyframes lp-blink {
  50% { opacity: 0; }
}

/* —— 加载态 —— */
.lp-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 60px 20px;
  width: 100%;
}
.lp-spinner {
  width: 32px;
  height: 32px;
  border: 3px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: lp-spin 0.8s linear infinite;
}
@keyframes lp-spin {
  to {
    transform: rotate(360deg);
  }
}
.lp-loading-text {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--muted);
  margin: 0;
}

/* —— 错误态 —— */
.lp-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 60px 20px;
  text-align: center;
  width: 100%;
}
.lp-error-icon {
  font-size: 32px;
  color: var(--accent);
}
.lp-error-msg {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--muted);
  margin: 0;
  line-height: 1.5;
}
.lp-retry {
  padding: 6px 16px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--bg);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.1em;
  color: var(--ink);
  cursor: pointer;
  transition: all 0.2s;
}
.lp-retry:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}

/* —— 预览舞台 —— */
.lp-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  width: 100%;
}
.lp-page {
  position: relative;
  background: #fff;
  box-shadow: 0 2px 16px rgba(0, 0, 0, 0.1);
  border-radius: 2px;
  overflow: hidden;
}
.lp-page-img {
  display: block;
  width: 100%;
  height: 100%;
  user-select: none;
}

/* —— 分页 —— */
.lp-pager {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 4px 0 8px;
}
.lp-pager-btn {
  padding: 4px 12px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--bg);
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink);
  cursor: pointer;
  transition: all 0.18s;
}
.lp-pager-btn:hover:not(:disabled) {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.lp-pager-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.lp-pager-info {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.08em;
}

/* —— 区域列表 —— */
.lp-regions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 16px;
  border-top: 1px solid var(--gray-faint);
  background: var(--paper);
  flex-shrink: 0;
  max-height: 120px;
  overflow-y: auto;
}
.lp-region-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--bg);
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.18s;
}
.lp-region-chip:hover,
.lp-region-chip.active {
  background: var(--accent-soft);
  color: var(--ink);
}
.chip-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.chip-label {
  color: var(--ink);
  font-weight: 500;
}
.chip-pg,
.chip-cnt {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
}
.chip-del {
  width: 14px;
  height: 14px;
  border: none;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-size: 11px;
  line-height: 14px;
  cursor: pointer;
  padding: 0;
  margin-left: 2px;
}
.chip-del:hover {
  background: #c93d18;
}

.lp-rg-error {
  padding: 6px 16px;
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
  background: var(--accent-soft);
  flex-shrink: 0;
}

/* —— 美化后的类型选择浮层 —— */
.tp-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, .55);
  backdrop-filter: blur(6px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.tp-card {
  width: 100%;
  max-width: 440px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  box-shadow: 10px 10px 0 var(--ink);
}
.tp-head {
  padding: 24px 28px 16px;
  border-bottom: 1px solid var(--gray-faint);
}
.tp-title-main {
  margin: 10px 0 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.tp-title-main em { font-style: italic; color: var(--accent); font-weight: 400; }
.tp-body {
  padding: 18px 28px 18px;
}
.tp-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
  margin-bottom: 16px;
}
.tp-btn {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  background: var(--paper);
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
  cursor: pointer;
  transition: all 0.18s ease;
}
.tp-btn:hover {
  border-color: var(--accent);
  background: var(--accent-soft);
  transform: translate(-1px, -1px);
  box-shadow: 3px 3px 0 var(--accent);
}
.tp-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  flex-shrink: 0;
  box-shadow: 0 0 0 2px rgba(255,255,255,0.5);
}
.tp-btn-label {
  font-weight: 500;
}
.tp-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  background: var(--accent-soft);
  border-radius: 4px;
  border-left: 3px solid var(--accent);
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--ink);
  line-height: 1.5;
}
.tp-hint-icon {
  flex-shrink: 0;
  font-size: 14px;
  line-height: 1.5;
}
.tp-warn {
  color: var(--accent);
  font-weight: 500;
}
.tp-foot {
  padding: 14px 28px 20px;
  border-top: 1px solid var(--gray-faint);
  display: flex;
  justify-content: flex-end;
}
.tp-cancel {
  padding: 8px 20px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper);
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  cursor: pointer;
  transition: all 0.18s;
}
.tp-cancel:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}

/* —— 按钮悬浮气泡提示 —— */
.lp-tooltip {
  position: fixed;
  z-index: 9999;
  transform: translateX(-50%);
  background: var(--ink);
  color: var(--bg);
  padding: 8px 14px;
  border-radius: 6px;
  font-family: var(--font-body);
  font-size: 12px;
  line-height: 1.5;
  white-space: nowrap;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.2);
  pointer-events: none;
  max-width: 280px;
  white-space: normal;
}
.lp-tooltip::before {
  content: '';
  position: absolute;
  bottom: 100%;
  left: 50%;
  transform: translateX(-50%);
  border: 5px solid transparent;
  border-bottom-color: var(--ink);
}

/* —— 通用确认弹窗 —— */
.lp-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, .6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.lp-modal {
  width: 100%;
  max-width: 460px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  border: 1px solid var(--ink);
  border-radius: 6px;
  box-shadow: 8px 8px 0 var(--ink);
}
.lp-modal-head {
  padding: 26px 28px 18px;
  border-bottom: 1px solid var(--gray-faint);
}
.lp-modal-title {
  margin: 10px 0 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.lp-modal-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.lp-modal-body { padding: 18px 28px 22px; }
.lp-modal-text {
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink);
  margin: 0 0 12px;
}
.lp-modal-text em {
  font-family: var(--font-display);
  font-style: italic;
  color: var(--accent);
  font-weight: 500;
}
.lp-modal-sub {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
  margin: 0;
}
.lp-modal-foot {
  padding: 14px 28px 20px;
  border-top: 1px solid var(--gray-faint);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

/* —— 过渡动画 —— */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.25s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
.lp-tip-enter-active,
.lp-tip-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}
.lp-tip-enter-from,
.lp-tip-leave-to {
  opacity: 0;
  transform: translateX(-50%) translateY(-4px);
}
.lp-tp-enter-active {
  transition: opacity 0.28s cubic-bezier(0.16, 1, 0.3, 1);
}
.lp-tp-leave-active {
  transition: opacity 0.18s ease;
}
.lp-tp-enter-from,
.lp-tp-leave-to {
  opacity: 0;
}
.lp-tp-enter-active .tp-card {
  animation: lpTpCardIn 0.35s cubic-bezier(0.16, 1, 0.3, 1);
}
@keyframes lpTpCardIn {
  0% {
    opacity: 0;
    transform: translateY(16px) scale(0.96);
  }
  100% {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

</style>
