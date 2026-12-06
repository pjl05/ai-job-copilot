<script setup lang="ts">
/**
 * MatchingPanel — 匹配模式右栏（区域编辑与匹配模式 §Phase C）
 *
 * 两态：
 *   - 无 activeJobMatchingId：单入口按钮 → 打开 MatchingUploadModal 分步新建
 *     （选方式 → 上传 → 填公司岗位 → 确认开始）。提交成功 emit('created', id)。
 *   - 有 activeJobMatchingId：展示匹配流水线产生的只读结果消息与功能卡片。
 *     右栏不提供自由对话，也不提供生成后的迭代修改。
 */
import {
  computed,
  nextTick,
  onBeforeUnmount,
  ref,
  useTemplateRef,
  watch,
} from 'vue'
import {
  useJobMatchingChatStore,
  type LocalMessage,
  type JobMatchingPhase,
} from '@/stores/jobMatchingChat'
import { useJobMatchingStore, type JobMatching } from '@/stores/jobMatching'
import { useResumeVersions } from '@/composables/useResumeVersions'
import { renderMarkdown } from '@/utils/markdown'
import MatchingUploadModal from './MatchingUploadModal.vue'
import ResumeVersionCard from './ResumeVersionCard.vue'
import ParagraphCompareModal from './ParagraphCompareModal.vue'
import MatchingInterviewGuideCard from './MatchingInterviewGuideCard.vue'
import ApplicationPackCard from './ApplicationPackCard.vue'
import MatchingArtifactModal from './MatchingArtifactModal.vue'

const props = defineProps<{
  resumeId: string | null
  activeJobMatchingId: string | null
}>()

const emit = defineEmits<{
  created: [id: string]
}>()

const jmStore = useJobMatchingStore()
const chatStore = useJobMatchingChatStore()
// 匹配流程内的临时生成结果预览。分析区不提供版本切换。
// currentVersionId 非空时表示正在预览本次匹配生成的结果；从简历库进入的
// 独立简历均直接使用 resumeId，此值为 null。
const { selectVersion: selectResumeVersion, currentVersionId } =
  useResumeVersions()

// ============================================================
// 态一：入口按钮 + 上传 Modal
// ============================================================
const modalOpen = ref(false)

// === 匹配生成等待提示弹窗 ===
// 放在 MatchingPanel（而非 MatchingUploadModal）的原因：
//   created 后父组件会切换 activeJobMatchingId，把 v-if="!activeJobMatchingId"
//   包裹的 MatchingUploadModal 整个卸载。若弹窗在 Modal 内部，会跟着消失。
//   把状态挂在本组件，弹窗 DOM 也在本组件的 <Teleport> 里，组件不被卸载就不消失。
const waitingDialogOpen = ref(false)
function openWaitingDialog() {
  waitingDialogOpen.value = true
}
function closeWaitingDialog() {
  waitingDialogOpen.value = false
}

function onModalCreated(id: string) {
  modalOpen.value = false
  // 弹出"生成等待"提示（在 emit('created') 之前，确保切到态二后弹窗仍显示）
  openWaitingDialog()
  emit('created', id)
}

// ============================================================
// 态二：匹配流水线结果
// ============================================================
const currentJm = ref<JobMatching | null>(null)
const messageListRef = useTemplateRef<HTMLDivElement>('messageListRef')

// thinking 计时
const nowTick = ref(Date.now())
let thinkingTimer: ReturnType<typeof setInterval> | null = null

const isStreaming = computed(() =>
  chatStore.messages.some((m) => m.status === 'streaming'),
)
watch(
  isStreaming,
  (streaming) => {
    if (streaming && !thinkingTimer) {
      thinkingTimer = setInterval(() => {
        nowTick.value = Date.now()
      }, 1000)
    } else if (!streaming && thinkingTimer) {
      clearInterval(thinkingTimer)
      thinkingTimer = null
    }
  },
  { immediate: true },
)

// ============================================================
// 自动流程只负责分析与生成匹配简历。简历完成后，面试指南和网申包由用户
// 通过底部按钮分别按需生成，二者互不依赖。
// ============================================================
const currentPhase = computed(() => chatStore.currentPhase)
const requestedArtifact = ref<'guide' | 'pack' | null>(null)

const streamingArtifact = computed<'guide' | 'pack' | null>(() => {
  const current = [...chatStore.messages].reverse().find((m) => m.status === 'streaming')
  if (current?.kind === 'GUIDE_CARD') return 'guide'
  if (current?.kind === 'APP_PACK_CARD') return 'pack'
  return requestedArtifact.value
})

/** 阶段提示条文案（前 4 阶段显示）。 */
const phaseBannerText = computed(() => {
  if (!chatStore.phaseStreaming) return ''
  switch (currentPhase.value) {
    default:
      if (streamingArtifact.value === 'guide') return '正在生成面试指南…'
      if (streamingArtifact.value === 'pack') return '正在生成岗位网申包…'
      if (currentPhase.value === 'ANALYZE') return '阶段 1/2 · 整体匹配分析中…'
      if (currentPhase.value === 'RESUME_GENERATE') return '阶段 2/2 · 按 JD 重写简历中…'
      return ''
  }
})

/** header 阶段标签文案（前 4 阶段显示）。 */
const phaseLabel = computed(() => {
  switch (currentPhase.value) {
    case 'ANALYZE':
      return '分析中'
    case 'RESUME_GENERATE':
      return '简历生成'
    default:
      if (streamingArtifact.value === 'guide') return '指南生成'
      if (streamingArtifact.value === 'pack') return '网申包生成'
      return '简历已生成'
  }
})

/** 重新生成网申包（failed 重试，由 APP_PACK_CARD 卡片的「重新生成」按钮触发）。 */
async function onPackRegenerate() {
  await onPackAction()
}

/** jm 分析任务状态轮询 timer（status 非 DONE 时每 3s 拉一次）。 */
let jmStatusTimer: ReturnType<typeof setTimeout> | null = null
function cancelJmStatusPoll() {
  if (jmStatusTimer) {
    clearTimeout(jmStatusTimer)
    jmStatusTimer = null
  }
}

/** 轮询 jm.status 直到 DONE/FAILED，然后触发 autoAdvance。
 *  分析任务（OCR + 匹配）通常几秒到几十秒，最多轮询 40 次（120s）。 */
async function pollJmStatus(jmId: string, attempt = 0) {
  cancelJmStatusPoll()
  if (attempt >= 40) return
  try {
    const jm = await jmStore.fetchJobMatching(jmId)
    currentJm.value = jm
    if (jm.status === 'DONE') {
      await autoAdvancePipeline(jmId, jm.status)
      return
    }
    if (jm.status === 'FAILED') return
  } catch {
    // 容错：继续轮询
  }
  jmStatusTimer = setTimeout(() => pollJmStatus(jmId, attempt + 1), 3000)
}

/** 自动衔接流水线：只推进到匹配简历生成并自动应用。
 *  - ANALYZE + jm DONE + 无 ANALYSIS 消息 → startAnalyzeStream → 递归
 *  - RESUME_GENERATE + 无 RESUME_CARD 消息 → startResumeVariantStream → 自动应用
 *  - 简历应用完成后停止，等待用户生成指南或网申包。 */
async function autoAdvancePipeline(jmId: string, jmStatus?: string) {
  if (chatStore.phaseStreaming) return
  const phase = chatStore.currentPhase
  const msgs = chatStore.messages
  const hasAnalysis = msgs.some((m) => m.kind === 'ANALYSIS')
  const hasResumeCard = msgs.some((m) => m.kind === 'RESUME_CARD')

  if (phase === 'ANALYZE') {
    if (jmStatus && jmStatus !== 'DONE') {
      // 分析任务未完成，启动轮询
      pollJmStatus(jmId)
      return
    }
    if (hasAnalysis) return
    const r = await chatStore.startAnalyzeStream(jmId)
    await nextTick()
    scrollToBottom()
    if (r.ok && r.phase === 'RESUME_GENERATE') {
      // 继续推进到简历生成
      await autoAdvancePipeline(jmId, jmStatus)
    }
  } else if (phase === 'RESUME_GENERATE') {
    if (hasResumeCard) return // 已生成，等用户 apply
    const r = await chatStore.startResumeVariantStream(jmId)
    await nextTick()
    scrollToBottom()
    // 首版简历生成后自动应用（默认名），随后停止自动流程。
    if (r.ok && r.version_id) {
      await autoApplyFirstVersion(jmId, r.version_id)
    }
  }
}

// 切换 activeJobMatchingId：拉历史 / 重置 / 触发自动衔接
//
// 导航恢复优化：WorkspaceLayout 没有 keep-alive，切到其他菜单再切回时
// MatchingPanel 会被销毁重建。onBeforeUnmount 不再调 chatStore.reset()
// （消息持久），所以重新挂载时 chatStore.currentJobMatchingId 可能仍是
// 同一个 jm 且消息已加载。此时跳过 reset+fetchHistory，直接复用 store
// 里的消息，避免空白闪烁。仅当切换到不同 jm / 无 jm / 上次流被中断时
// 才走完整的 reset+fetchHistory 路径。
watch(
  () => props.activeJobMatchingId,
  async (id) => {
    cancelJmStatusPoll()
    chatStore.stopPhaseStream()

    // 同一 jm 且消息已加载且无中断的流式消息 → 直接复用（用户导航回来）
    const sameJm = id && chatStore.currentJobMatchingId === id
    const hasMessages = chatStore.messages.length > 0
    const hasStreaming = chatStore.messages.some((m) => m.status === 'streaming')
    if (sameJm && hasMessages && !hasStreaming) {
      // currentJm 元信息可能因组件重建丢失，补拉一次（容错）
      if (!currentJm.value) {
        try {
          currentJm.value = await jmStore.fetchJobMatching(id)
        } catch {
          // 容错：拿不到元信息也可展示已缓存的结果
        }
      }
      await nextTick()
      scrollToBottom()
      return
    }

    // 不同 jm / 无消息 / 流被中断 → 完整 reset + fetch
    chatStore.reset()
    currentJm.value = null
    if (!id) return
    try {
      currentJm.value = await jmStore.fetchJobMatching(id)
    } catch {
      // 容错：拿不到元信息也可展示已缓存的结果
    }
    // 从 jm 元信息同步当前阶段，并传入 fetchHistory 以正确推导卡片 applied 状态
    const phase = (currentJm.value as JobMatching & { phase?: string })?.phase
    const phaseTyped = phase as JobMatchingPhase | undefined
    await chatStore.fetchHistory(id, phaseTyped)
    if (phaseTyped) chatStore.setCurrentPhase(phaseTyped)
    await nextTick()
    scrollToBottom()
    // 触发自动衔接（分析任务未完成时会启动轮询）
    autoAdvancePipeline(id, currentJm.value?.status)
  },
  { immediate: true },
)

watch(
  () => chatStore.messages.length,
  async () => {
    await nextTick()
    scrollToBottom()
  },
)

function scrollToBottom() {
  if (messageListRef.value) {
    messageListRef.value.scrollTop = messageListRef.value.scrollHeight
  }
}

/** 用户是否在消息列表底部附近（用于判断流式生成时是否自动滚动）。
 *  用户主动上滑查看历史时不强制拉回底部，避免打断阅读。 */
function isNearBottom(): boolean {
  if (!messageListRef.value) return true
  const el = messageListRef.value
  return el.scrollHeight - el.scrollTop - el.clientHeight < 180
}

/** 流式生成时自动滚动到底部：阶段流进行中每 150ms 检查一次，
 *  仅在用户位于底部附近时滚动（避免打断用户上滑查看历史）。
 *  流式结束后再滚动一次确保最终内容可见。 */
const anyStreaming = computed(() => chatStore.phaseStreaming)
let streamScrollTimer: ReturnType<typeof setInterval> | null = null
watch(anyStreaming, (streaming) => {
  if (streaming) {
    if (streamScrollTimer) clearInterval(streamScrollTimer)
    streamScrollTimer = setInterval(() => {
      if (isNearBottom()) scrollToBottom()
    }, 150)
  } else {
    if (streamScrollTimer) {
      clearInterval(streamScrollTimer)
      streamScrollTimer = null
    }
    nextTick(() => scrollToBottom())
  }
})

onBeforeUnmount(() => {
  if (thinkingTimer) clearInterval(thinkingTimer)
  if (streamScrollTimer) clearInterval(streamScrollTimer)
  cancelJmStatusPoll()
  chatStore.stopPhaseStream()
  // 不调 chatStore.reset()：消息留在 store 里，用户切到其他菜单再切回时
  // watch(activeJobMatchingId) 会检测到同一 jm 已加载 → 直接复用消息，
  // 避免空白闪烁。仅切换到不同 jm / 流被中断时才 reset+fetch。
})

function thinkingElapsedSec(m: LocalMessage): number {
  if (!m.streamStartedAt) return 0
  const end = m.status === 'streaming' ? nowTick.value : m.streamStartedAt + 1
  return Math.max(1, Math.round((end - m.streamStartedAt) / 1000))
}
function toggleThinking(m: LocalMessage) {
  m.thinkingExpanded = !m.thinkingExpanded
}
function thinkingPreview(m: LocalMessage): string {
  const text = (m.content || '').replace(/\s+/g, ' ').trim()
  return text.length > 40 ? text.slice(0, 40) + '…' : text || '（思考内容为空）'
}
function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
}

/** Pre-render assistant markdown → HTML（与 RegionChatPanel 一致）。
 *  流式中由模板直接文本插值，避免增量 markdown 重渲染卡顿；流式结束才走这里。 */
function assistantHtml(content: string): string {
  return renderMarkdown(content || '')
}

// ============================================================
// 卡片事件处理（ResumeVersionCard / MatchingInterviewGuideCard）
// ============================================================

/** 首版简历自动应用：用默认名 apply，通知左侧刷新预览后停止自动流程。
 *  apply 失败时不抛错（store 已写 error），用户可手动点"应用"按钮重试。 */
async function autoApplyFirstVersion(jmId: string, versionId: string) {
  const r = await chatStore.applyResumeVersion(jmId, versionId, 'JD 适配版')
  if (r.ok) {
    // 直接切换左侧预览到新应用版本。
    selectResumeVersion(versionId)
  }
}

/** 手动应用首版简历；成功后等待用户选择后续产物。 */
async function onCardApply(versionId: string, versionName: string) {
  if (!props.activeJobMatchingId) return
  const r = await chatStore.applyResumeVersion(
    props.activeJobMatchingId,
    versionId,
    versionName,
  )
  if (r.ok) {
    // 直接切换左侧预览到新应用版本。
    selectResumeVersion(versionId)
  }
}

const resumeReady = computed(() =>
  !!chatStore.appliedVersionId &&
  ['GUIDE_GENERATE', 'APPLICATION_PACK_GENERATE', 'CHAT_OPEN'].includes(currentPhase.value),
)
const latestGuideId = computed(() =>
  [...chatStore.messages].reverse().find((m) => m.kind === 'GUIDE_CARD' && m.interview_guide_id)?.interview_guide_id ?? null,
)
const guideStatus = computed<'idle' | 'generating' | 'ready' | 'failed'>(() => {
  if (chatStore.phaseStreaming && streamingArtifact.value === 'guide') return 'generating'
  const id = latestGuideId.value
  if (!id) return 'idle'
  const card = chatStore.guideCards[id]
  if (card?.error) return 'failed'
  return card?.done ? 'ready' : card?.streaming ? 'generating' : 'idle'
})
const latestPackId = computed(() =>
  chatStore.packCard.pack_id ||
  [...chatStore.messages].reverse().find((m) => m.kind === 'APP_PACK_CARD' && m.application_pack_id)?.application_pack_id ||
  null,
)
const packStatus = computed(() => chatStore.packCard.status)

const artifactModalOpen = ref(false)
const artifactModalKind = ref<'guide' | 'pack'>('guide')
const artifactModalId = ref<string | null>(null)

function openArtifact(kind: 'guide' | 'pack', id: string | null) {
  if (!id) return
  artifactModalKind.value = kind
  artifactModalId.value = id
  artifactModalOpen.value = true
}

async function onGuideAction() {
  if (guideStatus.value === 'ready') {
    openArtifact('guide', latestGuideId.value)
    return
  }
  if (!props.activeJobMatchingId || chatStore.phaseStreaming) return
  requestedArtifact.value = 'guide'
  await chatStore.startInterviewGuideStream(props.activeJobMatchingId)
  requestedArtifact.value = null
  await nextTick()
  scrollToBottom()
}

async function onPackAction() {
  if (packStatus.value === 'done') {
    openArtifact('pack', latestPackId.value)
    return
  }
  if (!props.activeJobMatchingId || chatStore.phaseStreaming) return
  requestedArtifact.value = 'pack'
  await chatStore.startAutoGeneratePack(props.activeJobMatchingId)
  requestedArtifact.value = null
  await nextTick()
  scrollToBottom()
}

/** 换个版本：再生成一个简历版本（按需追加，仅 RESUME_GENERATE 阶段可用）。 */
async function onCardRegenerate() {
  if (!props.activeJobMatchingId) return
  if (chatStore.phaseStreaming) return
  // 防御：该按钮仅在 RESUME_GENERATE 阶段显示（canRegenerate=false 时隐藏），
  // 但 onCardRegenerate 也可能被旧路径调用，这里再校验一次避免 409。
  if (chatStore.currentPhase !== 'RESUME_GENERATE') return
  await chatStore.startResumeVariantStream(props.activeJobMatchingId)
  await nextTick()
  scrollToBottom()
}

/** 查看预览：在匹配流程内直接切换左侧预览到指定生成结果。 */
function onCardPreview(versionId: string) {
  selectResumeVersion(versionId)
}

// ============================================================
// 三层溯源对比 modal（ParagraphCompareModal）
// ============================================================
/** 对比 modal 是否打开。 */
const compareModalOpen = ref(false)
/** 当前打开对比 modal 的版本 id（用于从 chatStore.versionCards 取数据）。 */
const compareVersionId = ref<string>('')

/** 对比 modal 渲染所需数据（直接从 versionCards 取，保持单向数据流）。 */
const compareModalData = computed(() => {
  const card = chatStore.versionCards[compareVersionId.value]
  if (!card) {
    return {
      sectionComparisons: [],
      knowledgeItems: [],
      compressionStatus: 'none' as string,
      finalPageCount: 0,
      versionName: '',
    }
  }
  return {
    sectionComparisons: card.section_comparisons || [],
    knowledgeItems: card.knowledge_items || [],
    compressionStatus: card.compression_status || 'none',
    finalPageCount: card.final_page_count ?? 0,
    versionName: card.version_name || '',
  }
})

/** ResumeVersionCard 上「查看三层溯源对比」被点击 → 打开 modal。 */
function onCardCompare(versionId: string) {
  compareVersionId.value = versionId
  compareModalOpen.value = true
}

function closeCompareModal() {
  compareModalOpen.value = false
}

/** 重试阶段流（失败后）：根据消息 kind 决定重试哪个阶段。 */
async function onPhaseRetry(m: LocalMessage) {
  if (!props.activeJobMatchingId || chatStore.phaseStreaming) return
  if (m.kind === 'ANALYSIS') {
    await chatStore.startAnalyzeStream(props.activeJobMatchingId)
  } else if (m.kind === 'RESUME_CARD') {
    await chatStore.startResumeVariantStream(props.activeJobMatchingId)
  } else if (m.kind === 'GUIDE_CARD') {
    await chatStore.startInterviewGuideStream(props.activeJobMatchingId)
  }
  await nextTick()
  scrollToBottom()
}

/** 停止阶段流（用户点"停止生成"）。 */
function stopPhaseStream() {
  chatStore.stopPhaseStream()
}

// —— 当前 jm 元信息 ——
const jmStatusTone = computed<'ok' | 'warn' | 'live' | 'idle'>(() => {
  const s = currentJm.value?.status
  if (s === 'DONE') return 'ok'
  if (s === 'FAILED') return 'warn'
  if (s === 'PENDING' || s === 'EXTRACTING' || s === 'ANALYZING') return 'live'
  return 'idle'
})
const jmStatusLabel = computed(() => {
  switch (currentJm.value?.status) {
    case 'PENDING': return '排队中'
    case 'EXTRACTING': return '识别中'
    case 'ANALYZING': return '分析中'
    case 'DONE': return '已完成'
    case 'FAILED': return '失败'
    default: return ''
  }
})
</script>

<template>
  <!-- 匹配生成等待提示弹窗（Teleport 到 body，不受 MatchingPanel 内部 v-if 影响） -->
  <Teleport to="body">
    <Transition name="mp-wait">
      <div
        v-if="waitingDialogOpen"
        class="mpw-mask"
        role="dialog"
        aria-modal="true"
        aria-labelledby="mpw-title"
        @click.self="closeWaitingDialog"
      >
        <section class="mpw">
          <header class="mpw-head">
            <span class="mpw-icon" aria-hidden="true">⏳</span>
            <h3 id="mpw-title" class="mpw-title">匹配分析已启动</h3>
          </header>
          <div class="mpw-body">
            <p class="mpw-line">生成过程需要几分钟的时间，请耐心等待。</p>
            <p class="mpw-line mpw-warn">
              ⚠ 如果退出或者切换页面可能会中断此次匹配。
            </p>
            <p class="mpw-line">你可以刷几个短视频后来查看结果 👇</p>
            <a
              class="mpw-link"
              href="https://www.douyin.com/"
              target="_blank"
              rel="noopener noreferrer"
            >点击直达抖音 → https://www.douyin.com/</a>
          </div>
          <footer class="mpw-foot">
            <button
              type="button"
              class="mpw-btn mpw-btn-primary"
              @click="closeWaitingDialog"
            >我知道了</button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>

  <div class="mp">
    <!-- ============ 态一：入口按钮 + 上传 Modal ============ -->
    <template v-if="!activeJobMatchingId">
      <header class="mp-head">
        <div class="mp-head-l">
          <span class="mp-type-dot"></span>
          <span class="mp-type-label">岗位匹配 · 新建</span>
        </div>
      </header>

      <div class="mp-entry-wrap">
        <button
          type="button"
          class="mp-entry"
          :disabled="!resumeId"
          @click="modalOpen = true"
        >
          <span class="mp-entry-icon">+</span>
          <span class="mp-entry-title">上传岗位 JD</span>
          <span class="mp-entry-sub">开始一次新的匹配分析</span>
        </button>
        <p v-if="!resumeId" class="mp-entry-warn">请先在左侧选择一份简历</p>
      </div>

      <MatchingUploadModal
        :open="modalOpen"
        :resume-id="resumeId"
        :resume-version-id="currentVersionId"
        @created="onModalCreated"
        @close="modalOpen = false"
      />
    </template>

    <!-- ============ 态二：匹配流水线结果 ============ -->
    <template v-else>
      <header class="mp-head">
        <div class="mp-head-l">
          <span class="mp-type-dot"></span>
          <span class="mp-type-label">
            {{ currentJm ? `${currentJm.company_name || '未命名公司'} · ${currentJm.position_title || '未命名岗位'}` : '岗位匹配结果' }}
          </span>
          <span
            v-if="jmStatusLabel"
            :class="['mp-status-tag', `tone-${jmStatusTone}`]"
          >{{ jmStatusLabel }}</span>
          <span v-if="currentJm?.status === 'DONE' && currentJm.match_score != null" class="mp-score-tag">
            SCORE {{ currentJm.match_score }}
          </span>
          <span class="mp-phase-tag">
            {{ phaseLabel }}
          </span>
        </div>
      </header>

      <!-- 分析失败提示 -->
      <div v-if="currentJm?.status === 'FAILED'" class="mp-jm-error">
        匹配分析失败：{{ currentJm.error_message || '未知原因' }}
      </div>

      <!-- 消息流 -->
      <div ref="messageListRef" class="mp-messages">
        <template v-if="chatStore.loadingHistory && chatStore.messages.length === 0">
          <div class="mp-loading">加载历史…</div>
        </template>
        <template v-else-if="chatStore.messages.length === 0">
          <div class="mp-empty">
            <div class="mp-empty-mark">匹</div>
            <p class="mp-empty-title">正在准备匹配结果</p>
            <p class="mp-empty-sub">系统将完成岗位分析并生成适配简历。</p>
          </div>
        </template>
        <template v-else>
          <template v-for="m in chatStore.messages" :key="m.id">
            <!-- ============ SYSTEM_NOTICE：居中浅色提示条 ============ -->
            <div v-if="m.kind === 'SYSTEM_NOTICE'" class="mp-notice">
              <span class="mp-notice-icon">◆</span>
              <span class="mp-notice-text">{{ m.content }}</span>
            </div>

            <!-- ============ RESUME_CARD：简历版本卡片 ============ -->
            <div v-else-if="m.kind === 'RESUME_CARD'" class="mp-msg assistant">
              <div class="mp-msg-avatar">A</div>
              <div class="mp-msg-bubble mp-msg-bubble-card">
                <!-- 流式中（version_id 未就绪）：展示进度文本 -->
                <template v-if="!m.resume_version_id">
                  <div class="mp-thinking-head">
                    <span class="mp-thinking-dot" />
                    <span>正在重写简历…</span>
                    <span class="mp-thinking-elapsed">{{ thinkingElapsedSec(m) }}s</span>
                  </div>
                  <div class="mp-content">{{ m.content }}<span class="mp-cursor">▋</span></div>
                </template>
                <!-- 完成：渲染版本卡片 -->
                <ResumeVersionCard
                  v-else
                  :version-id="m.resume_version_id"
                  :can-regenerate="currentPhase === 'RESUME_GENERATE'"
                  @apply="onCardApply"
                  @regenerate="onCardRegenerate"
                  @preview="onCardPreview"
                  @compare="onCardCompare"
                  @retry="onPhaseRetry(m)"
                />
                <div v-if="m.status === 'failed'" class="mp-meta">
                  <button class="mp-retry" @click="onPhaseRetry(m)">重试生成</button>
                </div>
              </div>
            </div>

            <!-- ============ GUIDE_CARD：面试指南卡片 ============ -->
            <div v-else-if="m.kind === 'GUIDE_CARD'" class="mp-msg assistant">
              <div class="mp-msg-avatar">A</div>
              <div class="mp-msg-bubble mp-msg-bubble-card">
                <MatchingInterviewGuideCard
                  v-if="m.interview_guide_id"
                  :guide-id="m.interview_guide_id"
                  @retry="onPhaseRetry(m)"
                  @view="(id) => openArtifact('guide', id)"
                />
                <!-- 流式中（guide_id 未就绪） -->
                <template v-else>
                  <div class="mp-thinking-head">
                    <span class="mp-thinking-dot" />
                    <span>正在生成面试指南…</span>
                    <span class="mp-thinking-elapsed">{{ thinkingElapsedSec(m) }}s</span>
                  </div>
                  <div class="mp-content">{{ m.content }}<span class="mp-cursor">▋</span></div>
                </template>
                <div v-if="m.status === 'failed'" class="mp-meta">
                  <button class="mp-retry" @click="onPhaseRetry(m)">重试生成</button>
                </div>
              </div>
            </div>

            <!-- ============ APP_PACK_CARD：岗位网申包卡片（与 GUIDE_CARD 同构）============ -->
            <div v-else-if="m.kind === 'APP_PACK_CARD'" class="mp-msg assistant">
              <div class="mp-msg-avatar">A</div>
              <div class="mp-msg-bubble mp-msg-bubble-card">
                <ApplicationPackCard
                  v-if="m.application_pack_id"
                  :pack-id="m.application_pack_id"
                  @regenerate="onPackRegenerate"
                  @view="(id) => openArtifact('pack', id)"
                />
                <template v-else>
                  <div class="mp-content">{{ m.content }}</div>
                </template>
              </div>
            </div>

            <!-- ============ ANALYSIS：匹配分析（markdown 流式）============ -->
            <div
              v-else-if="m.kind === 'ANALYSIS'"
              class="mp-msg assistant"
              :class="{ failed: m.status === 'failed' }"
            >
              <div class="mp-msg-avatar">A</div>
              <div class="mp-msg-bubble">
                <!-- AI 流式中 -->
                <template v-if="m.status === 'streaming'">
                  <div class="mp-thinking-head">
                    <span class="mp-thinking-dot" />
                    <span>分析中…</span>
                    <span class="mp-thinking-elapsed">{{ thinkingElapsedSec(m) }}s</span>
                  </div>
                  <div class="mp-content">{{ m.content }}<span class="mp-cursor">▋</span></div>
                </template>
                <!-- AI 已完成流式（可折叠思考过程） -->
                <template v-else-if="m.wasStreamed">
                  <button type="button" class="mp-thinking-toggle" @click="toggleThinking(m)">
                    <span class="mp-thinking-arrow" :class="{ expanded: m.thinkingExpanded }">▶</span>
                    <span>已思考 {{ thinkingElapsedSec(m) }}s</span>
                    <span class="mp-thinking-prev">{{ thinkingPreview(m) }}</span>
                  </button>
                  <div v-if="m.thinkingExpanded" class="mp-thinking-expanded">{{ m.content }}</div>
                  <div class="mp-md mp-content"><div class="mp-md-body" v-html="assistantHtml(m.content)"></div></div>
                </template>
                <!-- AI 普通（非 streamed） -->
                <template v-else>
                  <div class="mp-md mp-content"><div class="mp-md-body" v-html="assistantHtml(m.content)"></div></div>
                </template>
                <div class="mp-meta">
                  <span>{{ formatTime(m.created_at) }}</span>
                  <span v-if="m.status === 'failed'" class="mp-meta-state">失败</span>
                </div>
              </div>
            </div>
          </template>
        </template>
      </div>

      <!-- 错误提示 -->
      <div v-if="chatStore.error" class="mp-error">
        {{ chatStore.error }}
        <button @click="chatStore.clearError()">×</button>
      </div>

      <!-- 阶段提示条（前 3 阶段流式中显示） -->
      <div v-if="phaseBannerText" class="mp-phase-banner">
        <span class="mp-phase-banner-dot"></span>
        <span>{{ phaseBannerText }}</span>
      </div>

      <!-- 匹配右栏只展示生成结果，不提供自由对话或迭代修改。 -->
      <div v-if="chatStore.phaseStreaming" class="mp-input-bar mp-streaming-bar">
        <span class="mp-streaming-text">AI 正在处理…</span>
        <button class="mp-btn-stop" @click="stopPhaseStream">停止生成</button>
      </div>
      <div v-else-if="resumeReady" class="mp-artifact-actions">
        <button
          type="button"
          class="mp-artifact-btn guide"
          :disabled="chatStore.phaseStreaming || guideStatus === 'generating'"
          @click="onGuideAction"
        >
          <span class="mp-artifact-icon">📖</span>
          <span>
            <b>{{ guideStatus === 'ready' ? '查看面试指南' : guideStatus === 'failed' ? '重新生成面试指南' : '生成面试指南' }}</b>
            <small>{{ guideStatus === 'ready' ? '在弹窗中查看与导出' : '基于岗位与适配简历按需生成' }}</small>
          </span>
        </button>
        <button
          type="button"
          class="mp-artifact-btn pack"
          :disabled="chatStore.phaseStreaming || packStatus === 'generating'"
          @click="onPackAction"
        >
          <span class="mp-artifact-icon">📦</span>
          <span>
            <b>{{ packStatus === 'done' ? '查看网申包' : packStatus === 'failed' ? '重新生成网申包' : '生成网申包' }}</b>
            <small>{{ packStatus === 'done' ? '在弹窗中查看与复制' : '提取并整理岗位网申所需信息' }}</small>
          </span>
        </button>
      </div>
      <div v-else class="mp-complete-bar is-pending">
        匹配流程处理中
      </div>

      <!-- 三层溯源对比 modal（ResumeVersionCard 的「查看三层溯源对比」触发） -->
      <ParagraphCompareModal
        :open="compareModalOpen"
        :section-comparisons="compareModalData.sectionComparisons"
        :knowledge-items="compareModalData.knowledgeItems"
        :compression-status="compareModalData.compressionStatus"
        :final-page-count="compareModalData.finalPageCount"
        :version-name="compareModalData.versionName"
        @close="closeCompareModal"
      />

      <MatchingArtifactModal
        :open="artifactModalOpen"
        :kind="artifactModalKind"
        :artifact-id="artifactModalId"
        @close="artifactModalOpen = false"
      />

    </template>
  </div>
</template>

<style scoped>
.mp {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bg);
}

.mp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  background: var(--paper);
  border-bottom: 1px solid var(--gray-faint);
  border-left: 3px solid var(--accent);
}
.mp-head-l {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.mp-type-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--accent);
  flex-shrink: 0;
}
.mp-type-label {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.05em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mp-status-tag {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.06em;
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid var(--gray-faint);
  flex-shrink: 0;
}
.mp-status-tag.tone-ok { color: #0e7c66; background: rgba(14, 124, 102, 0.08); border-color: rgba(14, 124, 102, 0.35); }
.mp-status-tag.tone-warn { color: #c0392b; background: rgba(192, 57, 43, 0.08); border-color: rgba(192, 57, 43, 0.35); }
.mp-status-tag.tone-live { color: var(--accent); background: var(--accent-soft); border-color: rgba(230, 74, 31, 0.35); }
.mp-score-tag {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.1em;
  color: var(--accent);
  background: var(--accent-soft);
  padding: 1px 6px;
  border-radius: 3px;
  flex-shrink: 0;
}
.mp-phase-tag {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: #0891b2;
  background: rgba(8, 145, 178, 0.08);
  border: 1px solid rgba(8, 145, 178, 0.3);
  padding: 1px 6px;
  border-radius: 3px;
  flex-shrink: 0;
  animation: mp-phase-pulse 1.6s ease-in-out infinite;
}
@keyframes mp-phase-pulse {
  0%, 100% { opacity: 0.75; }
  50% { opacity: 1; }
}

/* ===== 态一：入口按钮 ===== */
.mp-entry-wrap {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px 24px;
  gap: 12px;
}
.mp-entry {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 36px 48px;
  background: var(--paper);
  border: 2px dashed var(--gray-faint);
  border-radius: 14px;
  cursor: pointer;
  transition: all 0.18s;
  max-width: 420px;
}
.mp-entry:hover:not(:disabled) {
  border-color: var(--accent);
  border-style: solid;
  background: var(--accent-soft);
  transform: translateY(-1px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.06);
}
.mp-entry:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.mp-entry-icon {
  width: 48px;
  height: 48px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
  font-weight: 300;
}
.mp-entry-title {
  font-family: var(--font-serif-cn);
  font-size: 17px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.04em;
}
.mp-entry-sub {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
}
.mp-entry-warn {
  margin: 0;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--accent);
}

/* ===== 态二：匹配流水线结果 ===== */
.mp-jm-error {
  padding: 10px 20px;
  font-size: 12px;
  color: #c0392b;
  background: rgba(192, 57, 43, 0.06);
  border-bottom: 1px solid rgba(192, 57, 43, 0.2);
}

/* ===== SYSTEM_NOTICE：居中浅色提示条 ===== */
.mp-notice {
  align-self: center;
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: 88%;
  padding: 8px 16px;
  background: var(--accent-soft);
  border: 1px dashed rgba(230, 74, 31, 0.3);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--ink-soft);
  text-align: center;
  line-height: 1.5;
}
.mp-notice-icon {
  color: var(--accent);
  font-size: 10px;
  flex-shrink: 0;
}
.mp-notice-text {
  flex: 1;
}
.mp-messages {
  flex: 1;
  overflow-y: auto;
  padding: 20px 28px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}
.mp-loading {
  margin: auto;
  text-align: center;
  color: var(--muted);
  font-size: 12px;
  padding: 24px;
}
.mp-empty {
  margin: auto;
  text-align: center;
  padding: 40px 12px;
  color: var(--muted);
}
.mp-empty-mark {
  width: 48px;
  height: 48px;
  margin: 0 auto 12px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-serif-cn);
  font-size: 20px;
  font-weight: 700;
  transform: rotate(-3deg);
}
.mp-empty-title {
  font-family: var(--font-serif-cn);
  font-size: 18px;
  font-weight: 700;
  color: var(--ink);
  margin: 0 0 6px;
}
.mp-empty-sub {
  font-size: 12px;
  margin: 0;
  line-height: 1.6;
}

.mp-msg {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}
.mp-msg-avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  flex-shrink: 0;
}
.mp-msg-bubble {
  max-width: 80%;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
}
/* 卡片气泡：去掉内边距，让 ResumeVersionCard / MatchingInterviewGuideCard
   自管理 padding（卡片自带 14px 16px）。保留 max-width 与圆角边框。 */
.mp-msg-bubble-card {
  padding: 0;
  background: transparent;
  border: none;
  max-width: 88%;
}
.mp-content {
  font-family: var(--font-body);
  font-size: 14px;
  line-height: 1.7;
  color: var(--ink);
  white-space: pre-wrap;
  word-break: break-word;
}
/* AI markdown 容器：取消 pre-wrap（markdown 已用 <p> 分段，再 pre-wrap
   会把 HTML 里的换行符也按真实换行渲染，造成段落间距翻倍） */
.mp-md.mp-content {
  white-space: normal;
}
.mp-cursor {
  display: inline-block;
  color: var(--accent);
  animation: mp-blink 1s step-end infinite;
}
.mp-thinking-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--muted);
  margin-bottom: 6px;
  text-transform: uppercase;
}
.mp-thinking-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: mp-pulse 1.2s ease-in-out infinite;
}
.mp-thinking-elapsed {
  margin-left: auto;
  color: var(--muted);
}
.mp-thinking-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  text-align: left;
  background: var(--accent-soft);
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 5px 10px;
  margin-bottom: 8px;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.12em;
  color: var(--accent);
  cursor: pointer;
  transition: all 0.15s;
}
.mp-thinking-toggle:hover {
  border-color: var(--accent);
}
.mp-thinking-arrow {
  display: inline-block;
  font-size: 9px;
  transition: transform 0.2s;
}
.mp-thinking-arrow.expanded {
  transform: rotate(90deg);
}
.mp-thinking-prev {
  margin-left: auto;
  font-family: var(--font-body);
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0;
  text-transform: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 60%;
}
.mp-thinking-expanded {
  border-left: 2px solid var(--gray-faint);
  padding: 6px 10px;
  margin-bottom: 8px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  white-space: pre-wrap;
}
.mp-meta {
  margin-top: 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: 0.05em;
  display: flex;
  gap: 8px;
  align-items: center;
}
.mp-meta-state {
  color: var(--muted);
}
.mp-retry {
  background: transparent;
  border: none;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--accent);
  cursor: pointer;
}
.mp-msg.failed .mp-content {
  color: #c0392b;
}

.mp-error {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 20px;
  font-size: 12px;
  color: #c0392b;
  background: rgba(192, 57, 43, 0.06);
}
.mp-error button {
  border: none;
  background: transparent;
  color: #c0392b;
  cursor: pointer;
  font-size: 14px;
}

/* ===== 阶段提示条（生成阶段流式中显示） ===== */
.mp-phase-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 20px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  color: #0891b2;
  background: rgba(8, 145, 178, 0.06);
  border-top: 1px solid rgba(8, 145, 178, 0.15);
  flex-shrink: 0;
}
.mp-phase-banner-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #0891b2;
  animation: mp-phase-pulse 1.2s ease-in-out infinite;
  flex-shrink: 0;
}

.mp-input-bar {
  display: flex;
  gap: 10px;
  padding: 12px 20px;
  border-top: 1px solid var(--gray-faint);
  background: var(--paper);
  align-items: flex-end;
  flex-shrink: 0;
}
.mp-btn-stop {
  padding: 8px 16px;
  border: 1px solid var(--ink);
  border-radius: 8px;
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.mp-btn-stop {
  background: transparent;
  color: var(--accent);
  border-color: var(--accent);
}
.mp-btn-stop:hover {
  background: var(--accent-soft);
}

/* ===== 流水线处理中 ===== */
.mp-streaming-bar {
  justify-content: center;
  gap: 14px;
}
.mp-streaming-text {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  letter-spacing: 0.04em;
}

.mp-artifact-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 14px 18px;
  border-top: 1px solid var(--gray-faint);
  background: var(--paper);
  flex-shrink: 0;
}
.mp-artifact-btn {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
  padding: 12px 14px;
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--font-body);
  text-align: left;
  cursor: pointer;
  transition: border-color .16s ease, transform .16s ease, box-shadow .16s ease;
}
.mp-artifact-btn:hover:not(:disabled) {
  border-color: var(--accent);
  transform: translateY(-1px);
  box-shadow: 0 5px 14px rgba(0, 0, 0, .06);
}
.mp-artifact-btn:disabled { opacity: .55; cursor: wait; }
.mp-artifact-icon { font-size: 21px; flex-shrink: 0; }
.mp-artifact-btn > span:last-child { display: flex; flex-direction: column; min-width: 0; gap: 3px; }
.mp-artifact-btn b { font-size: 13px; font-weight: 600; }
.mp-artifact-btn small { color: var(--muted); font-size: 10px; line-height: 1.4; }
.mp-artifact-btn.guide { border-left: 3px solid #0891b2; }
.mp-artifact-btn.pack { border-left: 3px solid var(--accent); }

.mp-complete-bar {
  padding: 12px 20px;
  border-top: 1px solid var(--gray-faint);
  background: var(--paper);
  color: #0e7c66;
  font-family: var(--font-body);
  font-size: 12px;
  text-align: center;
  flex-shrink: 0;
}
.mp-complete-bar.is-pending {
  color: var(--muted);
}

@media (max-width: 760px) {
  .mp-artifact-actions { grid-template-columns: 1fr; }
}

/* —— 匹配生成等待提示弹窗 —— */
.mpw-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 17, 22, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2100; /* 高于主模态（2000） */
  padding: 24px;
  backdrop-filter: blur(2px);
}
.mpw {
  width: min(720px, 92vw);
  background: var(--paper, #faf5ee);
  border-radius: 14px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  box-shadow: 0 28px 72px rgba(0, 0, 0, 0.3);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.mpw-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 22px 32px 14px;
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
}
.mpw-icon {
  font-size: 26px;
  line-height: 1;
}
.mpw-title {
  margin: 0;
  font-family: var(--font-serif-cn, "Source Han Serif SC", serif);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  letter-spacing: 0.04em;
}
.mpw-body {
  padding: 22px 32px 8px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.mpw-line {
  margin: 0;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 15px;
  line-height: 1.85;
  color: var(--ink-soft, #2a3142);
}
.mpw-warn {
  color: var(--accent, #d9461f);
  background: rgba(217, 70, 31, 0.06);
  border-left: 3px solid var(--accent, #d9461f);
  padding: 10px 14px;
  border-radius: 0 6px 6px 0;
}
.mpw-link {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  align-self: flex-start;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 15px;
  font-weight: 600;
  color: var(--accent, #d9461f);
  text-decoration: none;
  background: rgba(217, 70, 31, 0.08);
  border: 1px solid rgba(217, 70, 31, 0.25);
  border-radius: 8px;
  padding: 10px 16px;
  transition: all 0.15s;
}
.mpw-link:hover {
  color: #fff;
  background: var(--accent, #d9461f);
  border-color: var(--accent, #d9461f);
}
.mpw-foot {
  display: flex;
  justify-content: flex-end;
  padding: 14px 32px 22px;
}
.mpw-btn {
  padding: 9px 22px;
  border-radius: 8px;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s;
  border: 1px solid transparent;
}
.mpw-btn-primary {
  background: var(--accent, #d9461f);
  color: #fff;
  border-color: var(--accent, #d9461f);
}
.mpw-btn-primary:hover {
  background: #c93d18;
  border-color: #c93d18;
}

/* —— 等待弹窗 Transition —— */
.mp-wait-enter-active,
.mp-wait-leave-active {
  transition: opacity 0.2s ease;
}
.mp-wait-enter-active .mpw,
.mp-wait-leave-active .mpw {
  transition: transform 0.22s ease, opacity 0.2s ease;
}
.mp-wait-enter-from,
.mp-wait-leave-to {
  opacity: 0;
}
.mp-wait-enter-from .mpw,
.mp-wait-leave-to .mpw {
  transform: translateY(8px) scale(0.98);
  opacity: 0;
}

.mp-hidden {
  display: none !important;
}

@keyframes mp-blink { 50% { opacity: 0; } }
@keyframes mp-pulse {
  0%, 80%, 100% { opacity: 0.3; transform: scale(0.8); }
  40% { opacity: 1; transform: scale(1.1); }
}

/* ============================================================
   AI 消息 markdown 渲染（从 RegionChatPanel 移植，前缀 rcp→mp）
   —— utils/markdown.ts 输出的 HTML 自带 Tailwind 暗色 class
   （text-zinc-300 / text-white / bg-white/10 等），在浅色主题下
   会变成"白字白底"看不见。这里用 :deep() 强制覆盖，让 AI 回复
   的标题/列表/加粗/代码/引用在纸色背景上正常排版。
   ============================================================ */
.mp-md-body :deep(h1),
.mp-md-body :deep(h2),
.mp-md-body :deep(h3),
.mp-md-body :deep(h4),
.mp-md-body :deep(h5),
.mp-md-body :deep(h6) {
  color: var(--ink);
  font-family: var(--font-serif-cn);
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.4;
}
.mp-md-body :deep(h1) {
  font-size: 15px;
  margin: 10px 0 4px;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--gray-faint);
}
.mp-md-body :deep(h2) {
  font-size: 14px;
  margin: 8px 0 4px;
  padding-bottom: 3px;
  border-bottom: 1px solid var(--gray-faint);
}
.mp-md-body :deep(h3) {
  font-size: 13px;
  color: var(--accent);
  margin: 6px 0 3px;
}
.mp-md-body :deep(h4) {
  font-size: 13px;
  color: var(--ink);
  margin: 6px 0 3px;
  font-weight: 600;
}
.mp-md-body :deep(h5) {
  font-size: 12px;
  color: var(--ink);
  margin: 4px 0 2px;
  font-weight: 600;
}
.mp-md-body :deep(h6) {
  font-size: 12px;
  color: var(--muted);
  margin: 4px 0 2px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.mp-md-body :deep(h1:first-child),
.mp-md-body :deep(h2:first-child),
.mp-md-body :deep(h3:first-child),
.mp-md-body :deep(h4:first-child),
.mp-md-body :deep(h5:first-child),
.mp-md-body :deep(h6:first-child) {
  margin-top: 0;
}
.mp-md-body :deep(p) {
  margin: 4px 0;
  line-height: 1.7;
}
.mp-md-body :deep(p):first-child {
  margin-top: 0;
}
.mp-md-body :deep(p):last-child {
  margin-bottom: 0;
}
.mp-md-body :deep(p) + :deep(p) {
  margin-top: 6px;
}
.mp-md-body :deep(strong) {
  color: var(--ink);
  font-weight: 700;
}
.mp-md-body :deep(em) {
  color: var(--ink);
  font-style: italic;
}
.mp-md-body :deep(code) {
  /* 覆盖 markdown.ts 输出的 bg-white/10（暗主题色） */
  background: var(--bg-deep) !important;
  color: var(--accent) !important;
  padding: 1px 6px !important;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.88em;
  border: 1px solid var(--gray-faint);
}
.mp-md-body :deep(ul),
.mp-md-body :deep(ol) {
  /* 覆盖 markdown.ts 输出的暗色 text-zinc-300 */
  color: var(--ink) !important;
  margin: 4px 0;
  padding-left: 1.4rem;
}
.mp-md-body :deep(ul) {
  list-style-type: disc;
}
.mp-md-body :deep(ol) {
  list-style-type: decimal;
}
.mp-md-body :deep(li) {
  margin: 2px 0;
  line-height: 1.65;
  color: var(--ink);
}
.mp-md-body :deep(li::marker) {
  color: var(--accent);
}
.mp-md-body :deep(blockquote) {
  /* 覆盖 markdown.ts 输出的暗色 text-zinc-400；
     --muted (#6E6557) 偏淡看不清，改用 --ink-soft (#1B2230) */
  color: var(--ink-soft) !important;
  border-left: 2px solid var(--accent);
  padding: 4px 12px;
  margin: 6px 0;
  background: var(--bg-deep);
  border-radius: 0 4px 4px 0;
  font-style: italic;
}
.mp-md-body :deep(a) {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 2px;
}
.mp-md-body :deep(a:hover) {
  opacity: 0.75;
}
/* 顶层容器没有额外间距 —— 让 .mp-content 的 padding 接管 */
.mp-md-body {
  font-size: 14px;
  line-height: 1.7;
  color: var(--ink);
}

</style>
