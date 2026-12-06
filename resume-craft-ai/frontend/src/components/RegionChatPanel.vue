<script setup lang="ts">
/**
 * RegionChatPanel — 区域 AI 对话面板（区域列表与AI对话 §六.2 / §七）
 *
 * 复用 SectionChatPanel 的 SSE 流式架构（streamSSE / follow_ups polling /
 * AbortController / 思考过程可视化），差异点：
 *   - 没有 drawer / Teleport —— 始终内嵌在 ResumeCenterPanel 右栏（inline 模式）
 *   - 没有侧边栏 + 抽屉过渡样式，使用干净的 fill-parent 布局
 *   - API 路径走 /chats/by-region/...
 *   - 输入框在 archive / orphan 时 disable + 改 placeholder
 *   - 头部展示 region.type_label + color（color 来自 REGION_TYPES meta）
 *
 * 数据流：
 *   - props.chatId + props.isReadOnly 由父 (ResumeCenterPanel) 注入
 *   - props.streamError / props.error 提示
 *   - 父调用 store.ensureChat + store.loadHistory 后传 chatId 进 props
 *   - 用户发送 → 本组件直接调 streamSSE(stream URL) + store 缓存消息
 */
import {
  computed,
  nextTick,
  onBeforeUnmount,
  ref,
  useTemplateRef,
  watch,
} from 'vue'
import axios from 'axios'
import { streamSSE } from '@/utils/sse'
import { renderMarkdown } from '@/utils/markdown'
import { useRegionChatStore } from '@/stores/regionChat'
import { useDocumentPreview } from '@/composables/useDocumentPreview'
import { REGION_TYPES } from '@/types/document'
import type { RegionLocalMessage } from '@/types/regionChat'
import type { FollowUpResponse, RewriteHistoryItem, RewriteHistoryResponse, RewriteResponse, RewriteVariant } from '@/types/rewrite'
import { parseFollowUpResponse } from '@/types/rewrite'
import RewriteCompareModal from '@/components/RewriteCompareModal.vue'
import { useVoiceInput } from '@/composables/useVoiceInput'

const props = defineProps<{
  chatId: string | null
  /** 当前 region 是否已归档 / 孤立（只读）—— 由父组件根据 store.isRegionReadOnly 算出。 */
  isReadOnly: boolean
  /** 区域类型 (用于头部配色标签) */
  regionType: string | null
  /** 区域中文标签 */
  regionTypeLabel: string | null
  /** 用于顶部面板标题 */
  panelTitle?: string
  /** 当前简历 id —— 区域内容编辑回填用 */
  resumeId?: string | null
  /** 当前区域 id —— 区域内容编辑回填用 */
  regionId?: string | null
  /** 当前区域绑定的段落原文（拼接），手动编辑时预填 */
  regionText?: string
}>()

const regionChatStore = useRegionChatStore()
const { reloadDocument } = useDocumentPreview()

// 历史加载状态来自 store（loadHistory 在 chatId watch 里调用）。
// 模板用它显示"加载历史…"占位。
const loadingHistory = computed(() => regionChatStore.loadingHistory)

// ensureChat 进行中（新区域首次点击，POST /chats/by-region 未返回）。
// 期间 chatId 仍是 null，但区别于"未选区域"——显示「正在创建对话…」
// 而非「先从左侧选一个区域」，避免用户误以为点击无效。
const creatingChat = computed(() => regionChatStore.creatingChat)

// 所有本地消息组件级 state（按 chatId 缓存，避免切换 region 丢失）
const messages = ref<RegionLocalMessage[]>([])
const newMessage = ref('')
const sending = ref(false)
const error = ref('')
// follow-up 响应（spec §4.4：从 string[] 改为 FollowUpResponse | null）
// 当 offer_modification=true 时，渲染「帮你自动修改」按钮
const followUps = ref<FollowUpResponse | null>(null)

// —— 区域内容编辑回填（第4点）——
// 复用一个内联编辑器，两个入口：头部「编辑区域内容」（预填当前 regionText）
// 与 AI 消息「应用到简历」（预填该 AI 回复）。保存 → POST edit → reloadDocument
// → LeftPanel PNG + overlay 同步刷新。
const editing = ref(false)
const editText = ref('')
const editSource = ref<'manual' | 'ai'>('manual')
const applying = ref(false)
const editError = ref('')

function openEditorManual() {
  if (props.isReadOnly || !props.regionId) return
  editSource.value = 'manual'
  editText.value = props.regionText ?? ''
  editError.value = ''
  editing.value = true
}
function openEditorFromAi(content: string) {
  if (props.isReadOnly || !props.regionId) return
  editSource.value = 'ai'
  editText.value = content
  editError.value = ''
  editing.value = true
}
function cancelEdit() {
  editing.value = false
  editText.value = ''
  editError.value = ''
}
async function applyEdit() {
  if (!props.resumeId || !props.regionId || applying.value) return
  const text = editText.value.trim()
  if (!text) {
    editError.value = '内容不能为空'
    return
  }
  applying.value = true
  editError.value = ''
  try {
    await axios.post(
      `/api/v1/documents/${props.resumeId}/regions/${props.regionId}/edit`,
      { new_text: text, source: editSource.value },
    )
    await reloadDocument(props.resumeId)
    editing.value = false
    editText.value = ''
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    editError.value = err?.response?.data?.detail || err?.message || '应用失败，请重试'
  } finally {
    applying.value = false
  }
}

// —— 对话式自动修改流程（spec §四）——
// 与上面的 applyEdit（手动编辑）流程不同：
//   1. follow-up 返回 offer_modification=true → 显示「帮你自动修改」按钮
//   2. 用户点击 → 调 generate-rewrite → 弹出 RewriteCompareModal 对比模态
//   3. 用户在模态中点击「采纳并应用」→ 调 /edit?format_mode=preserve → 刷新预览
// 复用后端 region_rewriter chain + PythonDocxEditor.apply_rewrite（保留段落格式）。
const generatingRewrite = ref(false)  // 正在调 generate-rewrite（首次，~15s）
const generatingVariant = ref(false)   // 正在调 generate-variant（按需，~15s）
const compareOpen = ref(false)         // 对比模态是否打开
const compareSummary = ref('')         // 改写概要（模态顶部展示）
const compareVariants = ref<RewriteVariant[]>([])  // 多版本改写供切换
const compareRewrites = ref<RewriteResponse['rewrites']>([])  // 当前选中版本的 rewrites
const applyingCompare = ref(false)     // 正在调 /edit 应用（3-5s 重渲染）
const compareError = ref('')           // 模态内错误
// —— 历史版本入口（头部「手动调整」左侧）——
// 区域切换时拉取缓存，点击「历史版本」按钮展开 popover 展示。
// 选中一条历史 → 打开 RewriteCompareModal 单版本展示 → 可直接采纳回填。
const headHistory = ref<RewriteHistoryItem[]>([])  // 该区域历史改写记录
const headHistoryLoading = ref(false)  // 正在拉历史
const historyPopoverOpen = ref(false)   // 头部历史 popover 开关
const historyCount = computed(() => headHistory.value.length)

// 乐观检测：用户消息含修改类关键词时，AI 回答完成后立即显示按钮，
// 不等 follow-up 异步生成（follow-up 要再调 LLM，会延迟几秒）
const optimisticOffer = ref(false)
const MODIFICATION_KEYWORDS = ['修改', '改写', '重写', '优化', '完善', '润色', '提升', '改进', '调整', '重做']

// —— 修改模式开关（spec §四 增强）——
// 用户在输入框上方主动切换「修改」模式：
//   - 关闭（默认）：输入框内容作为普通分析提问，走正常对话流
//   - 开启：输入框内容作为「修改意见」，AI 回复完成后自动触发
//     onAcceptModificationOffer（原 follow-up 区的「帮你自动修改」流程），
//     不再依赖关键词检测或 follow-up offer_modification。
// 原修改链路（generate-rewrite → RewriteCompareModal → /edit）保持不变，
// 仅触发入口从被动检测改为主动模式切换。
const modifyMode = ref(false)
// 发送时若 modifyMode=true，置此标志；onDone 后据此自动调修改流程
const pendingAutoModify = ref(false)

function detectModificationIntent(text: string): boolean {
  const t = text.toLowerCase()
  return MODIFICATION_KEYWORDS.some((kw) => t.includes(kw))
}

// 原文 map：paragraph_index → 原文文本（从 currentDocument.paragraphs 取）
// 用于对比模态左栏展示。computed 确保 doc 刷新后自动更新。
const originalTextsByIndex = computed<Record<number, string>>(() => {
  const doc = regionChatStore.currentDocument
  if (!doc?.paragraphs) return {}
  const map: Record<number, string> = {}
  for (const p of doc.paragraphs) {
    map[p.index] = p.text
  }
  return map
})

/** 用户点击 follow-up 区的「帮你自动修改」按钮 → 调 generate-rewrite → 开模态 */
async function onAcceptModificationOffer() {
  if (!props.resumeId || !props.regionId || !props.chatId || generatingRewrite.value) return
  generatingRewrite.value = true
  compareError.value = ''
  try {
    const { data } = await axios.post<RewriteResponse>(
      `/api/v1/documents/${props.resumeId}/regions/${props.regionId}/generate-rewrite`,
      { chat_id: props.chatId },
    )
    compareSummary.value = data.summary
    // 多版本：优先用 variants；为空时回退到 rewrites（老格式单版本）
    if (data.variants && data.variants.length > 0) {
      compareVariants.value = data.variants
      compareRewrites.value = data.variants[0].rewrites  // 默认选中第一个
    } else {
      compareVariants.value = []
      compareRewrites.value = data.rewrites
    }
    if (compareRewrites.value.length === 0) {
      compareError.value = 'AI 未返回任何改写建议，请尝试换个问法'
    }
    compareOpen.value = true
    // 生成新版本后刷新头部历史缓存（本次并行生成的版本已存入历史）
    loadHeadHistory()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    compareError.value = err?.response?.data?.detail || err?.message || '生成改写建议失败，请重试'
  } finally {
    generatingRewrite.value = false
  }
}

/** 用户在对比模态点「换个版本」→ 调 generate-variant → 追加新 tab */
async function onRequestVariant(variantKey: string) {
  if (!props.resumeId || !props.regionId || !props.chatId || generatingVariant.value) return
  // 已存在该 key 的版本则不重复生成
  if (compareVariants.value.some((v) => v.key === variantKey)) return
  generatingVariant.value = true
  try {
    const { data } = await axios.post<RewriteVariant>(
      `/api/v1/documents/${props.resumeId}/regions/${props.regionId}/generate-variant`,
      { chat_id: props.chatId, variant_key: variantKey },
    )
    compareVariants.value = [...compareVariants.value, data]
    compareRewrites.value = data.rewrites  // 自动切到新生成的版本
    // 刷新头部历史缓存（新版本已存入历史）
    loadHeadHistory()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    compareError.value = err?.response?.data?.detail || err?.message || '生成该版本失败，请重试'
  } finally {
    generatingVariant.value = false
  }
}

/** 拉历史改写记录 —— 区域切换时缓存，生成新版本后刷新。
 *  供头部「历史版本」popover 展示。best-effort，失败不阻塞主流程。 */
async function loadHeadHistory() {
  if (!props.resumeId || !props.regionId) return
  headHistoryLoading.value = true
  try {
    const { data } = await axios.get<RewriteHistoryResponse>(
      `/api/v1/documents/${props.resumeId}/regions/${props.regionId}/rewrite-history`,
    )
    headHistory.value = data.items ?? []
  } catch {
    headHistory.value = []
  } finally {
    headHistoryLoading.value = false
  }
}

/** 点击头部「历史版本」按钮 → 切换 popover；首次打开且无缓存时拉取 */
function toggleHistoryPopover() {
  historyPopoverOpen.value = !historyPopoverOpen.value
  if (historyPopoverOpen.value && headHistory.value.length === 0 && !headHistoryLoading.value) {
    loadHeadHistory()
  }
}

/** 用户在头部 popover 选中一条历史 → 关闭 popover → 打开 modal 单版本展示。
 *  模态内仍可点「换个版本」基于此历史生成新策略版本。 */
function onSelectHistoryFromHead(item: RewriteHistoryItem) {
  historyPopoverOpen.value = false
  const variant: RewriteVariant = {
    key: `history_${item.id}`,
    label: item.variant_label || '历史版本',
    description: item.summary,
    rewrites: item.rewrites,
  }
  compareVariants.value = [variant]
  compareRewrites.value = item.rewrites
  compareSummary.value = item.summary
  compareError.value = ''
  compareOpen.value = true
}

/** 历史时间格式化（分钟/小时/天前）—— 头部 popover 展示用 */
function formatHistoryTime(iso: string): string {
  try {
    const d = new Date(iso)
    const now = new Date()
    const diffMs = now.getTime() - d.getTime()
    const diffMin = Math.floor(diffMs / 60000)
    if (diffMin < 1) return '刚刚'
    if (diffMin < 60) return `${diffMin} 分钟前`
    const diffHr = Math.floor(diffMin / 60)
    if (diffHr < 24) return `${diffHr} 小时前`
    return d.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })
  } catch {
    return ''
  }
}

/** 用户在对比模态切换版本 → 更新当前选中版本的 rewrites */
function onSelectVariant(variant: RewriteVariant) {
  compareRewrites.value = variant.rewrites
}

/** 用户在对比模态点击「采纳并应用」→ 调 /edit?format_mode=preserve → 刷新 */
async function onAdoptCompare() {
  if (!props.resumeId || !props.regionId || applyingCompare.value) return
  if (compareRewrites.value.length === 0) return
  applyingCompare.value = true
  compareError.value = ''
  try {
    await axios.post(
      `/api/v1/documents/${props.resumeId}/regions/${props.regionId}/edit`,
      {
        format_mode: 'preserve',
        rewrites: compareRewrites.value.map(({ paragraph_index, new_text, reason }) => ({
          paragraph_index,
          new_text,
          reason,
        })),
        source: 'ai',
      },
    )
    await reloadDocument(props.resumeId)
    closeCompareModal()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    compareError.value = err?.response?.data?.detail || err?.message || '应用改写失败，请重试'
  } finally {
    applyingCompare.value = false
  }
}

function closeCompareModal() {
  compareOpen.value = false
  compareSummary.value = ''
  compareVariants.value = []
  compareRewrites.value = []
  // 不清 headHistory —— 头部历史入口的生命周期独立于模态，
  // 关闭模态不该清空区域历史缓存
  compareError.value = ''
  applyingCompare.value = false
}

// —— 预设问题标签（spec §4.1）——
// 优先用后端基于历史生成的个性化预设问题（GET /preset-questions，
// 紧扣上一轮对话方向）；拉取失败或首次进入时回退到区域类型默认问题。
// 这保证预设问题不会每次都一样，而是随对话演进。
const PRESET_QUESTIONS_FALLBACK: Record<string, string[]> = {
  work: ['这段经历的亮点是什么？', '如何量化我的工作成果？', '面试官会怎么追问？'],
  project: ['项目难点是什么？', '我的角色如何突出？', '如何优化项目描述？'],
  skills: ['技能深度如何展示？', '如何与项目呼应？', '缺少哪些关键技能？'],
  education: ['如何突出学术成果？', '课程经历如何利用？'],
  summary: ['如何更突出亮点？', '是否太模板化？', '如何让人记住我？'],
  personal: ['这部分如何优化？', '有什么可以补充的？'],
  awards: ['如何突出荣誉含金量？', '排序如何优化？'],
  other: ['这部分如何优化？', '有什么可以补充的？'],
}

// 当前展示的预设问题 —— 异步从后端拉取，初值用区域类型 fallback
const presetQuestions = ref<string[]>([])

/** 从后端拉个性化预设问题（基于历史）。失败/空时回退到区域类型默认。 */
async function loadPresetQuestions(chatId: string) {
  try {
    const { data } = await axios.get<{ questions: string[] }>(
      `/api/v1/chats/${chatId}/preset-questions`,
    )
    const qs = data?.questions ?? []
    presetQuestions.value = qs.length > 0
      ? qs.slice(0, 4)
      : (PRESET_QUESTIONS_FALLBACK[props.regionType ?? 'other'] ?? PRESET_QUESTIONS_FALLBACK.other)
  } catch {
    presetQuestions.value =
      PRESET_QUESTIONS_FALLBACK[props.regionType ?? 'other'] ?? PRESET_QUESTIONS_FALLBACK.other
  }
}

const draftInputRef = useTemplateRef<HTMLTextAreaElement>('draftInputRef')

function fillPreset(q: string) {
  newMessage.value = q
  // 聚焦输入框让用户可以直接编辑或发送
  nextTick(() => {
    draftInputRef.value?.focus()
  })
}

// 头部颜色
const headerColor = computed(() => {
  if (!props.regionType) return '#6b7280'
  return REGION_TYPES.find((m) => m.type === props.regionType)?.color ?? '#6b7280'
})
const headerLabel = computed(() => props.regionTypeLabel ?? '区域对话')

// —— AbortController for in-flight send ——
let abortController: AbortController | null = null
let followUpsTimer: ReturnType<typeof setTimeout> | null = null
let thinkingTimer: ReturnType<typeof setInterval> | null = null

function cancelFollowUpsPoll() {
  if (followUpsTimer) {
    clearTimeout(followUpsTimer)
    followUpsTimer = null
  }
}

async function pollFollowUps(chatId: string, aiMessageId: string) {
  cancelFollowUpsPoll()
  const maxAttempts = 5
  const intervalMs = 1500
  let attempt = 0
  const poll = async () => {
    attempt++
    try {
      // 后端返回 {status, follow_ups, offer_modification, modification_summary}
      // parseFollowUpResponse 兼容旧格式（纯数组）和新格式（对象）
      const { data } = await axios.get(
        `/api/v1/chats/${chatId}/messages/${aiMessageId}/follow-ups`,
      )
      const parsed = parseFollowUpResponse(data)
      if (parsed.status === 'ready') {
        // ready 即存储（即使 follow_ups 为空也存——表示 follow-up 已生成完）
        // offer_modification 也在 parsed 里，模板据此决定是否显示提议按钮
        followUps.value = parsed
        return
      }
    } catch {
      // best-effort
    }
    if (attempt < maxAttempts) {
      followUpsTimer = setTimeout(poll, intervalMs)
    }
  }
  followUpsTimer = setTimeout(poll, intervalMs)
}

const messageListRef = useTemplateRef<HTMLDivElement>('messageListRef')

// —— 切换 chatId 时重新加载历史 ——
watch(
  () => props.chatId,
  async (id) => {
    messages.value = []
    followUps.value = null
    optimisticOffer.value = false
    error.value = ''
    editing.value = false
    editError.value = ''
    historyPopoverOpen.value = false  // 关闭头部历史 popover
    // 切换区域时清掉修改模式相关状态——避免上一个区域的待修改标志
    // 误带到新区域触发修改（不同区域 paragraph_index 不同会错位）
    modifyMode.value = false
    pendingAutoModify.value = false
    // 切换区域时关掉对比模态 —— rewrites 是按旧 region 的 paragraph_index
    // 绑定的，留着会跨区域错位
    closeCompareModal()
    cancelFollowUpsPoll()
    if (abortController) abortController.abort()
    if (!id) return
    await regionChatStore.loadHistory(id)
    messages.value = (regionChatStore.messagesForChat(id) as RegionLocalMessage[]) ?? []
    // 切换回来时拉最后一条 AI 消息的 follow-up，让用户立即看到"继续问"
    // 入口（spec §4.4：切换 region 回来也要保持可继续问的体验）。
    // follow-up 在 Redis 存 5 分钟，过期拉不到时前端 fallback 显示
    // 预设问题（模板里 v-else-if 分支），所以不会出现"无入口"的空白。
    const lastAi = [...messages.value].reverse().find((m) => m.role === 'assistant')
    if (lastAi?.id) {
      pollFollowUps(id, lastAi.id)
    }
    // 拉个性化预设问题（基于历史，紧扣上一轮对话方向）。
    // 历史为空时后端秒回区域默认；非空时基于最后一条 AI 回答生成。
    loadPresetQuestions(id)
    // 拉取该区域的历史改写记录缓存，供头部「历史版本」popover 展示
    loadHeadHistory()
  },
  { immediate: true },
)

watch(
  () => messages.value.length,
  async () => {
    await nextTick()
    if (messageListRef.value) {
      messageListRef.value.scrollTop = messageListRef.value.scrollHeight
    }
  },
)

// —— thinking 计时 ——
const nowTick = ref(Date.now())
watch(
  () => messages.value.some((m) => m.status === 'streaming'),
  (isStreaming) => {
    if (isStreaming && !thinkingTimer) {
      thinkingTimer = setInterval(() => {
        nowTick.value = Date.now()
      }, 1000)
    } else if (!isStreaming && thinkingTimer) {
      clearInterval(thinkingTimer)
      thinkingTimer = null
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  cancelFollowUpsPoll()
  if (abortController) abortController.abort()
  if (thinkingTimer) clearInterval(thinkingTimer)
  voice.cancel()
  voice.reset()
})

// P5: 长按录音 → 松手识别 → 文字回填 newMessage（不自动发送）。
// 仅在分析模式 ResumeCenterPanel 用；composeable 内部处理权限与错误。
const voice = useVoiceInput({
  onResult: (text) => {
    const cur = newMessage.value || ''
    const sep = cur && !cur.endsWith(' ') ? ' ' : ''
    newMessage.value = (cur + sep + text).trim()
  },
})

/** P5: 在 pointerdown 时调用 setPointerCapture，
 *  让 pointerup 即使在按钮外释放也能保证被按钮捕获到，
 *  避免「松开在按钮外 → stop 没被调用 → 一直显示录音中」的问题。 */
function onVoicePointerDown(e: PointerEvent) {
  if (voice.state.isRecording) return
  // 把指针捕获到按钮，后续 pointerup/pointermove/pointerleave 都先派发给按钮
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  void voice.start()
}

function thinkingElapsedSec(m: RegionLocalMessage): number {
  if (!m.streamStartedAt) return 0
  const end = m.status === 'streaming' ? nowTick.value : m.streamStartedAt + 1
  return Math.max(1, Math.round((end - m.streamStartedAt) / 1000))
}
function toggleThinking(m: RegionLocalMessage) {
  m.thinkingExpanded = !m.thinkingExpanded
}
function thinkingPreview(m: RegionLocalMessage): string {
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

// —— Send ——
async function send() {
  const text = newMessage.value.trim()
  if (!text || !props.chatId || sending.value || props.isReadOnly) return
  sending.value = true
  cancelFollowUpsPoll()
  if (abortController) abortController.abort()
  abortController = new AbortController()
  followUps.value = null
  // 乐观检测：用户消息含修改类关键词时，预设 offer 标志
  // onDone 后立即显示按钮，不等 follow-up 异步生成（省几秒延迟）
  // 修改模式：不再走乐观检测——onDone 后直接调 onAcceptModificationOffer
  optimisticOffer.value = modifyMode.value ? false : detectModificationIntent(text)
  // 修改模式：发送后置此标志，onDone 自动触发修改流程（替代原 follow-up 按钮点击）
  pendingAutoModify.value = modifyMode.value

  const tempId = `local-${Date.now()}`
  messages.value.push({
    id: tempId,
    chat_id: props.chatId,
    role: 'user',
    content: text,
    focused_point_id: null,
    created_at: new Date().toISOString(),
    status: 'sending',
  })
  newMessage.value = ''

  const aiTempId = `ai-stream-${Date.now()}`
  let metaReceived = false

  // 立即 push AI 占位消息（content='', status='streaming'），让用户发送后
  // 马上看到「思考中…」占位，而不是干等第一个 delta（spec §4.2 体验改进）。
  // 第一个 delta 来时只更新 content，不再 push。
  messages.value.push({
    id: aiTempId,
    chat_id: props.chatId!,
    role: 'assistant',
    content: '',
    focused_point_id: null,
    created_at: new Date().toISOString(),
    status: 'streaming',
    wasStreamed: true,
    streamStartedAt: Date.now(),
  })

  try {
    await streamSSE(
      `/api/v1/chats/${props.chatId}/messages/stream`,
      { content: text },
      abortController.signal,
      {
        onMeta: (data) => {
          metaReceived = true
          const idx = messages.value.findIndex((m) => m.id === tempId)
          if (idx >= 0) {
            messages.value.splice(idx, 1, {
              ...messages.value[idx],
              id: data.user_message_id!,
              status: undefined,
            })
          }
        },
        onDelta: (data) => {
          // 占位消息已 push，直接累加 content
          const aiIdx = messages.value.findIndex((m) => m.id === aiTempId)
          if (aiIdx >= 0) {
            messages.value[aiIdx] = {
              ...messages.value[aiIdx],
              content: messages.value[aiIdx].content + data.content,
            }
          }
        },
        onDone: (data) => {
          const aiIdx = messages.value.findIndex((m) => m.id === aiTempId)
          if (aiIdx >= 0) {
            messages.value.splice(aiIdx, 1, {
              ...messages.value[aiIdx],
              id: data.ai_message_id!,
              content: data.content ?? '',
              status: undefined,
              wasStreamed: true,
              streamStartedAt: messages.value[aiIdx].streamStartedAt,
            })
          }
          pollFollowUps(props.chatId!, data.ai_message_id!)
          // AI 回复完成后刷新预设问题——后端会基于这轮新对话重新生成
          // （后端在存 follow-up 时已删掉 presets 缓存，这里 GET 会重算）
          if (props.chatId) {
            loadPresetQuestions(props.chatId)
          }
          // 修改模式：AI 回复完成后自动触发原修改流程
          // （generate-rewrite → RewriteCompareModal → /edit）。
          // 用 nextTick 等待消息列表更新完成，避免与 followUps 写入竞争。
          if (pendingAutoModify.value) {
            pendingAutoModify.value = false
            nextTick(() => {
              onAcceptModificationOffer()
            })
          }
        },
        onError: (data) => {
          error.value = `AI 回复中断：${data.message}`
          // 用户消息未被后端持久化（meta 未到达，如体验额度超限/区域归档/并发限制）
          // 时移除本地临时气泡，避免残留「发送中/思考中」假气泡。
          if (!metaReceived) {
            messages.value = messages.value.filter(
              (m) => m.id !== tempId && m.id !== aiTempId,
            )
          }
        },
      },
    )
  } catch (e: unknown) {
    if (e instanceof DOMException && e.name === 'AbortError') {
      if (!metaReceived) {
        messages.value = messages.value.filter((m) => m.id !== tempId)
      }
      const aiIdx = messages.value.findIndex((m) => m.id === aiTempId)
      if (aiIdx >= 0) {
        // abort 时若占位消息 content 仍为空（没收到任何 delta），直接
        // 移除，避免留一个空「思考中…」气泡；已有内容则保留并停掉 streaming。
        if (messages.value[aiIdx].content) {
          messages.value[aiIdx] = { ...messages.value[aiIdx], status: undefined }
        } else {
          messages.value.splice(aiIdx, 1)
        }
      }
    } else {
      const idx = messages.value.findIndex((m) => m.id === tempId)
      if (idx >= 0) {
        messages.value.splice(idx, 1, { ...messages.value[idx], status: 'failed' })
      }
      if (e instanceof Error) {
        // streamSSE 抛出的 Error 已携带后端 message（如体验模式额度用尽）。
        error.value = e.message
      } else {
        error.value =
          e && typeof e === 'object' && 'response' in e
            ? ((e as { response?: { data?: { message?: string } } }).response?.data?.message ?? '发送失败')
            : '发送失败'
      }
    }
    // 发送失败/中止时清掉待自动修改标志，避免后续误触发
    pendingAutoModify.value = false
  } finally {
    sending.value = false
    abortController = null
  }
}

/** Pre-render assistant markdown → HTML.
 *  - 流式中（status==='streaming'）由模板直接文本插值，避免增量 markdown
 *    重渲染的卡顿与闪烁；流式结束后才走这里。
 *  - 思考过程展开态也是原文显示，不进 markdown（思考内容非最终答案）。 */
function assistantHtml(content: string): string {
  return renderMarkdown(content || '')
}

function pickSuggestion(text: string) {
  if (sending.value || props.isReadOnly) return
  newMessage.value = text
  send()
}

function retry(message: RegionLocalMessage) {
  if (message.role !== 'user') return
  newMessage.value = message.content
  messages.value = messages.value.filter((m) => m.id !== message.id)
  send()
}

function stopSend() {
  if (abortController) abortController.abort()
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}
</script>

<template>
  <div class="rcp">
    <!-- 头部 -->
    <header class="rcp-head" :style="{ borderLeft: `3px solid ${headerColor}` }">
      <div class="rcp-head-l">
        <span class="rcp-type-dot" :style="{ background: headerColor }"></span>
        <span class="rcp-type-label">{{ headerLabel }}</span>
        <span v-if="isReadOnly" class="rcp-readonly-tag">只读</span>
      </div>
      <div class="rcp-head-actions">
        <!-- 历史版本入口 —— 放在「手动调整」左侧，展示该区域历次改写记录。 -->
        <div v-if="chatId && !isReadOnly && regionId" class="rcp-history-wrap">
          <button
            type="button"
            class="rcp-edit-btn rcp-history-btn"
            :class="{ 'rcp-history-btn-active': historyPopoverOpen }"
            :disabled="headHistoryLoading"
            :title="headHistoryLoading ? '加载历史中…' : '查看该区域的历史改写版本'"
            @click="toggleHistoryPopover"
          >
            历史版本
            <span v-if="historyCount > 0" class="rcp-history-badge">{{ historyCount }}</span>
          </button>
          <!-- 透明遮罩：点击外部关闭 popover -->
          <div
            v-if="historyPopoverOpen"
            class="rcp-history-popover-mask"
            @click="historyPopoverOpen = false"
          ></div>
          <div v-if="historyPopoverOpen" class="rcp-history-popover">
            <div v-if="headHistoryLoading" class="rcp-history-popover-empty">加载中…</div>
            <div v-else-if="headHistory.length === 0" class="rcp-history-popover-empty">
              暂无历史改写版本
            </div>
            <div v-else class="rcp-history-popover-list">
              <button
                v-for="item in headHistory"
                :key="item.id"
                type="button"
                class="rcp-history-popover-item"
                @click="onSelectHistoryFromHead(item)"
              >
                <div class="rcp-history-popover-item-head">
                  <span class="rcp-history-popover-tag">{{ item.variant_label }}</span>
                  <span class="rcp-history-popover-time">{{ formatHistoryTime(item.created_at) }}</span>
                </div>
                <p class="rcp-history-popover-summary">{{ item.summary }}</p>
              </button>
            </div>
          </div>
        </div>
        <button
          v-if="chatId && !isReadOnly && regionId"
          type="button"
          class="rcp-edit-btn"
          @click="openEditorManual"
        >手动调整</button>
        <span v-if="panelTitle" class="rcp-panel-title">{{ panelTitle }}</span>
      </div>
    </header>

    <!-- 区域内容编辑器（手动 / AI 应用）-->
    <section v-if="editing" class="rcp-editor">
      <div class="rcp-editor-head">
        <span class="rcp-editor-title">
          {{ editSource === 'ai' ? '应用 AI 改写到简历' : '编辑区域内容' }}
        </span>
        <span class="rcp-editor-sub">你可以对该部分进行手动调整，保存后将回填到简历预览</span>
      </div>
      <textarea
        v-model="editText"
        class="rcp-editor-input"
        rows="10"
        :disabled="applying"
        placeholder="输入该区域的新内容…"
      ></textarea>
      <div v-if="editError" class="rcp-editor-error">{{ editError }}</div>
      <div class="rcp-editor-actions">
        <button type="button" class="rcp-editor-cancel" :disabled="applying" @click="cancelEdit">取消</button>
        <button
          type="button"
          class="rcp-editor-save"
          :disabled="applying || !editText.trim()"
          @click="applyEdit"
        >{{ applying ? '应用中…（重渲染约 3-5 秒）' : '保存并应用' }}</button>
      </div>
    </section>

    <template v-else>
    <!-- 消息流 -->
    <div ref="messageListRef" class="rcp-messages">
      <div v-if="creatingChat" class="rcp-loading">正在创建对话…</div>
      <div v-else-if="!chatId" class="rcp-empty-pick">
        <div class="rcp-empty-mark">区</div>
        <p class="rcp-empty-title">从左侧选一个区域开始对话</p>
        <p class="rcp-empty-sub">每个区域独立对话，对话历史可随时回看。</p>
      </div>
      <template v-else-if="loadingHistory && messages.length === 0">
        <div class="rcp-loading">加载历史…</div>
      </template>
      <template v-else-if="messages.length === 0">
        <div class="rcp-empty-pick">
          <div class="rcp-empty-mark">问</div>
          <p class="rcp-empty-title">开始这段区域对话</p>
          <p class="rcp-empty-sub">AI 已读取整份简历作为背景，针对该区域可深度提问或要求润色。</p>
        </div>
        <!-- 预设问题标签（spec §4.1）—— 首次进入时按区域类型显示常见问题，
             点击 → 填入输入框（不自动发送），让用户可编辑后再发 -->
        <div v-if="!isReadOnly" class="rcp-preset-tags">
          <span class="rcp-preset-label">你可以这样问：</span>
          <div class="rcp-preset-chips">
            <button
              v-for="q in presetQuestions"
              :key="q"
              type="button"
              class="rcp-preset-tag"
              :disabled="sending"
              @click="fillPreset(q)"
            >{{ q }}</button>
          </div>
        </div>
      </template>
      <template v-else>
        <div
          v-for="m in messages"
          :key="m.id"
          class="rcp-msg"
          :class="[m.role, { failed: m.status === 'failed' }]"
        >
          <div class="rcp-msg-avatar">{{ m.role === 'user' ? 'U' : 'A' }}</div>
          <div class="rcp-msg-bubble">
            <!-- 用户消息：纯文本插值（不走 markdown，避免 .rcp-md-body
                 的深色 color 覆盖 user bubble 的浅色字，造成黑底黑字看不见） -->
            <template v-if="m.role === 'user'">
              <div class="rcp-content">{{ m.content }}</div>
            </template>
            <!-- AI 流式中 -->
            <template v-else-if="m.role === 'assistant' && m.status === 'streaming'">
              <div class="rcp-thinking-head">
                <span class="rcp-thinking-dot" />
                <span>思考中…</span>
                <span class="rcp-thinking-elapsed">{{ thinkingElapsedSec(m) }}s</span>
              </div>
              <div class="rcp-content">{{ m.content }}<span class="rcp-cursor">▋</span></div>
            </template>
            <!-- AI 已完成流式（可折叠） -->
            <template v-else-if="m.role === 'assistant' && m.wasStreamed">
              <button type="button" class="rcp-thinking-toggle" @click="toggleThinking(m)">
                <span class="rcp-thinking-arrow" :class="{ expanded: m.thinkingExpanded }">▶</span>
                <span>已思考 {{ thinkingElapsedSec(m) }}s</span>
                <span class="rcp-thinking-prev">{{ thinkingPreview(m) }}</span>
              </button>
              <div v-if="m.thinkingExpanded" class="rcp-thinking-expanded">{{ m.content }}</div>
              <div class="rcp-md rcp-content"><div class="rcp-md-body" v-html="assistantHtml(m.content)"></div></div>
            </template>
            <template v-else>
              <div class="rcp-md rcp-content"><div class="rcp-md-body" v-html="assistantHtml(m.content)"></div></div>
            </template>
            <div class="rcp-meta">
              <span>{{ formatTime(m.created_at) }}</span>
              <span v-if="m.status === 'sending'" class="rcp-meta-state">发送中…</span>
              <button
                v-else-if="m.status === 'failed'"
                class="rcp-retry"
                @click="retry(m)"
              >重试</button>
            </div>
          </div>
        </div>
        <!-- 修改方案生成中提示 —— 修改模式发送后或点击「帮你自动修改」后，
             generate-rewrite 调用期间（约 5-15s）显示进度反馈，避免用户干等。
             修改模式下没有按钮入口，此提示是唯一的进度反馈，让用户知道
             AI 已在准备改写对比方案、弹窗即将弹出。 -->
        <div v-if="generatingRewrite" class="rcp-gen-rewrite-banner">
          <span class="rcp-gen-spinner"></span>
          <span class="rcp-gen-text">正在生成 AI 改写对比方案，稍后弹出对比弹窗…</span>
        </div>
        <!-- follow-ups + 乐观「帮你自动修改」按钮 —— 3 种状态：
             A. followUps ready 且有内容 → 显示 chips + 按钮（如 offer=true）
             B. followUps 未 ready 但 optimisticOffer=true → 立即显示按钮（不等 LLM）
             C. 都没有 → 显示预设问题作为「继续提问」入口
             C. 都没有 → 显示预设问题作为「继续提问」入口。 -->
        <div
          v-if="!isReadOnly && !sending && (followUps?.status === 'ready'
            ? (followUps.follow_ups.length || followUps.offer_modification)
            : optimisticOffer)"
          class="rcp-followups"
        >
          <p v-if="followUps?.status === 'ready' && followUps.follow_ups.length" class="rcp-followups-title">建议继续提问</p>
          <div class="rcp-followups-chips">
            <template v-if="followUps?.status === 'ready'">
              <button
                v-for="(q, i) in followUps.follow_ups"
                :key="'fu-' + i"
                class="rcp-followup-chip"
                :disabled="isReadOnly || sending"
                @click="pickSuggestion(q)"
              >{{ q }}</button>
            </template>
            <!-- 「帮你自动修改」按钮：
                 follow-up offer=true 时显示，或 optimisticOffer=true 时立即显示
                 （不等 follow-up 异步生成，省几秒延迟）。
                 修改模式开启时隐藏——该模式下发送即自动触发修改，不再需要按钮入口。 -->
            <button
              v-if="!modifyMode && (followUps?.offer_modification || (optimisticOffer && followUps?.status !== 'ready'))"
              type="button"
              class="rcp-followup-offer"
              :disabled="generatingRewrite || isReadOnly"
              :title="followUps?.modification_summary || '让 AI 基于当前对话直接改写这段区域'"
              @click="onAcceptModificationOffer"
            >{{ generatingRewrite ? '正在生成修改方案…' : '帮你自动修改' }}</button>
          </div>
        </div>
        <!-- 无有效 follow-up 且无乐观 offer 时显示快捷问题作为"继续问"入口
             （spec §4.4：切换 region 回来也要保持可继续问的体验）。 -->
        <div
          v-else-if="!isReadOnly && !sending"
          class="rcp-preset-tags"
        >
          <span class="rcp-preset-label">继续提问：</span>
          <div class="rcp-preset-chips">
            <button
              v-for="q in presetQuestions"
              :key="q"
              type="button"
              class="rcp-preset-tag"
              :disabled="sending"
              @click="fillPreset(q)"
            >{{ q }}</button>
          </div>
        </div>
      </template>
    </div>

    <!-- 错误提示 -->
    <div v-if="error" class="rcp-error">{{ error }}<button @click="error = ''">×</button></div>

    <!-- 修改模式切换栏 —— 输入框上方。默认关闭（分析聊天）；
         开启后用户发送的内容即作为「修改意见」，AI 回复完成后自动
         触发原修改流程（generate-rewrite → 对比模态 → /edit）。
         只读区域隐藏。 -->
    <div
      v-if="chatId && !isReadOnly && regionId && !editing"
      class="rcp-mode-bar"
    >
      <button
        type="button"
        class="rcp-mode-toggle"
        :class="{ 'rcp-mode-toggle-on': modifyMode }"
        :disabled="sending || generatingRewrite"
        :title="modifyMode
          ? '已开启修改模式：发送内容将作为修改意见，AI 自动生成修改方案'
          : '点击开启修改模式：发送的内容将作为修改意见，由 AI 自动改写当前区域'"
        @click="modifyMode = !modifyMode"
      >
        <span class="rcp-mode-toggle-knob"></span>
        <span class="rcp-mode-toggle-label">修改</span>
      </button>
      <span v-if="modifyMode" class="rcp-mode-hint">
        修改模式已开启 — 输入的内容将作为修改意见，AI 会自动生成修改方案
      </span>
      <span v-else class="rcp-mode-hint rcp-mode-hint-muted">
        默认分析聊天 — 开启后输入内容即作为修改意见
      </span>
    </div>

    <!-- 输入栏 -->
    <footer class="rcp-input-bar">
      <textarea
        v-model="newMessage"
        ref="draftInputRef"
        class="rcp-input"
        rows="2"
        :disabled="creatingChat || isReadOnly || sending || !chatId || voice.state.isRecording || voice.state.isRecognizing"
        :placeholder="
          creatingChat
            ? '正在创建对话…'
            : !chatId
              ? '先从左侧选一个区域'
              : isReadOnly
                ? '该区域已归档，不能继续对话，对话历史请向上滚动查看'
                : sending
                  ? 'AI 正在回复…'
                  : modifyMode
                    ? `输入您对「${headerLabel}」的修改意见，AI 会自动生成修改方案（Enter 发送，Shift+Enter 换行）`
                    : `与 ${headerLabel} 对话…（Enter 发送，Shift+Enter 换行）`
        "
        @keydown="onKeydown"
      ></textarea>
      <!-- P5: 长按说话按钮 —— 使用 pointerdown 启动 + setPointerCapture 保证 pointerup 一定能触发 stop
           （无论鼠标是否在按钮内松手）。cancel 只在 pointerleave/pointercancel 时触发。 -->
      <button
        v-if="!sending && !isReadOnly && chatId"
        type="button"
        class="rcp-btn-voice"
        :class="{
          'rcp-btn-voice--recording': voice.state.isRecording,
          'rcp-btn-voice--recognizing': voice.state.isRecognizing,
        }"
        :disabled="voice.state.isRecognizing"
        :aria-label="voice.state.isRecording ? '正在录音，松开结束' : '按住说话'"
        :title="voice.state.isRecording ? '正在录音…松开结束' : '按住说话'"
        @pointerdown.prevent="onVoicePointerDown($event)"
        @pointerup.prevent="voice.stop()"
        @contextmenu.prevent
      >
        <span v-if="voice.state.isRecognizing" class="rcp-voice-spinner" />
        <span v-else class="rcp-voice-emoji">🎙</span>
        <span v-if="voice.state.isRecording" class="rcp-voice-pulse" />
      </button>
      <button
        v-if="sending"
        class="rcp-btn-stop"
        @click="stopSend"
      >停止生成</button>
      <button
        v-else
        class="rcp-btn-send"
        :disabled="!newMessage.trim() || !chatId || isReadOnly"
        @click="send"
      >发送</button>
    </footer>
    </template>

    <!-- 对话式自动修改：对比模态（spec §4.3）—— Teleport 到 body，
         在 follow-up 返回 offer_modification=true 且用户点击「帮你自动修改」后打开。
         用户在模态中点击「采纳并应用」→ onAdoptCompare → /edit?format_mode=preserve → reloadDocument -->
    <RewriteCompareModal
      :open="compareOpen"
      :summary="compareSummary"
      :rewrites="compareRewrites"
      :variants="compareVariants"
      :generating-variant="generatingVariant"
      :original-texts-by-index="originalTextsByIndex"
      :applying="applyingCompare"
      :error="compareError"
      @adopt="onAdoptCompare"
      @select-variant="onSelectVariant"
      @request-variant="onRequestVariant"
      @close="closeCompareModal"
    />
  </div>
</template>

<style scoped>
.rcp {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bg);
}

.rcp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  background: var(--paper);
  border-bottom: 1px solid var(--gray-faint);
}
.rcp-head-l {
  display: flex;
  align-items: center;
  gap: 10px;
}
.rcp-type-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
}
.rcp-type-label {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.05em;
}
.rcp-readonly-tag {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--accent);
  background: var(--accent-soft);
  padding: 1px 6px;
  border-radius: 3px;
}
.rcp-panel-title {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
}
.rcp-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.rcp-edit-btn {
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
.rcp-edit-btn:hover {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
}

/* —— 历史版本入口（头部「手动调整」左侧）—— */
.rcp-history-wrap {
  position: relative;
  display: inline-flex;
}
.rcp-history-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.rcp-history-btn-active {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
}
.rcp-history-badge {
  display: inline-block;
  min-width: 15px;
  height: 15px;
  line-height: 15px;
  text-align: center;
  background: var(--accent);
  color: #fff;
  border-radius: 8px;
  font-size: 9px;
  font-weight: 700;
  padding: 0 4px;
}
/* 透明遮罩 —— 点击外部关闭 popover，覆盖全屏但不可见 */
.rcp-history-popover-mask {
  position: fixed;
  inset: 0;
  z-index: 998;
}
.rcp-history-popover {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  width: 280px;
  max-height: 360px;
  display: flex;
  flex-direction: column;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.14);
  z-index: 999;
  overflow: hidden;
}
.rcp-history-popover-empty {
  text-align: center;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  padding: 24px 12px;
}
.rcp-history-popover-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px;
  overflow-y: auto;
}
.rcp-history-popover-item {
  display: block;
  width: 100%;
  padding: 8px 10px;
  border: none;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  text-align: left;
  transition: background 0.15s;
}
.rcp-history-popover-item:hover {
  background: var(--accent-soft);
}
.rcp-history-popover-item-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 3px;
}
.rcp-history-popover-tag {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 3px;
  background: var(--accent-soft);
  color: var(--accent);
  font-family: var(--font-mono);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.rcp-history-popover-time {
  font-family: var(--font-mono);
  font-size: 9px;
  color: var(--muted);
  flex-shrink: 0;
}
.rcp-history-popover-summary {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--ink-soft);
  margin: 0;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* —— 区域内容编辑器 —— */
.rcp-editor {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 16px 20px;
  gap: 10px;
  min-height: 0;
}
.rcp-editor-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.rcp-editor-title {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}
.rcp-editor-sub {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--muted);
}
.rcp-editor-input {
  flex: 1;
  font-family: var(--font-body);
  font-size: 13px;
  padding: 10px 12px;
  background: var(--bg);
  border: 1px solid var(--gray-faint);
  border-radius: 8px;
  resize: none;
  outline: none;
  color: var(--ink);
  line-height: 1.7;
  min-height: 160px;
  transition: border-color 0.18s;
}
.rcp-editor-input:focus {
  border-color: var(--accent);
}
.rcp-editor-input:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.rcp-editor-error {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
}
.rcp-editor-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  flex-shrink: 0;
}
.rcp-editor-cancel {
  padding: 8px 16px;
  background: transparent;
  color: var(--muted);
  border: 1px solid var(--gray-faint);
  border-radius: 8px;
  font-family: var(--font-body);
  font-size: 12px;
  cursor: pointer;
}
.rcp-editor-cancel:hover:not(:disabled) {
  background: var(--bg);
  color: var(--ink);
}
.rcp-editor-save {
  padding: 8px 16px;
  background: var(--accent);
  color: #fff;
  border: 1px solid var(--accent);
  border-radius: 8px;
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.rcp-editor-save:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
}
.rcp-editor-save:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* —— 预设问题标签（spec §4.1）—— 首次进入区域对话时显示，
     按区域类型给出常见问题，点击填入输入框（不自动发送） */
.rcp-preset-tags {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 16px;
  margin-top: 12px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  align-self: stretch;
}
.rcp-preset-label {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--muted);
}
.rcp-preset-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.rcp-preset-tag {
  font-family: var(--font-body);
  font-size: 12px;
  padding: 6px 12px;
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s;
  white-space: nowrap;
}
.rcp-preset-tag:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
.rcp-preset-tag:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* —— AI 消息「应用到简历」按钮已移除（对话式修改流程改由 follow-up 区的
   「帮你自动修改」按钮触发，不再在每条 AI 消息上挂 apply 入口）—— */

.rcp-messages {
  flex: 1;
  overflow-y: auto;
  padding: 20px 28px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}
.rcp-empty-pick,
.rcp-loading {
  margin: auto;
  text-align: center;
  color: var(--muted);
}
.rcp-empty-mark {
  width: 48px;
  height: 48px;
  margin: 0 auto 12px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 700;
  transform: rotate(-3deg);
}
.rcp-empty-title {
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
  color: var(--ink);
  margin: 0 0 6px;
}
.rcp-empty-sub {
  font-size: 12px;
  margin: 0;
}

.rcp-msg {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}
.rcp-msg.user {
  flex-direction: row-reverse;
}
.rcp-msg-avatar {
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
.rcp-msg.user .rcp-msg-avatar {
  background: var(--accent);
}
.rcp-msg-bubble {
  max-width: 80%;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
}
.rcp-msg.user .rcp-msg-bubble {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
}
/* 用户消息纯文本插值走 .rcp-content（不走 markdown），显式设 color
   确保在深色 bubble 上是浅色字（避免被 .rcp-md-body 的 var(--ink) 覆盖） */
.rcp-msg.user .rcp-content {
  color: var(--paper);
}
.rcp-content {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-body);
  font-size: 14px;
  line-height: 1.7;
}
/* AI markdown 容器：取消 pre-wrap（markdown 已用 <p> 分段，再 pre-wrap
   会把 HTML 里的换行符也按真实换行渲染，造成段落间距翻倍） */
.rcp-md.rcp-content {
  white-space: normal;
}
.rcp-meta {
  margin-top: 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: 0.05em;
  display: flex;
  gap: 8px;
  align-items: center;
}
.rcp-msg.user .rcp-meta {
  color: rgba(245, 240, 232, 0.5);
}
.rcp-meta-state {
  color: var(--muted);
}
.rcp-retry {
  background: transparent;
  border: none;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--accent);
  cursor: pointer;
}

/* —— 流式 / 思考过程 —— */
.rcp-thinking-head {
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
.rcp-thinking-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: rcp-bounce 1.2s infinite ease-in-out;
}
.rcp-thinking-elapsed {
  margin-left: auto;
  color: var(--muted);
}
@keyframes rcp-bounce {
  0%, 80%, 100% { opacity: 0.3; transform: scale(0.8); }
  40% { opacity: 1; transform: scale(1.1); }
}
.rcp-cursor {
  display: inline-block;
  color: var(--accent);
  animation: rcp-blink 1s steps(2) infinite;
}
@keyframes rcp-blink {
  0%, 50% { opacity: 1; }
  51%, 100% { opacity: 0; }
}

.rcp-thinking-toggle {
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
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  text-align: left;
  transition: all 0.15s;
}
.rcp-thinking-toggle:hover {
  border-color: var(--accent);
}
.rcp-thinking-arrow {
  display: inline-block;
  font-size: 9px;
  transition: transform 0.2s;
}
.rcp-thinking-arrow.expanded {
  transform: rotate(90deg);
}
.rcp-thinking-prev {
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
.rcp-thinking-expanded {
  border-left: 2px solid var(--gray-faint);
  padding: 6px 10px;
  margin-bottom: 8px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  white-space: pre-wrap;
}

/* —— 修改方案生成中横幅 —— generate-rewrite 调用期间显示进度反馈 */
.rcp-gen-rewrite-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  align-self: flex-start;
  max-width: 80%;
  padding: 9px 14px;
  margin: 6px 0;
  background: var(--accent-soft);
  border: 1px solid var(--accent);
  border-radius: 10px;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--accent);
  font-weight: 500;
  box-shadow: 0 2px 8px rgba(217, 70, 31, 0.12);
}
.rcp-gen-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--accent);
  border-top-color: transparent;
  border-radius: 50%;
  animation: rcp-gen-spin 0.8s linear infinite;
  flex-shrink: 0;
}
.rcp-gen-text {
  letter-spacing: 0.02em;
}
@keyframes rcp-gen-spin {
  to { transform: rotate(360deg); }
}

/* —— follow-ups —— */
.rcp-followups {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-width: 80%;
  align-self: flex-start;
}
.rcp-followups-title {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--muted);
  margin: 0 0 2px 4px;
  text-transform: uppercase;
}
.rcp-followup-chip {
  text-align: left;
  font-family: var(--font-body);
  font-size: 12px;
  padding: 7px 12px;
  border: 1px solid var(--gray-faint);
  border-radius: 8px;
  background: var(--paper);
  color: var(--ink);
  cursor: pointer;
  transition: all 0.15s;
}
.rcp-followup-chip:hover:not(:disabled) {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.rcp-followup-chip:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
/* follow-ups 容器内 chips + 提议按钮的横向包装（spec §4.3） */
.rcp-followups-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
/* 「帮你自动修改」按钮 —— 用 accent 实色突出，与普通 follow-up chip 区分。
   点击后 generatingRewrite=true，按钮文案切到「正在生成修改方案…」并禁用。 */
.rcp-followup-offer {
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  padding: 7px 14px;
  background: var(--accent);
  color: #fff;
  border: 1px solid var(--accent);
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s;
  white-space: nowrap;
}
.rcp-followup-offer:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
}
.rcp-followup-offer:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

/* —— 错误 —— */
.rcp-error {
  padding: 6px 20px;
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
  background: var(--accent-soft);
  border-top: 1px solid var(--accent);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.rcp-error button {
  background: transparent;
  border: none;
  font-size: 14px;
  color: var(--accent);
  cursor: pointer;
}

/* —— 修改模式切换栏（输入框上方）—— */
.rcp-mode-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 20px;
  background: var(--paper);
  border-top: 1px solid var(--gray-faint);
  flex-shrink: 0;
}
/* 切换按钮：左圆角胶囊式开关 + 文案。关闭态用淡色背景，
   开启态用 accent 实色突出，让用户一眼分辨当前模式。 */
.rcp-mode-toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px 4px 6px;
  background: var(--bg);
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  cursor: pointer;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  transition: all 0.18s;
  flex-shrink: 0;
}
.rcp-mode-toggle:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.rcp-mode-toggle:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.rcp-mode-toggle-on {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
.rcp-mode-toggle-on:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
  color: #fff;
}
/* 开关圆点 —— 关闭态灰底灰圆点；开启态白底白圆点（在 accent 背景上） */
.rcp-mode-toggle-knob {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--muted);
  transition: background 0.18s;
  flex-shrink: 0;
}
.rcp-mode-toggle-on .rcp-mode-toggle-knob {
  background: #fff;
}
.rcp-mode-toggle-label {
  font-weight: 600;
  letter-spacing: 0.04em;
}
.rcp-mode-hint {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
  letter-spacing: 0.02em;
  line-height: 1.4;
}
.rcp-mode-hint-muted {
  color: var(--muted);
}

/* —— 输入栏 —— */
.rcp-input-bar {
  display: flex;
  gap: 10px;
  padding: 12px 20px;
  border-top: 1px solid var(--gray-faint);
  background: var(--paper);
  align-items: flex-end;
  flex-shrink: 0;
}
.rcp-input {
  flex: 1;
  font-family: var(--font-body);
  font-size: 13px;
  padding: 8px 12px;
  background: var(--bg);
  border: 1px solid var(--gray-faint);
  border-radius: 8px;
  resize: none;
  outline: none;
  color: var(--ink);
  line-height: 1.6;
  max-height: 140px;
  transition: border-color 0.18s;
}
.rcp-input:focus {
  border-color: var(--accent);
}
.rcp-input:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.rcp-btn-send {
  padding: 8px 16px;
  background: var(--ink);
  color: var(--paper);
  border: 1px solid var(--ink);
  border-radius: 8px;
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.rcp-btn-send:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
}
.rcp-btn-send:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.rcp-btn-stop {
  padding: 8px 16px;
  background: transparent;
  color: var(--accent);
  border: 1px solid var(--accent);
  border-radius: 8px;
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.rcp-btn-stop:hover {
  background: var(--accent-soft);
}

/* P5: 长按说话按钮 —— 浅色主题 + 录音中红色脉冲 + 识别中旋转 spinner */
.rcp-btn-voice {
  position: relative;
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  border: 1px solid var(--gray-faint);
  background: var(--bg);
  border-radius: 8px;
  font-size: 16px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  user-select: none;
  transition: border-color 0.2s ease, background 0.2s ease, color 0.2s ease;
}
.rcp-btn-voice:hover:not(:disabled):not(.rcp-btn-voice--recording) {
  border-color: var(--accent);
}
.rcp-btn-voice:disabled {
  cursor: wait;
}
.rcp-btn-voice--recording {
  border-color: #ff4d4f;
  background: rgba(255, 77, 79, 0.08);
  color: #ff4d4f;
}
.rcp-btn-voice--recognizing {
  opacity: 0.6;
}
.rcp-voice-spinner,
.rcp-voice-pulse {
  pointer-events: none;
}
.rcp-voice-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid rgba(0, 0, 0, 0.15);
  border-top-color: var(--ink);
  border-radius: 50%;
  animation: rcp-voice-spin 0.8s linear infinite;
}
@keyframes rcp-voice-spin {
  to { transform: rotate(360deg); }
}
.rcp-voice-pulse {
  position: absolute;
  inset: 0;
  border-radius: 8px;
  box-shadow: 0 0 0 0 rgba(255, 77, 79, 0.5);
  animation: rcp-voice-pulse 1.2s infinite;
}
@keyframes rcp-voice-pulse {
  0% { box-shadow: 0 0 0 0 rgba(255, 77, 79, 0.5); }
  70% { box-shadow: 0 0 0 8px rgba(255, 77, 79, 0); }
  100% { box-shadow: 0 0 0 0 rgba(255, 77, 79, 0); }
}

/* ============================================================
   AI 消息 markdown 渲染（墨印书香浅色主题）
   —— utils/markdown.ts 输出的 HTML 自带 Tailwind 暗色 class
   （text-zinc-300 / text-white / bg-white/10 等），在浅色主题下
   会变成"白字白底"看不见。这里用 :deep() 强制覆盖，让 AI 回复
   的标题/列表/加粗/代码/引用在纸色背景上正常排版。
   ============================================================ */
.rcp-md-body :deep(h1),
.rcp-md-body :deep(h2),
.rcp-md-body :deep(h3),
.rcp-md-body :deep(h4),
.rcp-md-body :deep(h5),
.rcp-md-body :deep(h6) {
  color: var(--ink);
  font-family: var(--font-serif-cn);
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.4;
}
.rcp-md-body :deep(h1) {
  font-size: 15px;
  margin: 10px 0 4px;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--gray-faint);
}
.rcp-md-body :deep(h2) {
  font-size: 14px;
  margin: 8px 0 4px;
  padding-bottom: 3px;
  border-bottom: 1px solid var(--gray-faint);
}
.rcp-md-body :deep(h3) {
  font-size: 13px;
  color: var(--accent);
  margin: 6px 0 3px;
}
.rcp-md-body :deep(h4) {
  font-size: 13px;
  color: var(--ink);
  margin: 6px 0 3px;
  font-weight: 600;
}
.rcp-md-body :deep(h5) {
  font-size: 12px;
  color: var(--ink);
  margin: 4px 0 2px;
  font-weight: 600;
}
.rcp-md-body :deep(h6) {
  font-size: 12px;
  color: var(--muted);
  margin: 4px 0 2px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.rcp-md-body :deep(h1:first-child),
.rcp-md-body :deep(h2:first-child),
.rcp-md-body :deep(h3:first-child),
.rcp-md-body :deep(h4:first-child),
.rcp-md-body :deep(h5:first-child),
.rcp-md-body :deep(h6:first-child) {
  margin-top: 0;
}
.rcp-md-body :deep(p) {
  margin: 4px 0;
  line-height: 1.7;
}
.rcp-md-body :deep(p):first-child {
  margin-top: 0;
}
.rcp-md-body :deep(p):last-child {
  margin-bottom: 0;
}
.rcp-md-body :deep(p) + :deep(p) {
  margin-top: 6px;
}
.rcp-md-body :deep(strong) {
  color: var(--ink);
  font-weight: 600;
}
.rcp-md-body :deep(em) {
  color: var(--ink);
  font-style: italic;
}
.rcp-md-body :deep(code) {
  /* 覆盖 markdown.ts 输出的 bg-white/10（暗主题色） */
  background: var(--bg-deep) !important;
  color: var(--accent) !important;
  padding: 1px 6px !important;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.88em;
  border: 1px solid var(--gray-faint);
}
.rcp-md-body :deep(ul),
.rcp-md-body :deep(ol) {
  /* 覆盖 markdown.ts 输出的暗色 text-zinc-300 */
  color: var(--ink) !important;
  margin: 4px 0;
  padding-left: 1.4rem;
}
.rcp-md-body :deep(ul) {
  list-style-type: disc;
}
.rcp-md-body :deep(ol) {
  list-style-type: decimal;
}
.rcp-md-body :deep(li) {
  margin: 2px 0;
  line-height: 1.65;
  color: var(--ink);
}
.rcp-md-body :deep(li::marker) {
  color: var(--accent);
}
.rcp-md-body :deep(blockquote) {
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
.rcp-md-body :deep(a) {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 2px;
}
.rcp-md-body :deep(a:hover) {
  opacity: 0.75;
}
/* 顶层容器没有额外间距 —— 让 .rcp-content 的 padding 接管 */
.rcp-md-body {
  font-size: 14px;
  line-height: 1.7;
  color: var(--ink);
}
</style>
