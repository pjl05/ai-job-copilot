<script setup lang="ts">
/**
 * ResumeCanvas — 简历画板（「简历库」模式内容区）
 *
 * 所有简历（上传 + 匹配生成）均为独立节点，无连线、无血缘关系：
 *   - 上传简历卡（深色）：用户上传的原始简历
 *   - 匹配生成版卡（橙色）：每个 MATCH_GENERATED 版本都是独立简历节点
 *     与上传简历同样独立，统一网格排列，不贴源简历、不按派生层级连线
 *
 * 交互：
 *   - 点上传卡 → emit('select-resume') → 父切分析模式
 *   - 点任意简历卡（上传 / 匹配生成，统一队列）→ emit('select-resume') →
 *     父弹出 CanvasActionMenu 选择进入分析 / 匹配（Phase 1.6 选中态面板）
 *   - 拖动任意节点 → 更新位置 + 防抖 500ms PATCH resume_canvas_positions
 *
 * 位置持久化：后端 user_profile_sources.resume_canvas_positions_json，
 *   结构 { resumes: {id:{x,y}}, versions: {versionId:{x,y}} }，整体覆盖写。
 */
import { computed, onMounted, onBeforeUnmount, reactive, ref, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useResumeStore, type ResumeRecord } from '@/stores/resume'
import { useMatchedResumeLibrary } from '@/composables/useMatchedResumeLibrary'
import { useUserProfileSourceStore, type ResumeCanvasPositions } from '@/stores/userProfileSource'
import { useResumeVersions } from '@/composables/useResumeVersions'
import { useWorkspaceStore } from '@/stores/workspace'
import { useRegionChatStore } from '@/stores/regionChat'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import ResumeCanvasCard from './ResumeCanvasCard.vue'

const router = useRouter()
const resumeStore = useResumeStore()
const {
  versions,
  error: matchedError,
  load: loadMatched,
} = useMatchedResumeLibrary()
const profileStore = useUserProfileSourceStore()
const workspaceStore = useWorkspaceStore()
const regionChatStore = useRegionChatStore()
const jobMatchingChatStore = useJobMatchingChatStore()
const { selectVersion } = useResumeVersions()

const resumes = computed(() => resumeStore.resumes)
const props = withDefaults(defineProps<{ conflictResumeIds?: string[] }>(), {
  conflictResumeIds: () => [],
})
const conflictResumeIds = computed(() => new Set(props.conflictResumeIds))

// —— 位置（本地 reactive，初始来自 store；拖动后写回 store + 后端）——
interface CanvasPositionsV2 {
  resumes: Record<string, { x: number; y: number }>
  versions: Record<string, { x: number; y: number }>
}
const pos = reactive<CanvasPositionsV2>({ resumes: {}, versions: {} })
const stageRef = ref<HTMLElement | null>(null)
const stageW = ref(0)
const stageH = ref(0)
const layoutReady = ref(false)

// —— 默认布局：所有简历（上传 + 匹配生成）都是独立节点，统一网格排列 ——
const RESUME_W = 150
const RESUME_H = 232
const VERSION_W = 130
const VERSION_H = 200 // 缩略 3:4 ≈ 165 + meta ≈ 35 + label 留白
const COL_W = 200
const COL_H = 280
function defaultCardPos(index: number): { x: number; y: number } {
  const cols = Math.max(1, Math.floor((stageW.value - 40) / COL_W))
  return {
    x: 30 + (index % cols) * COL_W,
    y: 40 + Math.floor(index / cols) * COL_H,
  }
}

/** 为尚无持久化坐标的简历寻找第一个不与现有节点碰撞的网格位置。
 * 已由用户拖动过的节点保持原位；这里只安排新出现的节点。 */
function assignMissingResumePositions(): boolean {
  const currentIds = new Set(resumes.value.map((resume) => resume.id))
  const occupied = Object.entries(pos.resumes)
    .filter(([id]) => currentIds.has(id))
    .map(([, point]) => point)
  let changed = false

  const overlaps = (candidate: { x: number; y: number }) =>
    occupied.some((point) =>
      candidate.x < point.x + RESUME_W + 16 &&
      candidate.x + RESUME_W + 16 > point.x &&
      candidate.y < point.y + RESUME_H + 16 &&
      candidate.y + RESUME_H + 16 > point.y,
    )

  for (const resume of resumes.value) {
    if (pos.resumes[resume.id]) continue
    let slot = 0
    let candidate = defaultCardPos(slot)
    while (overlaps(candidate) && slot < 10_000) {
      slot += 1
      candidate = defaultCardPos(slot)
    }
    pos.resumes[resume.id] = candidate
    occupied.push(candidate)
    changed = true
  }
  return changed
}

// —— 派生：简历节点（统一队列：上传简历 + 匹配生成简历均为 resumes 表
// 独立行，按 source_kind 在 ResumeCanvasCard 内区分视觉，不再有第二个
// 匹配版本渲染路径 —— 旧 canvasVersions/MatchedResumeVersionCard 已随
// 统一简历模型移除，避免同一份简历出现两张卡）——
const canvasResumes = computed(() =>
  resumes.value.map((r, i) => ({
    resume: r,
    id: r.id,
    p: pos.resumes[r.id] || defaultCardPos(i),
  })),
)

// —— 拖拽（仿 PanelWallPage：3px 阈值区分点击/拖动）——
const zCounter = ref(10)
const nodeZ = reactive<Record<string, number>>({})
const draggingId = ref<string | null>(null)
interface PendingDrag {
  kind: 'resume' | 'version'
  id: string
  px: number
  py: number
  x: number
  y: number
  active: boolean
}
let pending: PendingDrag | null = null

function onPointerDown(
  e: PointerEvent,
  kind: 'resume' | 'version',
  id: string,
  cx: number,
  cy: number,
) {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  pending = { kind, id, px: e.clientX, py: e.clientY, x: cx, y: cy, active: false }
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  e.preventDefault()
}
function onPointerMove(e: PointerEvent) {
  if (!pending) return
  const dx = e.clientX - pending.px
  const dy = e.clientY - pending.py
  if (!pending.active) {
    if (Math.abs(dx) < 3 && Math.abs(dy) < 3) return
    pending.active = true
    draggingId.value = pending.id
    zCounter.value += 1
    nodeZ[pending.id] = zCounter.value
  }
  const np = { x: pending.x + dx, y: pending.y + dy }
  if (pending.kind === 'resume') pos.resumes[pending.id] = np
  else pos.versions[pending.id] = np
  // 检测节点矩形是否进入回收站区域。上传与匹配生成简历遵循同一规则。
  if (pending.kind === 'resume') {
    draggingOverBin.value = nodeOverlapsBin(np, RESUME_W, RESUME_H)
  } else {
    draggingOverBin.value = false
  }
}
function onPointerUp() {
  const wasActive = pending?.active
  const kind = pending?.kind
  const id = pending?.id
  const startBaseX = pending?.x ?? 0
  const startBaseY = pending?.y ?? 0
  const droppedOverBin = draggingOverBin.value
  pending = null
  draggingId.value = null
  draggingOverBin.value = false
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  if (wasActive) {
    if (kind === 'resume' && id && droppedOverBin) {
      pos.resumes[id] = { x: startBaseX, y: startBaseY }
      openDeleteConfirm(id)
      return
    }
    schedulePersist()
  } else if (kind === 'resume' && id) {
    onSelectResume(id)
  }
}

// —— 持久化（防抖 500ms，整体覆盖）——
// 2026-09-13 统一简历模型：旧 canvasVersions 渲染路径已删，位置快照只写
// resumes（匹配简历也在其中，按 resume.id 持久化）。
let persistTimer: ReturnType<typeof setTimeout> | null = null
function schedulePersist() {
  if (persistTimer) clearTimeout(persistTimer)
  persistTimer = setTimeout(() => {
    const snapshot: ResumeCanvasPositions = {
      resumes: {},
      stacks: {},
    } as ResumeCanvasPositions
    // 保留回收站中简历的坐标，恢复后回到删除前的位置。只有用户明确
    // 「立即清除」时才移除对应坐标。
    for (const [id, point] of Object.entries(pos.resumes)) {
      snapshot.resumes[id] = { ...point }
    }
    profileStore.patchResumeCanvasPositions(snapshot).catch(() => {})
  }, 500)
}

// —— 点击节点 → 进入选中态（不直接切视图/不直接 setCurrentResume）——
// Phase 1.6：上传简历 / 匹配版本节点的点击统一走"选中态 → 浮动操作面板"，
// 由父组件 ResumeCenterPanel 的 CanvasActionMenu 决定下一步动作。
// 这里只 emit，不写 store，避免触发父的 currentResumeId watch 抢先切到分析。
const emit = defineEmits<{
  (e: 'select-resume', resumeId: string): void
}>()
function onSelectResume(resumeId: string) {
  // 关键修复：不调用 resumeStore.setCurrentResume()。
  // 旧代码这里 setCurrentResume 会触发父组件 currentResumeId watcher
  // 直接切到 analysis mode，导致 CanvasActionMenu 没机会弹出。
  // 改为：父组件在 onResumeSelect / onVersionSelect 中读取目标对象时再
  // 按需 setCurrentResume（菜单的"进入分析/匹配"分支才会触发）。
  // 把 resumeId 透传出去，避免父组件还要去 store 里猜。
  emit('select-resume', resumeId)
}

// —— 上传入口 ——
function goUpload() {
  router.push('/upload')
}

// ============================================================
// 回收站：上传与匹配生成简历均按单份、独立的规则进入回收站
// ============================================================
const recycleBtnRef = ref<HTMLElement | null>(null)
interface BinRect { left: number; top: number; right: number; bottom: number }
function getBinRect(): BinRect {
  const btn = recycleBtnRef.value
  const stage = stageRef.value
  if (btn && stage) {
    const bRect = btn.getBoundingClientRect()
    const sRect = stage.getBoundingClientRect()
    const PAD = 6
    return {
      left: bRect.left - sRect.left + stage.scrollLeft - PAD,
      top: bRect.top - sRect.top + stage.scrollTop - PAD,
      right: bRect.right - sRect.left + stage.scrollLeft + PAD,
      bottom: bRect.bottom - sRect.top + stage.scrollTop + PAD,
    }
  }
  return { left: -1, top: -1, right: -1, bottom: -1 }
}
function nodeOverlapsBin(p: { x: number; y: number }, w: number, h: number): boolean {
  if (stageW.value === 0 || stageH.value === 0) return false
  const bin = getBinRect()
  const nodeLeft = p.x
  const nodeTop = p.y
  const nodeRight = p.x + w
  const nodeBottom = p.y + h
  return nodeLeft <= bin.right && nodeRight >= bin.left && nodeTop <= bin.bottom && nodeBottom >= bin.top
}
const draggingOverBin = ref(false)

// 删除确认弹窗状态
const confirmVisible = ref(false)
const confirmKind = ref<'uploaded' | 'generated'>('uploaded')
const confirmTitle = ref('')
const confirmMessage = ref('')
let pendingDeleteResumeId: string | null = null

// 回收站面板状态
const recycleOpen = ref(false)
const recycleLoading = ref(false)
const recycleItems = ref<ResumeRecord[]>([])
const recycleError = ref('')
const recycleActionId = ref<string | null>(null)
const purgeConfirmId = ref<string | null>(null)
async function loadRecycleBin() {
  recycleLoading.value = true
  recycleError.value = ''
  try {
    recycleItems.value = await resumeStore.fetchRecycleBin()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string; detail?: string } }; message?: string }
    recycleError.value = err?.response?.data?.message || err?.response?.data?.detail || err?.message || '回收站加载失败'
  } finally {
    recycleLoading.value = false
  }
}
function openRecycleBin() {
  recycleOpen.value = true
  void loadRecycleBin()
}
async function onRestore(id: string) {
  if (recycleActionId.value) return
  recycleActionId.value = id
  recycleError.value = ''
  try {
    await resumeStore.restoreResume(id)
    recycleItems.value = recycleItems.value.filter((r) => r.id !== id)
    await loadMatched(true).catch(() => {})
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string; detail?: string } }; message?: string }
    recycleError.value = err?.response?.data?.message || err?.response?.data?.detail || err?.message || '恢复失败'
  } finally {
    recycleActionId.value = null
  }
}
function requestPurge(id: string) {
  if (recycleActionId.value) return
  purgeConfirmId.value = id
}
async function confirmPurge() {
  const id = purgeConfirmId.value
  if (!id || recycleActionId.value) return
  purgeConfirmId.value = null
  recycleActionId.value = id
  recycleError.value = ''
  try {
    await resumeStore.purgeResume(id)
    recycleItems.value = recycleItems.value.filter((r) => r.id !== id)
    delete pos.resumes[id]
    schedulePersist()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string; detail?: string } }; message?: string }
    recycleError.value = err?.response?.data?.message || err?.response?.data?.detail || err?.message || '清除失败'
  } finally {
    recycleActionId.value = null
  }
}

/** 真正执行删除：被确认弹窗复用 */
async function executeSoftDelete(resumeId: string) {
  await resumeStore.deleteResume(resumeId)
  await loadMatched(true).catch(() => {})
}

function openDeleteConfirm(resumeId: string) {
  const r = resumeStore.resumes.find((x) => x.id === resumeId)
  if (!r) return
  pendingDeleteResumeId = resumeId
  const isGenerated = r.source_kind === 'match_generated'
  confirmKind.value = isGenerated ? 'generated' : 'uploaded'
  confirmTitle.value = isGenerated ? '删除这份匹配生成简历？' : '删除这份简历？'
  confirmMessage.value =
    '只会将当前这份简历移入回收站，不影响其他上传或匹配生成的简历。7 天内恢复后，简历内容和关联数据仍可继续使用。'
  confirmVisible.value = true
}

async function confirmDelete() {
  const id = pendingDeleteResumeId
  confirmVisible.value = false
  pendingDeleteResumeId = null
  if (!id) return
  try {
    await executeSoftDelete(id)
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string; detail?: string } }; message?: string }
    alert(err?.response?.data?.message || err?.response?.data?.detail || err?.message || '删除失败')
  }
}
function cancelDelete() {
  confirmVisible.value = false
  pendingDeleteResumeId = null
}

const recycleTitle = computed(() => {
  if (!draggingId.value) {
    return '点击查看回收站；将简历拖到这里可删除（7 天内可恢复）'
  }
  return draggingOverBin.value
    ? '松开即可删除'
    : '将简历拖到这里可删除'
})

function recycleItemName(resume: ResumeRecord): string {
  if (resume.source_kind === 'match_generated') {
    const matched = versions.value.find((v) => v.version_id === resume.id)
    if (matched) {
      return `${matched.company_name || '未知公司'} · ${matched.position_title || '岗位'}（匹配生成）`
    }
    return `匹配生成简历 · ${formatCreatedDate(resume.created_at)}`
  }
  const rawName = (resume.file_key || '').split('/').pop()
  if (!rawName) return `简历 · ${formatCreatedDate(resume.created_at)}`
  try { return decodeURIComponent(rawName) } catch { return rawName }
}

function formatCreatedDate(s: string): string {
  try { return new Date(s).toLocaleDateString('zh-CN') } catch { return '' }
}

/** 格式化回收站项的删除时间。 */
function formatDeletedAt(s: string | null | undefined): string {
  if (!s) return '—'
  try {
    return new Date(s).toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return '—'
  }
}

// —— 界面使用说明（点击气泡，再点按钮或空白关闭）——
const showUsage = ref(false)
function toggleUsage(e: MouseEvent) {
  e.stopPropagation()
  showUsage.value = !showUsage.value
}
function closeUsage() { showUsage.value = false }
const usageItems = [
  { n: '1', text: '画布上的简历卡片都可以拖动，位置会自动保存哦' },
  { n: '2', text: '黑色边框的简历，是你自己上传的原始简历' },
  { n: '3', text: '橙色边框的卡是匹配生成的简历，与上传简历一样都是独立的简历，相互没有关联' },
  { n: '4', text: '点击任一卡片，从弹出的操作面板里选择「进入分析」或「进入匹配」' },
]

// —— 初始化 ——
async function initData() {
  if (!resumeStore.checked) await resumeStore.fetchMyResumes().catch(() => {})
  await loadMatched(true).catch(() => {})
  if (!profileStore.loaded) await profileStore.fetchSource().catch(() => {})
  // 从 store 载入已保存位置（向后兼容老 stacks 字段：stacks 当成 versions）
  const saved = profileStore.source.resume_canvas_positions
  if (saved) {
    pos.resumes = { ...(saved.resumes || {}) }
    pos.versions = { ...(saved.stacks || {}) }
  }
  await nextTick()
  measureStage()
  if (assignMissingResumePositions()) schedulePersist()
  layoutReady.value = true
}
function measureStage() {
  const el = stageRef.value
  if (!el) return
  stageW.value = el.clientWidth
  stageH.value = el.clientHeight
}
function onResize() { measureStage() }

// 简历生成/上传完成后 Store 会实时新增记录。为新增节点分配空闲位置，避免
// 默认落在左上角覆盖已有卡片，并把新坐标同步到后端。
watch(
  () => resumes.value.map((resume) => resume.id),
  async () => {
    if (!layoutReady.value) return
    await nextTick()
    measureStage()
    if (assignMissingResumePositions()) schedulePersist()
  },
  { flush: 'post' },
)

onMounted(() => {
  initData()
  window.addEventListener('resize', onResize)
  window.addEventListener('click', closeUsage)
})
onBeforeUnmount(() => {
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('click', closeUsage)
  if (persistTimer) clearTimeout(persistTimer)
})
</script>

<template>
  <div class="rcv-root">
    <!-- 画板 -->
    <div ref="stageRef" class="rcv-stage" :class="{ 'rcv-stage--ready': layoutReady }">
      <!-- 上传简历节点 -->
      <div
        v-for="r in canvasResumes"
        :key="'r-' + r.id"
        v-show="layoutReady"
        class="rcv-node rcv-node--resume"
        :class="{ 'is-dragging': draggingId === r.id }"
        :style="{ left: r.p.x + 'px', top: r.p.y + 'px', zIndex: nodeZ[r.id] || 1 }"
        @pointerdown="onPointerDown($event, 'resume', r.id, r.p.x, r.p.y)"
      >
        <ResumeCanvasCard :resume="r.resume" />
        <span v-if="conflictResumeIds.has(r.id)" class="rcv-resume-conflict">重复经历待到知识库处理</span>
      </div>

      <!-- 空状态：无简历 -->
      <div v-if="layoutReady && resumes.length === 0" class="rcv-empty">
        <div class="rcv-empty-mark">空</div>
        <p>还没有上传过简历。</p>
        <button class="rcv-upload-fab" @click="goUpload">立即上传</button>
      </div>

      <!-- 匹配库加载失败提示 -->
      <div v-if="layoutReady && matchedError && versions.length === 0" class="rcv-err">
        匹配简历加载失败 · <button class="rcv-err-retry" @click="loadMatched(true)">重试</button>
      </div>
    </div>

    <!-- 右上角按钮组：回收站 + 界面使用说明 + 上传简历 -->
    <div class="rcv-topbar">
      <button
        ref="recycleBtnRef"
        type="button"
        class="rcv-recycle-btn rcv-recycle-btn--inline"
        :class="{ 'is-hover': draggingOverBin }"
        :title="recycleTitle"
        @click.stop="openRecycleBin"
      >
        <span class="rcv-recycle-icon">🗑</span>
        <span class="rcv-recycle-text">回收站</span>
      </button>
      <button class="rcv-usage-btn" :class="{ active: showUsage }" @click="toggleUsage($event)">
        <span class="q-mark">?</span>界面使用说明
      </button>
      <button class="rcv-upload-fab rcv-upload-top" @click="goUpload">
        <span class="plus">＋</span> 上传简历
      </button>
      <!-- 使用说明气泡卡片 -->
      <Transition name="rcv-usage">
        <div v-if="showUsage" class="rcv-usage-pop" @click.stop>
          <div class="rcv-usage-head">画布界面说明</div>
          <ol class="rcv-usage-list">
            <li v-for="u in usageItems" :key="u.n">
              <span class="rcv-usage-num">{{ u.n }}</span>
              <span class="rcv-usage-text">{{ u.text }}</span>
            </li>
          </ol>
          <div class="rcv-usage-tip">点击空白处关闭 ✕</div>
        </div>
      </Transition>
    </div>

    <!-- 删除确认弹窗 -->
    <Transition name="rcv-confirm">
      <div v-if="confirmVisible" class="rcv-confirm-mask" @click.self="cancelDelete">
        <div class="rcv-confirm" role="dialog" aria-modal="true">
          <div class="rcv-confirm-icon" :class="`is-${confirmKind}`">
            {{ confirmKind === 'uploaded' ? '⚠' : '🗑' }}
          </div>
          <h3 class="rcv-confirm-title">{{ confirmTitle }}</h3>
          <p class="rcv-confirm-msg">{{ confirmMessage }}</p>
          <div class="rcv-confirm-foot">
            <button type="button" class="rcv-confirm-btn cancel" @click="cancelDelete">取消</button>
            <button type="button" class="rcv-confirm-btn danger" @click="confirmDelete">确认删除</button>
          </div>
        </div>
      </div>
    </Transition>

    <!-- 回收站面板 -->
    <Transition name="rcv-bin-panel">
      <div v-if="recycleOpen" class="rcv-bin-mask" @click.self="recycleOpen = false">
        <div class="rcv-bin-panel" role="dialog" aria-modal="true">
          <header class="rcv-bin-head">
            <span class="rcv-bin-icon">🗑</span>
            <div class="rcv-bin-title-wrap">
              <h3 class="rcv-bin-title">回收站</h3>
              <span class="rcv-bin-sub">删除后保留 7 天，过期物理清除</span>
            </div>
            <button type="button" class="rcv-bin-close" @click="recycleOpen = false" aria-label="关闭">✕</button>
          </header>
          <div class="rcv-bin-body">
            <div v-if="recycleLoading" class="rcv-bin-state">
              <span class="rcv-bin-spinner"></span>
              <p>加载中…</p>
            </div>
            <div v-else-if="recycleItems.length === 0" class="rcv-bin-state">
              <p class="rcv-bin-empty">回收站是空的</p>
            </div>
            <ul v-else class="rcv-bin-list">
              <li v-for="r in recycleItems" :key="r.id" class="rcv-bin-item">
                <div class="rcv-bin-item-main">
                  <div class="rcv-bin-item-name">
                    {{ recycleItemName(r) }}
                  </div>
                  <div class="rcv-bin-item-meta">
                    <span>删除于 {{ formatDeletedAt(r.deleted_at) }}</span>
                    <span class="rcv-remaining" v-if="r.days_until_purge != null">
                      {{ r.days_until_purge > 0 ? `剩 ${r.days_until_purge} 天清除` : '不足 1 天清除' }}
                    </span>
                  </div>
                </div>
                <div class="rcv-bin-item-actions">
                  <button type="button" class="rcv-bin-btn primary" :disabled="recycleActionId !== null" @click="onRestore(r.id)">
                    {{ recycleActionId === r.id ? '处理中…' : '恢复' }}
                  </button>
                  <button type="button" class="rcv-bin-btn danger" :disabled="recycleActionId !== null" @click="requestPurge(r.id)">立即清除</button>
                </div>
              </li>
            </ul>
            <p v-if="recycleError" class="rcv-bin-error" role="alert">{{ recycleError }}</p>
          </div>
        </div>
      </div>
    </Transition>

    <Transition name="rcv-confirm">
      <div v-if="purgeConfirmId" class="rcv-confirm-mask" @click.self="purgeConfirmId = null">
        <div class="rcv-confirm" role="dialog" aria-modal="true">
          <div class="rcv-confirm-icon is-uploaded">⚠</div>
          <h3 class="rcv-confirm-title">立即清除这份简历？</h3>
          <p class="rcv-confirm-msg">简历内容及仅属于它的数据将被永久删除，此操作无法恢复。其他独立简历不会被删除。</p>
          <div class="rcv-confirm-foot">
            <button type="button" class="rcv-confirm-btn cancel" @click="purgeConfirmId = null">取消</button>
            <button type="button" class="rcv-confirm-btn danger" @click="confirmPurge">立即清除</button>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.rcv-root {
  position: relative;
  height: 100%;
  min-height: 0;
  background: var(--bg);
}
.rcv-stage {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: auto;
  background-color: #ece7dc;
  background-image: radial-gradient(#d4cec0 1px, transparent 1px);
  background-size: 16px 16px;
}
.rcv-node {
  position: absolute;
  cursor: grab;
  transition: transform 0.18s ease;
}
.rcv-node:hover { transform: translateY(-2px); }
.rcv-node.is-dragging { cursor: grabbing; transform: none; }
.rcv-node--resume { width: 150px; }
.rcv-node--version { width: 130px; }

/* —— 上传按钮 —— */
.rcv-upload-fab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  background: var(--ink);
  color: var(--paper);
  border: 1px solid var(--ink);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.18s;
}
.rcv-upload-fab:hover {
  background: var(--accent);
  border-color: var(--accent);
}
.rcv-upload-fab .plus { font-size: 16px; line-height: 1; }
.rcv-upload-top {
  position: absolute;
  top: 14px;
  right: 18px;
  z-index: 30;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
}

/* —— 空状态 —— */
.rcv-empty {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  color: var(--muted);
}
.rcv-empty-mark {
  width: 56px;
  height: 56px;
  border-radius: 50%;
  border: 2px dashed var(--gray-mid);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-serif-cn);
  font-size: 20px;
  color: var(--gray-mid);
}
.rcv-empty p {
  margin: 0;
  font-family: var(--font-body);
  font-size: 14px;
}

/* —— 错误提示 —— */
.rcv-err {
  position: absolute;
  bottom: 20px;
  left: 50%;
  transform: translateX(-50%);
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 12px;
  color: var(--muted);
  z-index: 30;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
}
.rcv-err-retry {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
}

/* —— 顶部按钮组：使用说明 + 上传简历 —— */
.rcv-topbar {
  position: absolute;
  top: 14px;
  right: 18px;
  z-index: 30;
  display: flex;
  align-items: center;
  gap: 10px;
}
.rcv-upload-top {
  position: static;
}
.rcv-resume-conflict {
  position: absolute;
  top: -9px;
  right: -14px;
  z-index: 8;
  padding: 4px 8px;
  border-radius: 999px;
  background: #c63e2d;
  color: #fff;
  font-size: 9px;
  font-weight: 700;
  white-space: nowrap;
  box-shadow: 0 3px 9px rgba(158, 43, 28, .25);
  pointer-events: none;
}
.rcv-usage-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  background: rgba(255, 255, 255, 0.9);
  color: rgba(42, 40, 37, 0.88);
  border: 1px solid rgba(42, 40, 37, 0.22);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.18s;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
}
.rcv-usage-btn:hover,
.rcv-usage-btn.active {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--paper);
}
.rcv-usage-btn .q-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-weight: 800;
  font-size: 12px;
  line-height: 1;
}
.rcv-usage-btn.active .q-mark {
  background: #fff;
  color: var(--accent);
}

/* 使用说明气泡卡片 */
.rcv-usage-pop {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  width: 360px;
  max-width: calc(100vw - 36px);
  padding: 16px 18px 14px;
  background: rgba(252, 249, 242, 0.98);
  border: 1px solid rgba(42, 40, 37, 0.18);
  border-radius: 14px;
  box-shadow: 0 16px 48px rgba(0, 0, 0, 0.2);
  z-index: 31;
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
}
.rcv-usage-pop::before {
  content: '';
  position: absolute;
  bottom: 100%;
  right: 34px;
  border: 7px solid transparent;
  border-bottom-color: rgba(252, 249, 242, 0.98);
}
.rcv-usage-head {
  font-family: 'Noto Serif SC', serif;
  font-size: 15px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.92);
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px dashed rgba(42, 40, 37, 0.15);
  letter-spacing: 0.03em;
}
.rcv-usage-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rcv-usage-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.rcv-usage-num {
  flex-shrink: 0;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-family: 'DM Mono', monospace;
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 1px;
}
.rcv-usage-text {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12.5px;
  line-height: 1.7;
  color: rgba(42, 40, 37, 0.82);
  flex: 1;
}
.rcv-usage-tip {
  margin-top: 12px;
  padding-top: 8px;
  border-top: 1px dashed rgba(42, 40, 37, 0.12);
  text-align: right;
  font-size: 10.5px;
  letter-spacing: 0.08em;
  color: rgba(42, 40, 37, 0.45);
  font-family: var(--font-mono);
}
.rcv-usage-enter-active,
.rcv-usage-leave-active {
  transition: opacity 0.2s ease, transform 0.2s cubic-bezier(0.34, 1.4, 0.64, 1);
}
.rcv-usage-enter-from,
.rcv-usage-leave-to {
  opacity: 0;
  transform: translateY(-6px) scale(0.96);
}

/* —— 节点 hover：触发子 card 内部 tooltip 显示 —— */
.rcv-node--resume:hover :deep(.rcc-tooltip),
.rcv-node--version:hover :deep(.mrv-tooltip) {
  opacity: 1;
  visibility: visible;
  transform: translateX(-50%) translateY(0);
}
.rcv-node.is-dragging :deep(.rcc-tooltip),
.rcv-node.is-dragging :deep(.mrv-tooltip) {
  opacity: 0 !important;
  visibility: hidden !important;
}

/* ============================================================
   回收站（topbar 内联按钮） + 删除确认弹窗 + 回收站面板
   ============================================================ */
.rcv-recycle-btn--inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  background: rgba(255, 255, 255, 0.9);
  color: rgba(42, 40, 37, 0.72);
  border: 1.5px dashed rgba(42, 40, 37, 0.28);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.18s ease;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
}
.rcv-recycle-btn--inline .rcv-recycle-icon {
  font-size: 16px;
  line-height: 1;
}
.rcv-recycle-btn--inline:hover {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
  border-style: solid;
}
.rcv-recycle-btn--inline.is-hover {
  background: rgba(220, 38, 38, 0.92);
  color: #fff;
  border-color: rgba(220, 38, 38, 1);
  border-style: solid;
  transform: scale(1.04);
  box-shadow: 0 8px 24px rgba(220, 38, 38, 0.32);
}
.rcv-recycle-btn--inline.is-hover .rcv-recycle-icon {
  animation: rcv-bin-shake 0.4s ease infinite;
}
@keyframes rcv-bin-shake {
  0%, 100% { transform: rotate(0deg); }
  25% { transform: rotate(-12deg); }
  75% { transform: rotate(12deg); }
}

/* —— 删除确认弹窗 —— */
.rcv-confirm-mask {
  position: fixed;
  inset: 0;
  z-index: 200;
  background: rgba(20, 20, 20, 0.45);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.rcv-confirm {
  width: 440px;
  max-width: 100%;
  background: rgba(252, 249, 242, 0.99);
  border: 1px solid rgba(42, 40, 37, 0.15);
  border-radius: 14px;
  padding: 24px 22px 20px;
  box-shadow:
    0 20px 50px rgba(0, 0, 0, 0.24),
    0 0 0 6px rgba(252, 249, 242, 0.4);
  text-align: center;
}
.rcv-confirm-icon {
  width: 56px;
  height: 56px;
  margin: 0 auto 12px;
  border-radius: 50%;
  background: rgba(42, 40, 37, 0.08);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  line-height: 1;
}
.rcv-confirm-icon.is-uploaded {
  background: rgba(220, 38, 38, 0.12);
  color: #dc2626;
}
.rcv-confirm-icon.is-generated {
  background: rgba(42, 40, 37, 0.08);
  color: rgba(42, 40, 37, 0.8);
}
.rcv-confirm-title {
  margin: 0 0 8px;
  font-family: 'Noto Serif SC', serif;
  font-size: 17px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.9);
}
.rcv-confirm-msg {
  margin: 0 0 18px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  line-height: 1.7;
  color: rgba(42, 40, 37, 0.72);
  text-align: left;
  background: rgba(220, 38, 38, 0.05);
  padding: 10px 12px;
  border-radius: 8px;
  border-left: 3px solid rgba(220, 38, 38, 0.5);
}
.rcv-confirm-foot {
  display: flex;
  gap: 10px;
  justify-content: center;
}
.rcv-confirm-btn {
  padding: 8px 22px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s;
}
.rcv-confirm-btn.cancel {
  background: transparent;
  color: rgba(42, 40, 37, 0.7);
  border-color: rgba(42, 40, 37, 0.18);
}
.rcv-confirm-btn.cancel:hover {
  background: rgba(42, 40, 37, 0.06);
  border-color: rgba(42, 40, 37, 0.3);
}
.rcv-confirm-btn.danger {
  background: #dc2626;
  color: #fff;
  border-color: #dc2626;
}
.rcv-confirm-btn.danger:hover {
  background: #b91c1c;
  border-color: #b91c1c;
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(220, 38, 38, 0.3);
}
.rcv-confirm-enter-active,
.rcv-confirm-leave-active {
  transition: opacity 0.2s ease;
}
.rcv-confirm-enter-active .rcv-confirm,
.rcv-confirm-leave-active .rcv-confirm {
  transition: transform 0.24s cubic-bezier(0.34, 1.4, 0.64, 1), opacity 0.2s ease;
}
.rcv-confirm-enter-from,
.rcv-confirm-leave-to {
  opacity: 0;
}
.rcv-confirm-enter-from .rcv-confirm,
.rcv-confirm-leave-to .rcv-confirm {
  opacity: 0;
  transform: translateY(10px) scale(0.96);
}

/* —— 回收站面板 —— */
.rcv-bin-mask {
  position: fixed;
  inset: 0;
  z-index: 200;
  background: rgba(20, 20, 20, 0.4);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.rcv-bin-panel {
  width: 520px;
  max-width: 100%;
  max-height: calc(100vh - 48px);
  display: flex;
  flex-direction: column;
  background: rgba(252, 249, 242, 0.99);
  border: 1px solid rgba(42, 40, 37, 0.15);
  border-radius: 16px;
  box-shadow:
    0 22px 60px rgba(0, 0, 0, 0.24),
    0 0 0 6px rgba(252, 249, 242, 0.4);
  overflow: hidden;
}
.rcv-bin-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 18px 22px 14px;
  border-bottom: 1px solid rgba(42, 40, 37, 0.08);
}
.rcv-bin-icon {
  font-size: 22px;
  line-height: 1;
}
.rcv-bin-title-wrap {
  flex: 1;
}
.rcv-bin-title {
  margin: 0;
  font-family: 'Noto Serif SC', serif;
  font-size: 17px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.9);
}
.rcv-bin-sub {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.5);
}
.rcv-bin-close {
  width: 28px;
  height: 28px;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: rgba(42, 40, 37, 0.4);
  font-size: 15px;
  cursor: pointer;
  transition: background 0.15s;
}
.rcv-bin-close:hover {
  background: rgba(42, 40, 37, 0.08);
  color: rgba(42, 40, 37, 0.7);
}
.rcv-bin-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px 18px 18px;
}
.rcv-bin-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 48px 24px;
  color: var(--muted, #888);
}
.rcv-bin-spinner {
  width: 22px;
  height: 22px;
  border: 2px solid var(--border, #e8e8ea);
  border-top-color: var(--accent, #0891b2);
  border-radius: 50%;
  animation: rcv-spin 0.8s linear infinite;
}
@keyframes rcv-spin {
  to { transform: rotate(360deg); }
}
.rcv-bin-empty {
  margin: 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
}
.rcv-bin-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rcv-bin-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  background: rgba(255, 255, 255, 0.7);
  border: 1px solid rgba(42, 40, 37, 0.1);
  border-radius: 10px;
  transition: border-color 0.15s;
}
.rcv-bin-item:hover {
  border-color: rgba(42, 40, 37, 0.2);
}
.rcv-bin-item-main {
  flex: 1;
  min-width: 0;
}
.rcv-bin-item-name {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13.5px;
  font-weight: 500;
  color: rgba(42, 40, 37, 0.85);
  word-break: break-all;
  margin-bottom: 4px;
}
.rcv-bin-item-meta {
  display: flex;
  gap: 10px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.5);
}
.rcv-remaining {
  color: #b91c1c;
  font-weight: 600;
}
.rcv-bin-item-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}
.rcv-bin-btn {
  padding: 5px 12px;
  border: 1px solid transparent;
  border-radius: 6px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s;
}
.rcv-bin-btn.primary {
  background: rgba(42, 40, 37, 0.92);
  color: rgba(250, 246, 236, 1);
}
.rcv-bin-btn.primary:hover {
  background: #0891b2;
  border-color: #0891b2;
}
.rcv-bin-btn.danger {
  background: transparent;
  color: #dc2626;
  border-color: #fca5a5;
}
.rcv-bin-btn.danger:hover {
  background: #dc2626;
  color: #fff;
  border-color: #dc2626;
}
.rcv-bin-btn:disabled {
  cursor: wait;
  opacity: 0.55;
  transform: none;
}
.rcv-bin-error {
  margin: 12px 2px 0;
  padding: 9px 11px;
  border-radius: 8px;
  background: rgba(220, 38, 38, 0.08);
  color: #b91c1c;
  font-size: 12px;
  line-height: 1.5;
}
.rcv-bin-panel-enter-active,
.rcv-bin-panel-leave-active {
  transition: opacity 0.22s ease;
}
.rcv-bin-panel-enter-active .rcv-bin-panel,
.rcv-bin-panel-leave-active .rcv-bin-panel {
  transition: transform 0.26s cubic-bezier(0.34, 1.4, 0.64, 1), opacity 0.22s ease;
}
.rcv-bin-panel-enter-from,
.rcv-bin-panel-leave-to {
  opacity: 0;
}
.rcv-bin-panel-enter-from .rcv-bin-panel,
.rcv-bin-panel-leave-to .rcv-bin-panel {
  opacity: 0;
  transform: translateY(12px) scale(0.96);
}
</style>
