<script setup lang="ts">
/**
 * PanelBody — shared inner markup for SectionChatPanel's drawer &
 * inline modes. Pure presentation; no network or state — parent passes
 * everything in via props + emits the `update:newMessage` event for
 * the textarea binding (kept local because the send-on-Enter handler
 * lives here too).
 *
 * 2026-07-12: added guided-question UX + markdown rendering +
 * per-message copy + chat export to .docx.
 */
import { computed, onBeforeUnmount, ref, watch, type PropType } from 'vue'
import { renderMarkdown } from '@/utils/markdown'
import { downloadChatDocx } from '@/utils/exportChat'
import { useVoiceInput } from '@/composables/useVoiceInput'

interface FocusPoint {
  id: string
  point_text: string
  point_type: string
  source_quote: string | null
  order: number
}

interface Suggestion {
  id: string
  text: string
}

interface ChatMessage {
  id: string
  chat_id: string
  role: 'user' | 'assistant'
  content: string
  focused_point_id: string | null
  created_at: string
  status?: 'sending' | 'failed' | 'streaming'
  /** P4-3: marks messages whose content was streamed live — those
   * get a collapsible "思考过程" header above the final answer. */
  wasStreamed?: boolean
  /** P4-3: per-message UI state — which streamed messages have their
   * "思考过程" block expanded. Kept here (not in parent) because
   * PanelBody owns the message rendering. */
  thinkingExpanded?: boolean
  /** P4-3: timestamp when streaming started, used to show "已思考 Ns". */
  streamStartedAt?: number
}

const props = defineProps({
  chatTitle: { type: String, required: true },
  sectionId: { type: String, required: true },
  sectionLabel: { type: String, default: '' }, // human-readable, e.g. "项目经历"
  messages: { type: Array as PropType<ChatMessage[]>, required: true },
  error: { type: String, required: true },
  loadingChat: { type: Boolean, required: true },
  loadingHistory: { type: Boolean, required: true },
  sending: { type: Boolean, required: true },
  newMessage: { type: String, required: true },
  /** Section context for building starter suggestions (optional). */
  sectionType: { type: String, default: '' },
  focusPoints: { type: Array as PropType<FocusPoint[]>, default: () => [] },
  /** Follow-up suggestions returned by the backend after a reply. */
  followUps: { type: Array as PropType<string[]>, default: () => [] },
  /** P5: 是否在输入条显示"按住说话"按钮。仅 SectionChatPanel 启用。 */
  showVoiceInput: { type: Boolean, default: false },
})

const emit = defineEmits<{
  (e: 'update:newMessage', value: string): void
  (e: 'close'): void
  (e: 'send'): void
  (e: 'stop'): void
  (e: 'retry', message: any): void
  (e: 'clear-error'): void
  (e: 'retry-init'): void
  (e: 'pick-suggestion', text: string): void
}>()

function formatTime(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
}

// ---------- Suggestion engine ----------

const UNIVERSAL_STARTERS: Suggestion[] = [
  { id: 'sum-up', text: '请用三句话总结这一段的关键价值。' },
  { id: 'highlight', text: '这部分最值得在面试中展开讲的亮点是什么？' },
  { id: 'risk', text: '面试官可能会针对这部分提哪些刁钻问题？' },
  { id: 'improve', text: '如何把这段写得更有竞争力？' },
]

function sectionSpecificStarters(sectionType: string): Suggestion[] {
  switch (sectionType) {
    case 'PROJECT':
    case 'INTERNSHIP':
      return [
        { id: 'star', text: '用 STAR 法则帮我重写这段经历的描述。' },
        { id: 'metric', text: '这段经历里哪些地方可以补上可量化的数据？' },
        { id: 'tech-detail', text: '请挑一个最核心的技术点深入讲一下。' },
      ]
    case 'TECH_STACK':
    case 'SKILL':
      return [
        { id: 'level', text: '我目前的技能组合在市场上属于什么水平？' },
        { id: 'gap', text: '如果要投递目标岗位，我还需要补齐哪些技能？' },
      ]
    case 'EDUCATION':
      return [
        { id: 'course-match', text: '我的专业和目标岗位匹配度如何？' },
        { id: 'project-pick', text: '在校期间哪些项目最适合放进简历？' },
      ]
    case 'AWARD':
    case 'CERTIFICATE':
      return [
        { id: 'value', text: '这类奖项/证书在 HR 眼里权重多大？' },
        { id: 'describe', text: '如何用一两句话讲清这个奖项的含金量？' },
      ]
    default:
      return []
  }
}

function localFollowUps(sectionType: string): Suggestion[] {
  return [
    { id: 'deeper', text: '能再展开讲一下刚才那个点的细节吗？' },
    { id: 'example', text: '可以给一个具体例子吗？' },
    { id: 'action', text: '基于你的建议，我下一步具体该做什么？' },
    ...(sectionType === 'PROJECT' || sectionType === 'INTERNSHIP'
      ? [{ id: 'data', text: '这部分有没有可以量化的成果可以补上？' }]
      : []),
  ]
}

const askedQuestions = computed(() => {
  return new Set(
    props.messages
      .filter((m) => m.role === 'user' && m.status !== 'failed')
      .map((m) => (m.content || '').replace(/\s+/g, '').slice(0, 40)),
  )
})

function isAlreadyAsked(text: string): boolean {
  return askedQuestions.value.has(text.replace(/\s+/g, '').slice(0, 40))
}

const starterSuggestions = computed<Suggestion[]>(() => {
  const label = props.sectionLabel || '这部分'
  const focused = (props.focusPoints || []).slice(0, 3)
  const focusBased: Suggestion[] = focused.map((fp, i) => ({
    id: `focus-${fp.id}`,
    text: `关于"${fp.point_text.slice(0, 18)}${fp.point_text.length > 18 ? '…' : ''}"，${i === 0 ? '请帮我深入分析一下。' : '面试时怎么讲更好？'}`,
  }))
  const sectionSpecific = sectionSpecificStarters(props.sectionType)
  const opener: Suggestion[] = props.sectionType
    ? [
        {
          id: 'overview',
          text: `请帮我整体梳理一下"${label}"这一部分的优势和不足。`,
        },
      ]
    : []
  const all: Suggestion[] = [
    ...opener,
    ...focusBased,
    ...sectionSpecific,
    ...UNIVERSAL_STARTERS,
  ]
  return all.filter((s) => !isAlreadyAsked(s.text)).slice(0, 6)
})

const followUpSuggestions = computed<Suggestion[]>(() => {
  const backendTexts = (props.followUps || []).filter(Boolean)
  const source = backendTexts.length
    ? backendTexts.map((t, i) => ({ id: `bk-${i}`, text: t }))
    : localFollowUps(props.sectionType)
  return source.filter((s) => !isAlreadyAsked(s.text)).slice(0, 4)
})

const lastAssistantIndex = computed(() => {
  for (let i = props.messages.length - 1; i >= 0; i--) {
    if (props.messages[i].role === 'assistant' && props.messages[i].status !== 'failed') {
      return i
    }
  }
  return -1
})

function pickSuggestion(text: string) {
  if (props.sending) return
  emit('pick-suggestion', text)
}

// ---------- Copy / export ----------

/** Per-message transient copy state: id of message that just flashed "已复制". */
const copiedId = ref<string | null>(null)

async function copyMessage(m: ChatMessage) {
  const text = m.content || ''
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // Fallback for non-secure contexts: a hidden textarea + execCommand.
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    try {
      document.execCommand('copy')
    } catch {}
    document.body.removeChild(ta)
  }
  copiedId.value = m.id
  window.setTimeout(() => {
    if (copiedId.value === m.id) copiedId.value = null
  }, 1500)
}

const exporting = ref(false)
const exportError = ref('')

async function exportToWord() {
  if (exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    await downloadChatDocx({
      title: props.chatTitle || props.sectionLabel || 'Section Chat',
      sectionName: props.sectionLabel || props.sectionType,
      sectionType: props.sectionType,
      messages: props.messages.map((m) => ({
        role: m.role,
        content: m.content,
        created_at: m.created_at,
      })),
    })
  } catch (e: any) {
    exportError.value = e?.message || '导出失败'
  } finally {
    exporting.value = false
  }
}

/** Pre-compute markdown HTML for assistant messages (user bubbles stay plain). */
function assistantHtml(content: string): string {
  return renderMarkdown(content || '')
}

// ---------- P4-3: "thinking process" UI helpers ----------
// The streaming output is presented as a fake "thinking process" block
// (deepseek-style): while streaming, the content is shown under a
// "思考中…" header with a blinking cursor; once done, the same content
// moves into the answer bubble and the thinking block collapses into
// a one-line "已思考 Ns ▶" header the user can click to re-expand.

/** Live "已思考 Ns" counter for the message currently streaming. */
const nowTick = ref(Date.now())
let thinkingTimer: ReturnType<typeof setInterval> | null = null

watch(
  () => props.messages.some((m) => m.status === 'streaming'),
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
  if (thinkingTimer) clearInterval(thinkingTimer)
  voice.cancel()
  voice.reset()
})

// P5: 长按录音 → 松手识别 → 文字回填 newMessage（不自动发送）。
// 仅在父组件传 showVoiceInput=true 时启用，识别回调通过 update:newMessage 同步给父组件。
const voice = useVoiceInput({
  onResult: (text: string) => {
    const cur = props.newMessage || ''
    const sep = cur && !cur.endsWith(' ') ? ' ' : ''
    emit('update:newMessage', (cur + sep + text).trim())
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

function thinkingElapsedSec(m: ChatMessage): number {
  if (!m.streamStartedAt) return 0
  const end = m.status === 'streaming' ? nowTick.value : (m.streamStartedAt + 1)
  return Math.max(1, Math.round((end - m.streamStartedAt) / 1000))
}

function toggleThinking(m: ChatMessage) {
  m.thinkingExpanded = !m.thinkingExpanded
}

/** Preview text shown in the collapsed thinking header — first line
 * of the streamed content, truncated. */
function thinkingPreview(m: ChatMessage): string {
  const text = (m.content || '').replace(/\s+/g, ' ').trim()
  return text.length > 40 ? text.slice(0, 40) + '…' : text || '（思考内容为空）'
}
</script>

<template>
  <div class="flex flex-col h-full w-full">
    <!-- Header -->
    <header
      class="flex items-center justify-between px-6 py-4 border-b border-white/10 flex-shrink-0"
    >
      <div class="flex flex-col min-w-0">
        <h2 class="text-sm tracking-widest text-white truncate">
          {{ chatTitle || 'Section Chat' }}
        </h2>
        <p class="text-[10px] tracking-widest text-zinc-500 mt-1 truncate">
          section · {{ sectionId }}
        </p>
      </div>
      <div class="flex items-center gap-2 flex-shrink-0 ml-3">
        <button
          type="button"
          class="text-[10px] tracking-widest px-2.5 py-1 rounded-full
                 border border-[#00ffcc]/30 bg-[#00ffcc]/[0.04]
                 text-[#00ffcc]/90 hover:bg-[#00ffcc]/15 hover:text-[#00ffcc]
                 disabled:opacity-30 disabled:cursor-not-allowed transition-colors flex items-center gap-1.5"
          :disabled="exporting || messages.length === 0"
          :title="exportError || '把整段对话导出为 Word 文档'"
          @click="exportToWord"
        >
          <span v-if="exporting" class="w-2 h-2 rounded-full bg-[#00ffcc] animate-pulse" />
          <span v-else class="text-xs">↓</span>
          <span>{{ exporting ? '导出中…' : '导出 Word' }}</span>
        </button>
        <button
          class="text-zinc-400 hover:text-white text-2xl leading-none
                 w-8 h-8 flex items-center justify-center
                 rounded-full hover:bg-white/5 transition-colors"
          aria-label="关闭"
          @click="emit('close')"
        >
          ×
        </button>
      </div>
    </header>

    <!-- Body (scrollable) -->
    <div class="flex-1 overflow-y-auto px-8 py-6 space-y-4 min-h-0 w-full">
      <div
        v-if="loadingChat || loadingHistory"
        class="text-center text-zinc-500 text-xs tracking-widest py-12"
      >
        {{ loadingChat ? '正在初始化聊天…' : '加载历史消息…' }}
      </div>
      <div
        v-else-if="error && messages.length === 0"
        class="text-center text-red-400 text-xs tracking-widest py-12"
      >
        <div>{{ error }}</div>
        <button
          class="block mx-auto mt-4 px-4 py-2 text-[10px] tracking-widest
                 border border-white/15 rounded text-zinc-300
                 hover:border-white/30 hover:text-white transition-colors"
          @click="emit('retry-init')"
        >
          重试
        </button>
      </div>

      <!-- ============ STARTER GUIDANCE (empty state) ============ -->
      <div
        v-else-if="messages.length === 0"
        class="flex flex-col items-center justify-center py-10 space-y-6"
      >
        <div class="text-center max-w-md space-y-2">
          <p class="text-[10px] tracking-[0.25em] uppercase text-[#00ffcc] font-mono">
            // AI Guidance
          </p>
          <p class="text-sm text-zinc-200 leading-relaxed">
            从下面挑一个方向开始，或直接在下方输入框自由提问。
          </p>
          <p class="text-xs text-zinc-500">
            已根据这一 section 的类型与关注点为你准备引导问题。
          </p>
        </div>

        <div
          v-if="starterSuggestions.length"
          class="w-full max-w-2xl grid grid-cols-1 sm:grid-cols-2 gap-2.5"
        >
          <button
            v-for="s in starterSuggestions"
            :key="s.id"
            type="button"
            class="group text-left px-4 py-3 rounded-xl border border-white/10
                   bg-white/[0.03] hover:border-[#00ffcc]/40 hover:bg-[#00ffcc]/[0.06]
                   transition-all duration-200 flex items-start gap-2.5"
            @click="pickSuggestion(s.text)"
          >
            <span
              class="text-[#00ffcc] mt-0.5 text-xs shrink-0 transition-transform group-hover:translate-x-0.5"
              >→</span
            >
            <span class="text-xs text-zinc-200 leading-relaxed">{{ s.text }}</span>
          </button>
        </div>
        <p v-else class="text-xs text-zinc-600">直接在下方输入框开始对话吧。</p>
      </div>

      <!-- ============ MESSAGE STREAM ============ -->
      <template v-else>
        <div
          v-for="(m, idx) in messages"
          :key="m.id"
          :class="[
            'flex flex-col max-w-[85%]',
            m.role === 'user' ? 'ml-auto items-end' : 'mr-auto items-start',
          ]"
        >
          <!-- BUBBLE: assistant uses rendered markdown, user shows raw text -->
          <div
            v-if="m.role === 'user'"
            class="rounded-2xl px-4 py-2.5 text-xs leading-relaxed whitespace-pre-wrap break-words
                   bg-[#00ffcc]/10 border border-[#00ffcc]/30 text-zinc-100"
          >
            {{ m.content }}
          </div>

          <!-- P4-3: streaming → fake "思考中" block (deepseek-style) -->
          <div
            v-else-if="m.status === 'streaming'"
            class="thinking-block w-full rounded-2xl border border-white/10
                   bg-white/[0.02] overflow-hidden"
          >
            <div class="thinking-header flex items-center gap-2 px-4 py-2
                        text-[10px] tracking-widest text-zinc-400">
              <span class="thinking-dot" />
              <span>思考中…</span>
              <span class="ml-auto text-zinc-600">{{ thinkingElapsedSec(m) }}s</span>
            </div>
            <div class="px-4 pb-3 pt-1 text-xs leading-relaxed text-zinc-300
                        whitespace-pre-wrap break-words">
              {{ m.content }}<span class="streaming-cursor">▋</span>
            </div>
          </div>

          <!-- P4-3: completed streamed message → collapsible thinking + answer -->
          <template v-else-if="m.wasStreamed">
            <!-- collapsed thinking header (click to expand) -->
            <button
              type="button"
              class="thinking-toggle w-full flex items-center gap-2 px-3 py-1.5 mb-1.5
                     text-[10px] tracking-widest text-zinc-500 hover:text-zinc-300
                     border border-white/5 bg-white/[0.02] rounded-lg transition-colors"
              @click="toggleThinking(m)"
            >
              <span class="thinking-arrow" :class="{ expanded: m.thinkingExpanded }">▶</span>
              <span>已思考 {{ thinkingElapsedSec(m) }}s</span>
              <span class="ml-2 text-zinc-600 truncate flex-1 text-left">
                {{ thinkingPreview(m) }}
              </span>
            </button>
            <div
              v-if="m.thinkingExpanded"
              class="thinking-expanded-block rounded-2xl border border-white/10
                     bg-white/[0.02] px-4 py-3 mb-1.5 text-xs leading-relaxed
                     text-zinc-400 whitespace-pre-wrap break-words"
            >
              {{ m.content }}
            </div>
            <div
              class="chat-md rounded-2xl px-4 py-2.5 text-xs leading-relaxed
                     bg-white/[0.04] border border-white/10 text-zinc-200
                     shadow-[0_4px_30px_rgba(0,255,204,0.04)] break-words"
            >
              <div class="chat-md-body" v-html="assistantHtml(m.content)"></div>
            </div>
          </template>

          <!-- historical (non-streamed) assistant message -->
          <div
            v-else
            class="chat-md rounded-2xl px-4 py-2.5 text-xs leading-relaxed
                   bg-white/[0.04] border border-white/10 text-zinc-200
                   shadow-[0_4px_30px_rgba(0,255,204,0.04)] break-words"
          >
            <div class="chat-md-body" v-html="assistantHtml(m.content)"></div>
          </div>

          <!-- meta line: time + per-message copy button + status / retry -->
          <div
            :class="['flex items-center gap-2 mt-1', m.role === 'user' ? 'justify-end' : 'justify-start']"
          >
            <span class="text-[10px] text-zinc-600">{{ formatTime(m.created_at) }}</span>
            <span v-if="m.status === 'sending'" class="text-[10px] text-zinc-500">
              发送中…
            </span>
            <span v-else-if="m.status === 'failed'" class="text-[10px] text-red-400">
              发送失败
            </span>
            <button
              v-if="m.status === 'failed'"
              class="text-[10px] text-[#00ffcc] hover:underline"
              @click="emit('retry', m)"
            >
              重试
            </button>
            <button
              v-if="!m.status || m.status === undefined"
              type="button"
              class="text-[10px] tracking-widest uppercase px-1.5 py-0.5 rounded
                     text-zinc-500 hover:text-[#00ffcc] hover:bg-white/5 transition-colors
                     flex items-center gap-1"
              :title="copiedId === m.id ? '已复制' : '复制这条消息'"
              @click="copyMessage(m)"
            >
              <span v-if="copiedId === m.id" class="text-[#00ffcc]">✓ 已复制</span>
              <span v-else>📋 复制</span>
            </button>
          </div>

          <!-- ============ FOLLOW-UP GUIDANCE under the LAST assistant msg ============ -->
          <div
            v-if="
              idx === lastAssistantIndex &&
              followUpSuggestions.length > 0 &&
              !sending
            "
            class="mt-3 w-full max-w-full space-y-2"
          >
            <p
              class="text-[10px] tracking-[0.2em] uppercase text-zinc-500 font-mono"
            >
              // 继续追问
            </p>
            <div class="flex flex-wrap gap-2">
              <button
                v-for="s in followUpSuggestions"
                :key="s.id"
                type="button"
                class="group px-3 py-1.5 text-[11px] leading-relaxed rounded-full
                       border border-[#00ffcc]/25 bg-[#00ffcc]/[0.04]
                       text-[#00ffcc]/90 hover:bg-[#00ffcc]/15 hover:border-[#00ffcc]/60
                       hover:text-[#00ffcc] transition-all duration-200
                       flex items-center gap-1.5"
                @click="pickSuggestion(s.text)"
              >
                <span class="text-[10px] opacity-70 group-hover:opacity-100">+</span>
                <span>{{ s.text }}</span>
              </button>
            </div>
          </div>
        </div>

        <!-- AI thinking indicator: shown while waiting for the first token -->
        <div
          v-if="sending && !messages.some((m) => m.status === 'streaming')"
          class="flex flex-col max-w-[85%] mr-auto items-start"
        >
          <div
            class="rounded-2xl px-4 py-3 text-xs leading-relaxed
                   bg-white/[0.04] border border-white/10 text-zinc-200
                   flex items-center gap-1.5"
          >
            <span class="thinking-dot" />
            <span class="thinking-dot" />
            <span class="thinking-dot" />
          </div>
        </div>
      </template>
    </div>

    <!-- Inline error banner (chat-level + export-level) -->
    <div
      v-if="(error && messages.length > 0) || exportError"
      class="px-6 py-2 bg-red-500/10 border-t border-red-500/30 text-[10px] text-red-300 tracking-widest text-center flex-shrink-0 flex items-center justify-center gap-2 flex-wrap"
    >
      <span v-if="error">{{ error }}</span>
      <span v-if="exportError">导出失败：{{ exportError }}</span>
      <button
        v-if="error"
        class="underline hover:no-underline"
        @click="emit('clear-error')"
      >
        ×
      </button>
      <button
        v-if="exportError"
        class="underline hover:no-underline"
        @click="exportError = ''"
      >
        ×
      </button>
    </div>

    <!-- Input -->
    <footer
      class="px-6 py-4 border-t border-white/10
             flex items-end gap-3 flex-shrink-0 w-full"
    >
      <textarea
        :value="newMessage"
        :placeholder="sending ? 'AI 正在回复…' : '输入消息，按 Enter 发送，Shift+Enter 换行'"
        :disabled="sending || voice.state.isRecording || voice.state.isRecognizing"
        rows="1"
        class="flex-1 resize-none bg-zinc-900/60 border border-white/10
               rounded-lg px-3 py-2 text-xs text-zinc-100
               focus:outline-none focus:border-[#00ffcc]/50
               disabled:opacity-50 max-h-32"
        @input="(e: any) => emit('update:newMessage', e.target.value)"
        @keydown.enter.exact.prevent="emit('send')"
      />
      <!-- P5: 长按说话按钮（mousedown 开始，mouseup 结束，mouseleave 短按取消） -->
      <button
        v-if="showVoiceInput && !sending"
        type="button"
        class="relative w-9 h-9 shrink-0 rounded-lg border border-white/10
               bg-white/[0.04] text-base flex items-center justify-center
               hover:border-white/30 hover:bg-white/[0.08]
               transition-colors select-none"
        :class="{
          'recording border-[#ff4d4f]/60 bg-[#ff4d4f]/10 text-[#ff4d4f]':
            voice.state.isRecording,
          'opacity-50 cursor-wait': voice.state.isRecognizing,
        }"
        :disabled="voice.state.isRecognizing"
        :aria-label="voice.state.isRecording ? '正在录音，松开结束' : '按住说话'"
        :title="voice.state.isRecording ? '正在录音…松开结束' : '按住说话'"
        @pointerdown.prevent="onVoicePointerDown($event)"
        @pointerup.prevent="voice.stop()"
        @contextmenu.prevent
      >
        <span v-if="voice.state.isRecognizing" class="voice-spinner" />
        <span v-else>🎙</span>
        <span v-if="voice.state.isRecording" class="voice-pulse" />
      </button>
      <button
        v-if="sending"
        class="px-4 py-2 text-xs tracking-widest rounded-lg
               border border-red-400/50 bg-red-400/10
               text-red-300 hover:bg-red-400/20
               transition-colors flex items-center gap-1.5"
        @click="emit('stop')"
      >
        <span class="w-2 h-2 rounded-sm bg-red-400" />
        停止生成
      </button>
      <button
        v-else
        :disabled="!newMessage.trim()"
        class="px-4 py-2 text-xs tracking-widest rounded-lg
               border border-[#00ffcc]/50 bg-[#00ffcc]/10
               text-[#00ffcc] hover:bg-[#00ffcc]/20
               disabled:opacity-30 disabled:cursor-not-allowed
               transition-colors"
        @click="emit('send')"
      >
        发送
      </button>
    </footer>
  </div>
</template>

<style scoped>
/* Streaming cursor blink */
.streaming-cursor {
  display: inline-block;
  color: #00ffcc;
  animation: cursor-blink 1s steps(2) infinite;
  margin-left: 1px;
}
@keyframes cursor-blink {
  0%, 50% { opacity: 1; }
  51%, 100% { opacity: 0; }
}

/* AI thinking dots animation */
.thinking-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #00ffcc;
  opacity: 0.4;
  animation: thinking-bounce 1.2s infinite ease-in-out;
}
.thinking-dot:nth-child(2) {
  animation-delay: 0.2s;
}
.thinking-dot:nth-child(3) {
  animation-delay: 0.4s;
}
@keyframes thinking-bounce {
  0%, 80%, 100% {
    opacity: 0.3;
    transform: scale(0.8);
  }
  40% {
    opacity: 1;
    transform: scale(1.1);
  }
}

/* P4-3: deepseek-style fake thinking process block */
.thinking-block {
  border-left: 2px solid rgba(0, 255, 204, 0.4);
}
.thinking-header {
  background: linear-gradient(
    90deg,
    rgba(0, 255, 204, 0.04) 0%,
    transparent 100%
  );
}
.thinking-header .thinking-dot {
  width: 5px;
  height: 5px;
}

.thinking-toggle {
  cursor: pointer;
  font-family: monospace;
}
.thinking-arrow {
  display: inline-block;
  transition: transform 0.2s ease;
  font-size: 9px;
}
.thinking-arrow.expanded {
  transform: rotate(90deg);
}
.thinking-expanded-block {
  border-left: 2px solid rgba(255, 255, 255, 0.08);
  font-family: monospace;
  color: #a1a1aa;
}

/* Polished typography for rendered markdown inside AI bubbles. */
.chat-md-body :deep(h1),
.chat-md-body :deep(h2),
.chat-md-body :deep(h3) {
  letter-spacing: 0.04em;
}
/* markdown.ts 已不再输出主题色 class，暗主题颜色由这里 :deep() 接管 */
.chat-md-body :deep(h2) {
  font-size: 1rem;
  font-weight: 500;
  color: theme('colors.white');
  margin-top: 1.5rem;
  margin-bottom: 0.75rem;
  padding-bottom: 0.5rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}
.chat-md-body :deep(h3) {
  font-size: 0.875rem;
  font-weight: 600;
  color: #00ffcc;
  margin-top: 1rem;
  margin-bottom: 0.5rem;
}
.chat-md-body :deep(strong) {
  color: theme('colors.zinc.100');
  font-weight: 600;
}
.chat-md-body :deep(em) {
  color: theme('colors.zinc.300');
}
.chat-md-body :deep(code) {
  color: #b9f6ca;
  background: rgba(255, 255, 255, 0.1);
  padding: 1px 4px;
  border-radius: 3px;
  font-size: 0.85em;
  font-family: var(--font-mono);
}
.chat-md-body :deep(ul),
.chat-md-body :deep(ol) {
  color: theme('colors.zinc.300');
  font-size: 0.75rem;
  margin: 6px 0;
  padding-left: 1.4rem;
}
.chat-md-body :deep(ul) { list-style-type: disc; }
.chat-md-body :deep(ol) { list-style-type: decimal; }
.chat-md-body :deep(li) {
  margin: 4px 0;
}
.chat-md-body :deep(blockquote) {
  color: theme('colors.zinc.400');
  font-size: 0.75rem;
  border-left: 2px solid rgba(0, 255, 204, 0.4);
  padding-left: 1rem;
  margin: 0.75rem 0;
  font-style: italic;
}
.chat-md-body :deep(p) {
  color: theme('colors.zinc.300');
  font-size: 0.75rem;
  margin: 6px 0;
}
.chat-md-body :deep(p):first-child {
  margin-top: 0;
}
.chat-md-body :deep(p):last-child {
  margin-bottom: 0;
}

/* P5: 长按说话按钮 —— 录音中红色脉冲 + 识别中旋转 spinner */
.voice-spinner,
.voice-pulse {
  pointer-events: none;
}
.voice-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid rgba(0, 255, 204, 0.3);
  border-top-color: #00ffcc;
  border-radius: 50%;
  animation: voice-spin 0.8s linear infinite;
}
@keyframes voice-spin {
  to { transform: rotate(360deg); }
}
.voice-pulse {
  position: absolute;
  inset: 0;
  border-radius: 0.5rem;
  box-shadow: 0 0 0 0 rgba(255, 77, 79, 0.6);
  animation: voice-pulse 1.2s infinite;
}
@keyframes voice-pulse {
  0% { box-shadow: 0 0 0 0 rgba(255, 77, 79, 0.6); }
  70% { box-shadow: 0 0 0 10px rgba(255, 77, 79, 0); }
  100% { box-shadow: 0 0 0 0 rgba(255, 77, 79, 0); }
}
</style>
