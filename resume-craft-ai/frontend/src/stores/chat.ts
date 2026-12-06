import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

/**
 * Chat Store（v4 "简历专区" 工作台）
 *
 * 范围：登录后默认页面的"AI 问答"体验（v3 仅做 UI 壳 + 本地历史）
 * - sessions: 历史会话列表（本地 localStorage 持久化）
 * - activeId: 当前激活的会话 id
 * - messages[id]: 当前会话内的消息列表
 *
 * 后续接入后端 LLM 时，把 sendMessage 替换为调 /api/v1/chat 流式接口即可。
 */

const STORAGE_KEY = 'chat_sessions_v1'

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  ts: number
}

export interface ChatSession {
  id: string
  title: string
  createdAt: number
  updatedAt: number
  messages: ChatMessage[]
}

function loadFromStorage(): ChatSession[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const arr = JSON.parse(raw) as ChatSession[]
    if (!Array.isArray(arr)) return []
    return arr
  } catch {
    return []
  }
}

function saveToStorage(sessions: ChatSession[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions))
  } catch {
    /* 忽略 */
  }
}

function uid(prefix = ''): string {
  return prefix + Math.random().toString(36).slice(2, 10) + Date.now().toString(36)
}

export const useChatStore = defineStore('chat', () => {
  const sessions = ref<ChatSession[]>(loadFromStorage())
  const activeId = ref<string | null>(sessions.value[0]?.id ?? null)

  const activeSession = computed<ChatSession | null>(
    () => sessions.value.find((s) => s.id === activeId.value) ?? null,
  )

  function persist() {
    saveToStorage(sessions.value)
  }

  function newSession(): ChatSession {
    const now = Date.now()
    const s: ChatSession = {
      id: uid('s_'),
      title: '新对话',
      createdAt: now,
      updatedAt: now,
      messages: [],
    }
    sessions.value.unshift(s)
    activeId.value = s.id
    persist()
    return s
  }

  function selectSession(id: string) {
    if (sessions.value.some((s) => s.id === id)) {
      activeId.value = id
    }
  }

  function deleteSession(id: string) {
    const idx = sessions.value.findIndex((s) => s.id === id)
    if (idx < 0) return
    sessions.value.splice(idx, 1)
    if (activeId.value === id) {
      activeId.value = sessions.value[0]?.id ?? null
    }
    persist()
  }

  function renameSession(id: string, title: string) {
    const s = sessions.value.find((x) => x.id === id)
    if (s) {
      s.title = title || '新对话'
      s.updatedAt = Date.now()
      persist()
    }
  }

  function clearAll() {
    sessions.value = []
    activeId.value = null
    persist()
  }

  /**
   * 发送一条用户消息，并模拟一条 assistant 回复（UI 壳）。
   * 真实接入时把下面的 setTimeout 替换成流式订阅。
   */
  function sendUserMessage(text: string): { userMsg: ChatMessage; assistantMsg: ChatMessage } | null {
    const trimmed = text.trim()
    if (!trimmed) return null
    let s = activeSession.value
    if (!s) s = newSession()

    const userMsg: ChatMessage = {
      id: uid('m_'),
      role: 'user',
      content: trimmed,
      ts: Date.now(),
    }
    s.messages.push(userMsg)

    const assistantMsg: ChatMessage = {
      id: uid('m_'),
      role: 'assistant',
      content:
        '（这是占位回复）我收到了你的问题：' +
        trimmed +
        '\n\n本模块当前为 UI 壳演示，后续会接入真实 LLM 流式接口。',
      ts: Date.now(),
    }
    s.messages.push(assistantMsg)

    if (s.title === '新对话' || s.title === '') {
      s.title = trimmed.slice(0, 18)
    }
    s.updatedAt = Date.now()
    persist()

    return { userMsg, assistantMsg }
  }

  return {
    sessions,
    activeId,
    activeSession,
    newSession,
    selectSession,
    deleteSession,
    renameSession,
    clearAll,
    sendUserMessage,
  }
})
