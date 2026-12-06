<script setup lang="ts">
/**
 * ResumeCenterPanel — v4 "简历专区" 主面板（区域列表与AI对话 §六.4 + Phase C）
 *
 * 布局：顶部「← 简历库」返回按钮 + 当前模式标签 + 左右双栏。
 *   分析 / 匹配只能从简历库点击简历（CanvasActionMenu）进入，
 *   二者之间不能直接切换，须先返回简历库重新选择。
 *   - analysis：左 RegionListPanel + 右 RegionChatPanel（区域 AI 对话）
 *   - matching：左 MatchingHistoryPanel + 右 MatchingPanel（JD 输入/匹配对话）
 *
 * 顶层数据来源：
 *   - LeftPanel 调 useDocumentPreview.ensureDocument，doc 通过 regionChatStore.syncDocument
 *     共享到 ResumeCenterPanel（避免重复请求）
 *   - regionChatStore.currentDocument 持有最新 DocumentData
 *   - regionChatStore.syncRegionChats() 拉 GET /chats/region-chats
 *
 * 主动作：
 *   - onListSelect(rowKey) → store.selectRow + ensureChat
 *   - onListHover(regionId) → store.hoverRegion
 *   - rebox 转发到 window 'frume:rebox-all' 事件（LeftPanel 监听触发重新框选）
 *   - Phase C：toggle setChatMode；匹配历史 selectJobMatching；新建匹配 created
 */
import { computed, nextTick, onMounted, ref, useTemplateRef, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import { useResumeStore } from '@/stores/resume'
import { useRegionChatStore } from '@/stores/regionChat'
import { useWorkspaceStore } from '@/stores/workspace'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import { useJobMatchingStore } from '@/stores/jobMatching'
import { useMatchedResumeLibrary } from '@/composables/useMatchedResumeLibrary'
import { useResumeVersions } from '@/composables/useResumeVersions'
import { useDocumentPreview } from '@/composables/useDocumentPreview'
import RegionListPanel from './RegionListPanel.vue'
import RegionChatPanel from './RegionChatPanel.vue'
import MatchingHistoryPanel from './MatchingHistoryPanel.vue'
import MatchingPanel from './MatchingPanel.vue'
import ResumeCanvas from './ResumeCanvas.vue'
import CanvasActionMenu, { type CanvasActionTarget } from './CanvasActionMenu.vue'
import { buildContextParagraphText, buildGlobalRegions, buildPlainRegionText } from '@/types/regionChat'

const route = useRoute()
const router = useRouter()
const resumeStore = useResumeStore()
const regionChatStore = useRegionChatStore()
const workspaceStore = useWorkspaceStore()
const jobMatchingChatStore = useJobMatchingChatStore()
const jobMatchingStore = useJobMatchingStore()
// 匹配流程离开时清空其临时生成结果预览；分析区始终展示当前独立简历。
const { selectVersion } = useResumeVersions()
const matchedLib = useMatchedResumeLibrary()
// useDocumentPreview 是模块级单例：进入分析/匹配前必须 reset，否则
// LeftPanel 挂载瞬间 doc 仍是上一份简历（旧 PNG + 旧 regions），
// 造成「框选区域乱出现」。reset 后 doc=null → LeftPanel 走 loading 分支，
// 由 ensureDocument 拉新简历数据。
const { reset: resetDocumentPreview } = useDocumentPreview()

// —— 视图模式：简历库 | 编辑器（分析/匹配）——
type ViewMode = 'library' | 'editor'
const activeView = ref<ViewMode>('library')
// storeToRefs 拆出响应式引用。模板里的自动 unwrap 也依赖此特性。
const {
  activeRegions,
  currentDocument,
  selectedRowKey,
  listRows,
  activeRow,
  selectedChatId,
  chatMode,
  activeJobMatchingId,
} = storeToRefs(regionChatStore)

// MatchingHistoryPanel 实例引用 —— 新建匹配成功后调其 load() 刷新历史列表。
const historyPanelRef = useTemplateRef<InstanceType<typeof MatchingHistoryPanel>>('historyPanelRef')

const resumeId = computed(() => resumeStore.currentResume?.id ?? null)
const doc = computed(() => currentDocument.value)
const loading = computed(() => !currentDocument.value && !!resumeId.value)

interface KnowledgeAttention {
  missing_profile_sections: string[]
  pending_conflict_count: number
  conflict_resume_ids: string[]
  needs_attention: boolean
}

const knowledgeAttention = ref<KnowledgeAttention | null>(null)
async function loadKnowledgeAttention() {
  try {
    const { data } = await axios.get<KnowledgeAttention>('/api/v1/knowledge/attention')
    knowledgeAttention.value = data
  } catch (error) {
    console.warn('[ResumeCenterPanel] load knowledge attention failed', error)
    knowledgeAttention.value = null
  }
}

// —— 当前选中行 → 选中的 region / chat ——
// store.selectedRowKey 改变时，确认 chat 是否存在，不存在则 ensureChat
watch(
  selectedRowKey,
  async (key) => {
    if (!key) {
      regionChatStore.creatingChat = false
      return
    }
    const row = listRows.value.find((r) => r.key === key)
    if (!row) {
      regionChatStore.creatingChat = false
      return
    }
    if (row.source === 'orphaned') {
      regionChatStore.creatingChat = false
      return
    }
    if (!row.region) {
      regionChatStore.creatingChat = false
      return
    }
    const docVal = doc.value
    const paragraphs = docVal?.paragraphs ?? []
    const ctx = buildContextParagraphText(row.region.paragraph_indices, paragraphs as any)
    const global = buildGlobalRegions(activeRegions.value as any)
    if (row.chat_id) {
      // 已有 chat，直接复用 —— 不进入 creatingChat 态
      regionChatStore.selectedChatId = row.chat_id
      regionChatStore.creatingChat = false
      return
    }
    // 新区域无 chat → ensureChat 创建。期间置 creatingChat=true，让
    // RegionChatPanel 输入框 placeholder 显示「正在创建对话…」而非
    // 「先从左侧选一个区域」，避免用户误以为点击无效。
    regionChatStore.creatingChat = true
    try {
      if (!resumeId.value) {
        throw new Error('当前没有选中简历，无法创建区域对话')
      }
      const chat = await regionChatStore.ensureChat(row.region, ctx, global, resumeId.value)
      regionChatStore.selectedChatId = chat.id
    } catch (e) {
      console.error('[ResumeCenterPanel] ensureChat failed', e)
      // ensureChat 自身不写 store.error，这里兜底设置让 RegionListPanel
      // 底部的 rlp-error 显示「创建对话失败」提示，避免用户点击后无反馈。
      const err = e as { response?: { data?: { detail?: string } }; message?: string }
      regionChatStore.error =
        err?.response?.data?.detail || err?.message || '创建对话失败，请重试'
    } finally {
      regionChatStore.creatingChat = false
    }
  },
  { immediate: true },
)

// —— 选中行的派生属性 ——（传给 RegionChatPanel）——
const activeRegionForChat = computed(() => {
  const rk = selectedRowKey.value
  if (!rk) return null
  const row = listRows.value.find((r) => r.key === rk)
  if (!row || !row.region) return null
  return row.region
})

const isReadOnlyForChat = computed(() => {
  return !!activeRow.value?.isReadOnly
})

const chatIdForPanel = computed(() => {
  return selectedChatId.value
})

// 当前选中区域绑定的段落原文（拼接）—— 传给 RegionChatPanel 的
// 「编辑区域内容」入口预填。用 buildPlainRegionText（不加 [段落 N] 前缀），
// 因为这个文本会原样写回 docx —— 加了前缀就会污染简历预览（用户反馈 bug）。
// 注意：不能复用 buildContextParagraphText（那个带 [段落 N] 前缀，是给 LLM
// 喂 context 用的，让模型知道哪段是哪段）。
const activeRegionText = computed(() => {
  const region = activeRegionForChat.value
  if (!region) return ''
  const paragraphs = doc.value?.paragraphs ?? []
  return buildPlainRegionText(region.paragraph_indices, paragraphs as any)
})

// —— 中栏 actions ——
function onListSelect(key: string) {
  regionChatStore.selectRow(key)
}
function onListHover(regionId: string | null) {
  regionChatStore.hoverRegion(regionId)
}
async function onListRefresh() {
  await regionChatStore.syncRegionChats(resumeId.value)
}

// —— Phase C：匹配模式 actions ——
// 分析 / 匹配不可在编辑区内互相切换：只能从简历库点击简历
// （CanvasActionMenu 的「进入分析 / 进入匹配」）进入对应模式，
// 切换必须先返回简历库重新选择。
// 历史列表选中一条匹配（null = 回到新建态）。
function onJmSelect(id: string | null) {
  regionChatStore.selectJobMatching(id)
}
// 新建匹配成功 → 选中该记录 + 刷新历史列表。
function onJmCreated(id: string) {
  regionChatStore.selectJobMatching(id)
  historyPanelRef.value?.load()
}
// 历史列表删除后刷新自身（组件内部已处理 list，这里兜底重拉）。
function onJmRefresh() {
  historyPanelRef.value?.load()
  // 删除匹配历史时，后端会级联删除关联的 MATCH_GENERATED 简历版本。
  // 若简历库已加载过，同步刷新，避免残留已删匹配的简历版本。
  if (matchedLib.loaded.value) {
    matchedLib.load(true).catch(() => {})
  }
}

onMounted(() => {
  // 组件重新挂载（如从信息墙返回）时，activeView 重置为 'library'，
  // 但 showLeftPanelInResume 是 store 级状态，可能遗留为 true（上次在
  // 分析/匹配模式下设置）。这里同步重置，避免简历库模式下错误显示 LeftPanel。
  // 注意：watch(route.query.jobMatchingId, { immediate: true }) 在 setup
  // 阶段已执行，若有 jobMatchingId 会先设 activeView='editor'，此处不会覆盖。
  if (activeView.value === 'library') {
    workspaceStore.showLeftPanelInResume = false
  }
  if (!resumeId.value) {
    resumeStore.fetchMyResumes().catch(() => {})
  }
  if (activeView.value === 'library') {
    void loadKnowledgeAttention()
  }
})

// P7：从匹配简历库「回到匹配」/ 上传JD完成 / 面试指南返回 跳转来时带 jobMatchingId query
// → 自动切到匹配模式并选中该记录。用 watch（immediate）兼容 keep-alive 重挂场景，
// onMounted 只在首次挂载触发，keep-alive 缓存后返回不重挂，watch 才能响应 query 变化。
watch(
  () => route.query.jobMatchingId,
  (jmId) => {
    if (typeof jmId === 'string' && jmId) {
      activeView.value = 'editor'
      workspaceStore.showLeftPanelInResume = true
      regionChatStore.setChatMode('matching')
      regionChatStore.selectJobMatching(jmId)
    }
  },
  { immediate: true },
)

// 备份机制：当 currentResumeId 变化时**只同步数据上下文**，不再无差别
// 切到编辑器/分析模式。
//
// Phase 1.6 修复：旧版 watcher 会在 currentResumeId 一变化就立刻切到
// analysis mode，导致 CanvasActionMenu 没机会弹出。改为：只同步
// regionChatStore 的 resume context（拉过滤后的区域对话），不切视图/不切 mode。
// 视图与模式的切换由 CanvasActionMenu 的"进入分析/进入匹配"分支显式触发。
watch(
  () => resumeStore.currentResumeId,
  (newId, oldId) => {
    if (newId && newId !== oldId) {
      // 仅同步数据上下文，不切视图。
      // 区域对话的拉取统一由 LeftPanel 在文档加载完成后负责，避免菜单选中
      // 阶段提前显示上一份简历的区域与对话。
      regionChatStore.setCurrentResumeContext(newId)
      jobMatchingChatStore.reset()
    }
  },
)

// —— 简历库模式 ——
// ResumeCanvas 自行拉取 resumes / 匹配版本 / 位置，并处理上传与点击路由。
//
// Phase 1.6：三态隔离——画板所有节点点击都进入"选中态"，弹出 CanvasActionMenu，
// 由用户在菜单里选择进入分析或匹配，再切换视图。旧的 onResumeSelect 直接进
// 分析的逻辑已废弃（onEnterAnalysisFromMenu 取代其作用）。

/** Phase 1.6：选中态。CanvasActionMenu 弹出的目标对象 */
const selectedTarget = ref<CanvasActionTarget | null>(null)

function onResumeSelect(resumeId: string) {
  // Phase 1.6 修复：画板不再自动 setCurrentResume，这里要主动设置以便菜单
  // 后续动作（进入分析/匹配）能基于正确的简历上下文。同时 currentResumeId
  // 变化也会跑上面那个 watcher 拉取过滤后的 region chats。
  // 关键：setCurrentResume 不会再触发旧版的"切到 analysis"副作用
  // （watcher 已改为只同步上下文，不切视图）。
  const r = resumeStore.resumes.find((x) => x.id === resumeId)
  if (!r) return
  resumeStore.setCurrentResume(r.id)
  const isMatched = r.source_kind === 'match_generated'
  const title = isMatched
    ? '匹配生成简历'
    : (r.file_key || '').split('/').pop() || r.id
  const sub = r.created_at
    ? `${isMatched ? '生成于' : '上传于'} ${new Date(r.created_at).toLocaleDateString('zh-CN')}`
    : ''
  selectedTarget.value = {
    kind: 'resume',
    title,
    subtitle: sub,
    resumeId: r.id,
    // 统一简历模型：匹配生成简历也是 resumes 表中的独立简历。
    sourceKind: r.source_kind ?? 'upload',
  }
}

// 统一简历模型：匹配生成简历现在走统一队列 onListSelect，并以自己的
// resume_id 进入分析或匹配，不再伪装成源简历下的 ResumeVersion。

function onMenuClose() {
  selectedTarget.value = null
}

/** 进入分析：切到 editor + analysis mode + selectVersion */
function onEnterAnalysisFromMenu() {
  const t = selectedTarget.value
  selectedTarget.value = null
  if (!t) return
  // 简历上下文已经在选中时同步到 resumeStore；这里只需切视图与模式
  activeView.value = 'editor'
  workspaceStore.showLeftPanelInResume = true
  regionChatStore.setChatMode('analysis')
  // 清空上一份简历的预览与区域共享状态，防止 LeftPanel 挂载瞬间显示
  // 旧简历的 PNG 与框选（「框选区域乱出现」）：
  // - resetDocumentPreview：doc 置 null，旧预览不再渲染
  // - syncDocument(null)：清空 regionChatStore 的 currentDocument/activeRegions
  resetDocumentPreview()
  regionChatStore.syncDocument(null)
  selectVersion(null)
  jobMatchingChatStore.reset()
  if (resumeId.value) {
    // 只重置选中态；区域对话由 LeftPanel 在文档加载完成后统一拉取。
    regionChatStore.setCurrentResumeContext(resumeId.value)
  }
  if (route.query.jobMatchingId) {
    void router.replace({ path: '/workspace/resume', query: {} })
  }
}

/** 进入匹配：切到 editor + matching mode，按需预载 job_matching 历史 */
function onEnterMatchingFromMenu() {
  const t = selectedTarget.value
  selectedTarget.value = null
  if (!t) return
  activeView.value = 'editor'
  workspaceStore.showLeftPanelInResume = true
  regionChatStore.setChatMode('matching')
  // 同 onEnterAnalysisFromMenu：清空上一份简历的预览/区域，避免残留。
  resetDocumentPreview()
  regionChatStore.syncDocument(null)
  // 独立简历入口统一使用 resume_id；匹配流程内部生成结果才使用临时预览 id。
  selectVersion(null)
  jobMatchingChatStore.reset()
  regionChatStore.selectJobMatching(null)
  if (route.query.jobMatchingId) {
    void router.replace({ path: '/workspace/resume', query: {} })
  }
  // 刷新匹配简历库（让新建/历史列表及时）
  if (matchedLib.loaded.value) {
    void matchedLib.load(true).catch(() => {})
  }
}
/** 切换视图模式 */
function onSwitchView(mode: ViewMode) {
  activeView.value = mode
  workspaceStore.showLeftPanelInResume = mode === 'editor'
  if (mode === 'library') {
    // 回到简历库时清除匹配流程的临时结果预览。
    selectVersion(null)
    regionChatStore.syncDocument(null)
    jobMatchingChatStore.reset()
    // 即使此前加载过也强制刷新，兜底同步其他入口刚创建的简历。
    resumeStore.fetchMyResumes().catch(() => {})
    void loadKnowledgeAttention()
  }
}
</script>

<template>
  <div class="rc-shell">
    <!-- 顶部：返回简历库按钮 + 当前模式标签。
         分析 / 匹配只能从简历库点击简历（CanvasActionMenu）进入，
         二者之间不可直接切换，切换必须先返回简历库重新选择。 -->
    <div class="rc-toggle-bar">
      <div class="rc-toggle">
        <button
          type="button"
          class="rc-toggle-btn"
          :class="{ active: activeView === 'library' }"
          title="返回简历库"
          @click="onSwitchView('library')"
        ><span v-if="activeView === 'editor'" aria-hidden="true">← </span>简历库</button>
        <span v-if="activeView === 'editor'" class="rc-mode-label">
          {{ chatMode === 'analysis' ? '分析模式' : '匹配模式' }}
        </span>
      </div>
    </div>

    <!-- ============ 简历库模式：画板 ============ -->
    <template v-if="activeView === 'library'">
      <section class="rc-library-shell">
        <div class="rc-library-canvas">
          <!-- 统一简历队列：上传简历 + 匹配生成简历 -->
          <ResumeCanvas
            :conflict-resume-ids="knowledgeAttention?.conflict_resume_ids || []"
            @select-resume="onResumeSelect"
          />
        </div>
      </section>
    </template>

    <!-- Phase 1.6：选中态浮动操作面板 -->
    <CanvasActionMenu
      v-if="selectedTarget"
      :target="selectedTarget"
      @enter-analysis="onEnterAnalysisFromMenu"
      @enter-matching="onEnterMatchingFromMenu"
      @close="onMenuClose"
    />

    <!-- ============ 分析模式 ============ -->
    <template v-if="activeView === 'editor' && chatMode === 'analysis'">
      <!-- 状态条：兜底加载提示 -->
      <div v-if="loading" class="rc-statebar">
        正在加载简历区域…
      </div>
      <div v-else-if="!doc" class="rc-statebar">
        暂无区域数据。请在左侧简历预览里拖框圈定区域。
      </div>

      <div class="rc-grid">
        <!-- 左：区域列表 -->
        <RegionListPanel
          :selected-row-key="regionChatStore.selectedRowKey"
          @select="onListSelect"
          @hover="onListHover"
          @archive="() => {}"
          @refresh="onListRefresh"
        />
        <!-- 右：区域对话 -->
        <section class="rc-right">
          <RegionChatPanel
            :chat-id="chatIdForPanel"
            :is-read-only="isReadOnlyForChat"
            :region-type="activeRegionForChat?.type ?? null"
            :region-type-label="activeRegionForChat?.type_label ?? null"
            :panel-title="activeRegionForChat ? `P${activeRegionForChat.page + 1}` : ''"
            :resume-id="resumeId"
            :region-id="activeRegionForChat?.id ?? null"
            :region-text="activeRegionText"
          />
        </section>
      </div>
    </template>

    <!-- ============ 匹配模式 ============ -->
    <template v-else-if="activeView === 'editor' && chatMode === 'matching'">
      <div class="rc-grid">
        <!-- 左：匹配历史列表 -->
        <MatchingHistoryPanel
          ref="historyPanelRef"
          :resume-id="resumeId"
          :active-job-matching-id="activeJobMatchingId"
          @select="onJmSelect"
          @refresh="onJmRefresh"
        />
        <!-- 右：JD 输入 / 匹配对话 -->
        <section class="rc-right">
          <MatchingPanel
            :resume-id="resumeId"
            :active-job-matching-id="activeJobMatchingId"
            @created="onJmCreated"
          />
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.rc-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bg);
  /* 顶部为固定浮动 toggle 让出空间，避免内容被遮挡 */
  padding-top: 60px;
  box-sizing: border-box;
}

/* 固定在界面左上角的顶部栏：返回简历库按钮 + 当前模式标签。
   分析 / 匹配不能直接切换，只能通过简历库重新进入。 */
.rc-toggle-bar {
  position: fixed;
  top: 8px;
  left: 12px;
  z-index: 100;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 8px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
  flex-shrink: 0;
}

.rc-toggle {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-left: 0;
  border: 1px solid var(--gray-faint);
  border-radius: 8px;
  overflow: hidden;
  background: var(--bg);
}

.rc-toggle-btn {
  position: relative;
  box-sizing: border-box;
  padding: 5px 14px;
  border: none;
  background: transparent;
  font-family: var(--font-serif-cn);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--muted);
  cursor: pointer;
  text-align: center;
  transition: color 0.25s ease, transform 0.15s ease;
}
.rc-toggle-btn:hover:not(.active) {
  color: var(--ink);
}
.rc-toggle-btn:active:not(.active) {
  transform: scale(0.96);
}
.rc-toggle-btn.active {
  color: #fff;
  background: var(--accent);
  border-radius: 6px;
  animation: rcToggleFadeIn 0.32s ease;
}

/* 当前模式标签（分析模式 / 匹配模式）：仅展示、不可点击 */
.rc-mode-label {
  padding: 0 12px 0 10px;
  line-height: 24px;
  font-family: var(--font-serif-cn);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--ink);
  border-left: 1px solid var(--gray-faint);
  white-space: nowrap;
}
@keyframes rcToggleFadeIn {
  from { opacity: 0.4; transform: translateY(1px); }
  to   { opacity: 1;   transform: translateY(0); }
}

.rc-statebar {
  padding: 6px 16px;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  background: var(--paper);
  border-bottom: 1px solid var(--gray-faint);
  flex-shrink: 0;
}
.rc-statebar.error {
  color: var(--accent);
  background: var(--accent-soft);
}
.rc-grid {
  flex: 1;
  display: grid;
  grid-template-columns: 280px 1fr;
  min-height: 0;
}
.rc-right {
  min-width: 0;
  min-height: 0;
  display: flex;
}
.rc-right > * {
  flex: 1;
  min-width: 0;
  min-height: 0;
}

.rc-library-shell {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 0 14px 14px;
}
.rc-library-canvas {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--gray-faint);
  border-radius: 14px;
  background: var(--paper);
}
.rc-library-canvas > * {
  height: 100%;
}

@media (max-width: 768px) {
  .rc-grid {
    grid-template-columns: 220px 1fr;
  }
}

/* ===== 上传按钮 ===== */
.rc-upload-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 16px;
  background: var(--ink);
  color: var(--paper);
  border: 1px solid var(--ink);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 13px;
  cursor: pointer;
  transition: all 0.18s;
  flex-shrink: 0;
  margin-left: 0;
}
.rc-upload-btn:hover {
  background: var(--accent);
  border-color: var(--accent);
}
.rc-upload-btn .plus {
  font-size: 16px;
  line-height: 1;
}

/* ===== 简历库视图 ===== */
.rc-library {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: thin;
}
.rc-lib-body {
  max-width: 1000px;
  margin: 0 auto;
  padding: 28px 40px 80px;
}
.rc-lib-section {
  margin-bottom: 40px;
}
.rc-lib-section-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 20px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--gray-faint);
}
.rc-lib-title {
  margin: 0;
  font-family: var(--font-serif-cn);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink);
}
.rc-lib-count {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}
.rc-lib-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 20px;
}
.rc-lib-card-wrap {
  cursor: pointer;
  transition: transform 0.2s;
}
.rc-lib-card-wrap:hover {
  transform: translateY(-2px);
}
.rc-lib-state {
  padding: 48px 24px;
  text-align: center;
  color: var(--muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.rc-lib-state p {
  margin: 0;
  font-family: var(--font-body);
  font-size: 14px;
}
.rc-lib-empty-mark {
  width: 48px;
  height: 48px;
  margin: 0 auto;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-size: 18px;
}
.rc-spinner {
  width: 28px;
  height: 28px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: rc-spin 0.8s linear infinite;
}
@keyframes rc-spin {
  to { transform: rotate(360deg); }
}
@media (max-width: 768px) {
  .rc-lib-grid {
    grid-template-columns: 1fr;
  }
  .rc-lib-body {
    padding: 20px 20px 60px;
  }
  .rc-toggle {
    margin-left: 0;
  }
  .rc-library-shell { padding: 0 8px 8px; }
}
</style>
