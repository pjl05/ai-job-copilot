/**
 * useResumeThumbnail — 简历卡片缩略图获取 + 懒渲染编排（个人专区 §五）
 *
 * 复用 documents 渲染管线：首页 PNG（preview_urls[0]）即卡片缩略图。
 *
 * 设计要点：
 *   - 模块级单例缓存（reactive Record），多卡片共享，避免重复请求
 *   - 三段式取图：① 已 READY 直接命中 → ② GET 现有渲染（廉价，无并发限制）
 *     → ③ POST 触发渲染（3-5s，并发≤2，呼应项目"最大 3 并发"的保守取值）
 *   - inflight Set 去重，同一 resumeId 不会并发重复请求
 *   - forceRerender 强制重渲染（用户点"重新生成预览"）
 *
 * 状态机：idle → loading → ready / rendering → ready / failed
 */
import { reactive, computed, type ComputedRef } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

export type ThumbStatus =
  | 'idle' // 从未尝试
  | 'loading' // GET 现有渲染中
  | 'ready' // 已拿到首页 PNG URL
  | 'rendering' // POST 渲染管线中
  | 'failed' // 渲染失败

export interface ThumbState {
  url: string | null
  status: ThumbStatus
  error: string
}

// —— 模块级单例 ——
const cache = reactive<Record<string, ThumbState>>({})
const inflight = new Set<string>()

// 并发≤2 的渲染队列
const MAX_CONCURRENT = 2
let activeCount = 0
const waitQueue: Array<() => void> = []

function acquireSlot(): Promise<void> {
  if (activeCount < MAX_CONCURRENT) {
    activeCount++
    return Promise.resolve()
  }
  return new Promise<void>((resolve) => waitQueue.push(resolve)).then(() => {
    activeCount++
  })
}

function releaseSlot(): void {
  activeCount--
  const next = waitQueue.shift()
  if (next) next()
}

function ensureEntry(resumeId: string): ThumbState {
  if (!cache[resumeId]) {
    cache[resumeId] = { url: null, status: 'idle', error: '' }
  }
  return cache[resumeId]
}

function applyReady(
  entry: ThumbState,
  data: { status?: string; preview_urls?: string[]; error_message?: string } | null | undefined,
): boolean {
  if (!data) return false
  if (data.status === 'READY' && Array.isArray(data.preview_urls) && data.preview_urls.length > 0) {
    entry.url = data.preview_urls[0]
    entry.status = 'ready'
    entry.error = ''
    return true
  }
  return false
}

/**
 * 廉价快路径：GET 现有渲染。命中 READY 即填充 URL；404/RENDERING/FAILED
 * 留给 ensureRendered 决定。无并发限制（GET 极轻）。
 */
async function tryGetCached(resumeId: string): Promise<void> {
  const entry = ensureEntry(resumeId)
  if (entry.status === 'ready') return
  if (inflight.has(resumeId)) return
  inflight.add(resumeId)
  if (entry.status === 'idle') entry.status = 'loading'
  try {
    const { data } = await axios.get(`${API_BASE}/documents/${resumeId}`)
    applyReady(entry, data)
    // 非 READY 状态保持原样（loading 回退 idle 让 ensureRendered 接手）
    if (entry.status === 'loading') entry.status = 'idle'
  } catch (e: unknown) {
    const status = (e as { response?: { status?: number } })?.response?.status
    if (status !== 404) {
      // 非预期错误，回退 idle 允许重试
      entry.status = 'idle'
    }
    // 404 = 从未渲染过，预期内，保持 idle
  } finally {
    inflight.delete(resumeId)
  }
}

/**
 * 触发渲染管线（并发≤2）。若 GET 发现已 READY 则跳过 POST。
 */
async function ensureRendered(resumeId: string): Promise<void> {
  const entry = ensureEntry(resumeId)
  if (entry.status === 'ready' || entry.status === 'rendering') return
  if (inflight.has(resumeId)) return
  inflight.add(resumeId)
  entry.status = 'rendering'
  entry.error = ''
  await acquireSlot()
  try {
    // 先 GET（可能上一会话已渲染）
    let data: { status?: string; preview_urls?: string[]; error_message?: string } | null = null
    try {
      const r = await axios.get(`${API_BASE}/documents/${resumeId}`)
      data = r.data
    } catch (e: unknown) {
      const status = (e as { response?: { status?: number } })?.response?.status
      if (status !== 404) throw e
    }
    if (!data || !applyReady(entry, data)) {
      // 触发渲染（~3-5s）
      const r = await axios.post(`${API_BASE}/documents/${resumeId}/render`)
      data = r.data
      if (!applyReady(entry, data)) {
        entry.status = 'failed'
        entry.error = data?.error_message || '渲染失败'
      }
    }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    entry.status = 'failed'
    entry.error = err?.response?.data?.detail || err?.message || '渲染失败'
  } finally {
    inflight.delete(resumeId)
    releaseSlot()
  }
}

export function useResumeThumbnail() {
  /** 取某简历的响应式缩略图状态（不存在则创建 idle 条目） */
  function getThumbState(resumeId: string): ComputedRef<ThumbState> {
    ensureEntry(resumeId)
    return computed(() => cache[resumeId])
  }

  /**
   * 懒加载入口：先廉价 GET，命中即返回；未命中再并发受限地 POST 渲染。
   * 卡片 IntersectionObserver 可见时调用。重复调用自动去重。
   */
  async function ensureThumbnail(resumeId: string): Promise<void> {
    const entry = ensureEntry(resumeId)
    // NOTE: 不能用 TS 的窄化判断 —— await 会异步改写 entry.status，TS 的控制流
    // 分析无法感知。这里读到一个本地变量，并在 await 之后用 `as ThumbStatus`
    // 重新比较，避免 "no overlap" 报错。
    if (entry.status === 'ready') return
    await tryGetCached(resumeId)
    if ((entry.status as ThumbStatus) === 'ready') return
    await ensureRendered(resumeId)
  }

  /** 强制重新渲染（"重新生成预览"按钮）。绕过 ready 守卫。 */
  async function forceRerender(resumeId: string): Promise<void> {
    const entry = ensureEntry(resumeId)
    if (inflight.has(resumeId)) return
    inflight.add(resumeId)
    entry.status = 'rendering'
    entry.error = ''
    await acquireSlot()
    try {
      const r = await axios.post(`${API_BASE}/documents/${resumeId}/render`)
      const data = r.data
      if (!applyReady(entry, data)) {
        entry.status = 'failed'
        entry.error = data?.error_message || '渲染失败'
      }
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } }; message?: string }
      entry.status = 'failed'
      entry.error = err?.response?.data?.detail || err?.message || '渲染失败'
    } finally {
      inflight.delete(resumeId)
      releaseSlot()
    }
  }

  return { getThumbState, ensureThumbnail, forceRerender }
}
