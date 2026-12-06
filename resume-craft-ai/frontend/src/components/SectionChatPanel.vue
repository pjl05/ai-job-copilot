<script setup lang="ts">
/**
 * SectionChatPanel — V2 module 4 + redesign 2026-07-12.
 *
 * Chat panel for a single resume section. Two presentation modes:
 *
 *   - 'drawer' (default): Teleported to body, slides in from the right.
 *   - 'inline': renders in-place inside the parent's flex column.
 *
 * Bug fix 2026-07-12: previously, chatId was component-scoped and
 * never reset on sectionId change. Reopening the panel with a new
 * sectionId reused the old chatId, so messages were sent to the
 * wrong section's chat and history showed the wrong context. Now
 * any sectionId change clears chatId/messages/error before resolving
 * a new chat for the new section.
 */
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import axios from 'axios'
import PanelBody from './PanelBody.vue'
import { useAuthStore } from '../stores/auth'
import { streamSSE } from '@/utils/sse'

interface FocusPoint {
  id: string
  point_text: string
  point_type: string
  source_quote: string | null
  order: number
}

const props = withDefaults(
  defineProps<{
    sectionId: string
    open: boolean
    focusedPointId?: string | null
    /** 'drawer' (Teleport, fixed right-side, sm:w-[480px])
     *  'inline' (no Teleport, fills parent column, w-full) */
    mode?: 'drawer' | 'inline'
    /** Section metadata forwarded from ResumeSectionsPage for guidance. */
    sectionType?: string
    sectionLabel?: string
    focusPoints?: FocusPoint[]
  }>(),
  {
    focusedPointId: null,
    mode: 'drawer',
    sectionType: '',
    sectionLabel: '',
    focusPoints: () => [],
  },
)

const emit = defineEmits<{
  (e: 'update:open', value: boolean): void
  (e: 'chat-ready', payload: { chatId: string; sectionId: string }): void
}>()

interface ChatRead {
  id: string
  section_id: string
  title: string
  created_at: string
  updated_at: string
}

interface ChatMessageRead {
  id: string
  chat_id: string
  role: 'user' | 'assistant'
  content: string
  focused_point_id: string | null
  created_at: string
}

interface SendMessageResponse {
  user_message: ChatMessageRead
  ai_message: ChatMessageRead
  follow_ups?: string[]
}

interface FollowUpsPollResponse {
  status: 'ready' | 'pending'
  follow_ups: string[]
}

type LocalMessage = ChatMessageRead & {
  status?: 'sending' | 'failed' | 'streaming'
  wasStreamed?: boolean
  thinkingExpanded?: boolean
  streamStartedAt?: number
}

const chatId = ref<string | null>(null)
const chatTitle = ref<string>('')
const messages = ref<LocalMessage[]>([])
const newMessage = ref<string>('')
const sending = ref(false)
const loadingChat = ref(false)
const loadingHistory = ref(false)
const error = ref<string>('')
const followUps = ref<string[]>([])
const isDemo = ref(false)

const messageListRef = useTemplateRef<HTMLDivElement>('messageListRef')
const isInline = computed(() => props.mode === 'inline')

const auth = useAuthStore()
isDemo.value = auth.isDemo

// Track the sectionId we last bound a chat to. Without this, reopening
// the panel with the same sectionId would skip ensureChat (good) but
// changing sectionId without boundSectionId tracking would skip the
// reset too — we need a fresh "have I bound THIS sectionId" check.
let boundSectionId: string | null = null

watch(
  () => [props.open, props.sectionId] as const,
  async ([isOpen, sectionId]) => {
    if (!isOpen) return // closed — leave state intact for re-open
    if (sectionId === boundSectionId && chatId.value) {
      // Same section already resolved — no work needed.
      return
    }
    // New section (or first open): reset everything, then bind.
    cancelFollowUpsPoll()
    if (abortController) abortController.abort()
    chatId.value = null
    chatTitle.value = ''
    messages.value = []
    followUps.value = []
    error.value = ''
    boundSectionId = sectionId
    await ensureChat(sectionId)
  },
  { immediate: true },
)

watch(chatId, async (id) => {
  if (!id) return
  await fetchHistory(id)
})

watch(
  () => messages.value.length,
  async () => {
    await nextTick()
    if (messageListRef.value) {
      messageListRef.value.scrollTop = messageListRef.value.scrollHeight
    }
  },
)

// ---------- Networking ----------

/** Track the active follow-ups polling timer so a new send or panel
 * close can cancel it cleanly. */
let followUpsTimer: ReturnType<typeof setTimeout> | null = null

/** AbortController for the in-flight send request — cancelled when the
 * panel closes or a new message is sent, preventing ghost requests. */
let abortController: AbortController | null = null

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
      const { data } = await axios.get<FollowUpsPollResponse>(
        `/api/v1/chats/${chatId}/messages/${aiMessageId}/follow-ups`,
      )
      if (data.status === 'ready' && data.follow_ups?.length) {
        followUps.value = data.follow_ups.filter(Boolean)
        return
      }
    } catch {
      // Silently ignore — follow-ups are best-effort.
    }
    if (attempt < maxAttempts) {
      followUpsTimer = setTimeout(poll, intervalMs)
    }
  }
  // Small initial delay — the background LLM task needs time to complete.
  followUpsTimer = setTimeout(poll, intervalMs)
}

async function ensureChat(sectionId: string) {
  loadingChat.value = true
  error.value = ''
  try {
    // 路径 1：查询是否已有 chat（GET 不会被中间件拦截）
    let existing: ChatRead | null = null
    try {
      const res = await axios.get<ChatRead | null>(
        `/api/v1/chats/by-section/${sectionId}`,
      )
      existing = res.data
    } catch (lookupErr) {
      // 查询失败不致命：测试账号仍尝试 POST（会被拦截，走 catch），
      // 正式账号则继续 POST 创建路径。
      console.warn('[chat] lookup existing chat failed', lookupErr)
    }
    if (existing) {
      chatId.value = existing.id
      chatTitle.value = existing.title
      emit('chat-ready', { chatId: existing.id, sectionId })
      return
    }
    // 路径 2：没有现成 chat。测试账号不能创建，只能显示空消息。
    if (isDemo.value) {
      return
    }
    // 路径 3：正式账号 POST 创建（idempotent）。
    const { data } = await axios.post<ChatRead>('/api/v1/chats', {
      section_id: sectionId,
    })
    chatId.value = data.id
    chatTitle.value = data.title
    emit('chat-ready', { chatId: data.id, sectionId })
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, '加载聊天失败')
  } finally {
    loadingChat.value = false
  }
}

async function fetchHistory(id: string) {
  loadingHistory.value = true
  try {
    const { data } = await axios.get<ChatMessageRead[]>(
      `/api/v1/chats/${id}/messages`,
    )
    messages.value = Array.isArray(data) ? data : []
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, '加载历史消息失败')
  } finally {
    loadingHistory.value = false
  }
}

async function send() {
  const text = newMessage.value.trim()
  if (!text || !chatId.value || sending.value) return

  // 测试账号不能发送新消息
  if (isDemo.value) {
    error.value = '测试账号仅展示已测试数据，如需体验完整功能，请注册正式账号。'
    return
  }

  sending.value = true
  cancelFollowUpsPoll()
  // Abort any previous in-flight request before starting a new one.
  if (abortController) abortController.abort()
  abortController = new AbortController()
  followUps.value = [] // hide stale follow-ups while a new request is in flight
  const tempId = `local-${Date.now()}`
  messages.value.push({
    id: tempId,
    chat_id: chatId.value,
    role: 'user',
    content: text,
    focused_point_id: props.focusedPointId,
    created_at: new Date().toISOString(),
    status: 'sending',
  })
  newMessage.value = ''

  // AI streaming placeholder
  const aiTempId = `ai-stream-${Date.now()}`
  let aiStarted = false
  let metaReceived = false

  try {
    await streamSSE(
      `/api/v1/chats/${chatId.value}/messages/stream`,
      { content: text, focused_point_id: props.focusedPointId },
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
          if (!aiStarted) {
            aiStarted = true
            messages.value.push({
              id: aiTempId,
              chat_id: chatId.value!,
              role: 'assistant',
              content: data.content ?? '',
              focused_point_id: null,
              created_at: new Date().toISOString(),
              status: 'streaming',
              wasStreamed: true,
              streamStartedAt: Date.now(),
            })
          } else {
            const aiIdx = messages.value.findIndex((m) => m.id === aiTempId)
            if (aiIdx >= 0) {
              messages.value[aiIdx] = {
                ...messages.value[aiIdx],
                content: messages.value[aiIdx].content + data.content,
              }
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
          pollFollowUps(chatId.value!, data.ai_message_id!)
        },
        onError: (data) => {
          error.value = `AI 回复中断：${data.message}`
        },
      },
    )
  } catch (e: unknown) {
    // AbortError — user cancelled or panel closed
    if (e instanceof DOMException && e.name === 'AbortError') {
      // If meta wasn't received, the user message wasn't confirmed — remove it
      if (!metaReceived) {
        messages.value = messages.value.filter((m) => m.id !== tempId)
      }
      // If AI streaming started, mark it as done (partial content stays)
      const aiIdx = messages.value.findIndex((m) => m.id === aiTempId)
      if (aiIdx >= 0) {
        messages.value[aiIdx] = {
          ...messages.value[aiIdx],
          status: undefined,
        }
      }
    } else {
      const idx = messages.value.findIndex((m) => m.id === tempId)
      if (idx >= 0) {
        messages.value.splice(idx, 1, {
          ...messages.value[idx],
          status: 'failed',
        })
      }
      error.value = extractErrorMessage(e, '发送失败')
    }
  } finally {
    sending.value = false
    abortController = null
  }
}

function pickSuggestion(text: string) {
  // Fill the textarea and immediately send — clicking a suggestion means
  // "I want to ask exactly this".
  newMessage.value = text
  send()
}

function retry(message: LocalMessage) {
  if (!chatId.value || message.role !== 'user') return
  newMessage.value = message.content
  messages.value = messages.value.filter((m) => m.id !== message.id)
  send()
}

function close() {
  cancelFollowUpsPoll()
  if (abortController) abortController.abort()
  emit('update:open', false)
}

function stopSend() {
  if (abortController) abortController.abort()
}

function extractErrorMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    return err.response?.data?.message ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}
</script>

<template>
  <!-- Inline mode: render in parent column, fill 100% -->
  <div
    v-if="isInline && open"
    class="flex-1 min-h-0 w-full h-full flex flex-col overflow-hidden"
  >
    <PanelBody
      :chat-title="chatTitle"
      :section-id="sectionId"
      :messages="messages"
      :error="error"
      :loading-chat="loadingChat"
      :loading-history="loadingHistory"
      :sending="sending"
      :new-message="newMessage"
      :section-type="sectionType"
      :focus-points="focusPoints"
      :follow-ups="followUps"
      :show-voice-input="true"
      @update:new-message="(v) => (newMessage = v)"
      @close="close"
      @send="send"
      @stop="stopSend"
      @retry="retry"
      @clear-error="error = ''"
      @retry-init="() => ensureChat(sectionId)"
      @pick-suggestion="pickSuggestion"
    />
  </div>

  <!-- Drawer mode: Teleport to body so canvas stays interactive -->
  <Teleport v-else-if="open" to="body">
    <Transition name="slide-fade">
      <div
        class="fixed inset-y-0 right-0 w-full sm:w-[480px] z-50
               bg-zinc-950/95 backdrop-blur-md
               border-l border-white/10 shadow-2xl
               flex flex-col"
      >
        <PanelBody
          :chat-title="chatTitle"
          :section-id="sectionId"
          :messages="messages"
          :error="error"
          :loading-chat="loadingChat"
          :loading-history="loadingHistory"
          :sending="sending"
          :new-message="newMessage"
          :section-type="sectionType"
          :section-label="sectionLabel"
          :focus-points="focusPoints"
          :follow-ups="followUps"
          :show-voice-input="true"
          @update:new-message="(v) => (newMessage = v)"
          @close="close"
          @send="send"
          @retry="retry"
          @clear-error="error = ''"
          @retry-init="() => ensureChat(sectionId)"
          @pick-suggestion="pickSuggestion"
        />
      </div>
    </Transition>

    <Transition name="fade">
      <div
        class="fixed inset-0 z-40 bg-black/40 backdrop-blur-sm"
        @click="close"
      />
    </Transition>
  </Teleport>
</template>

<style scoped>
.slide-fade-enter-active,
.slide-fade-leave-active {
  transition: transform 0.25s ease, opacity 0.25s ease;
}
.slide-fade-enter-from,
.slide-fade-leave-to {
  transform: translateX(100%);
  opacity: 0;
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from,
.fade-enter-to,
.fade-leave-to {
  opacity: 0;
}
</style>