/**
 * Interview guide store — V2 module 8 / task 8-5.
 *
 * Drives the create + poll flow:
 *   1. createGuide() — POST /interview-guides → {id, status}
 *   2. pollGuide()   — GET /interview-guides/{id} every 5s until
 *                       status flips to DONE / FAILED.
 *
 * The store keeps the latest response on `result` so the result page
 * can render immediately after creation, and survives a soft refresh
 * via sessionStorage (same trick as jobRecommendation store).
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'

export interface InterviewGuideRead {
  id: string
  user_id: string
  resume_id: string
  job_matching_id: string | null
  company_name: string | null
  /** P3：目标岗位名，与 company_name 一起构成「公司 · 岗位 · 时间」命名 */
  position_title: string | null
  status: 'PENDING' | 'GENERATING' | 'DONE' | 'FAILED'
  content_markdown: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}

interface CreateResponse {
  id: string
  status: 'PENDING' | 'GENERATING'
}

const POLL_INTERVAL_MS = 5000
const POLL_TIMEOUT_MS = 180_000  // 3 min hard cap
const STORAGE_KEY = 'interview_guide_result'

export const useInterviewGuideStore = defineStore('interviewGuide', () => {
  const result = ref<InterviewGuideRead | null>(null)
  const polling = ref(false)
  const pollError = ref<string>('')
  let pollTimer: ReturnType<typeof setInterval> | null = null
  let pollStartedAt = 0

  function loadFromStorage() {
    if (result.value) return
    if (typeof sessionStorage === 'undefined') return
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (!raw) return
    try {
      result.value = JSON.parse(raw)
    } catch {
      sessionStorage.removeItem(STORAGE_KEY)
    }
  }

  function persist() {
    if (!result.value) return
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(result.value))
    } catch { /* ignore quota */ }
  }

  async function createGuide(payload: {
    job_matching_id?: string | null
    company_name?: string | null
  }): Promise<InterviewGuideRead> {
    const { data } = await axios.post<CreateResponse>(
      '/api/v1/interview-guides',
      payload,
    )
    // Optimistically seed with PENDING so the result page can
    // navigate immediately and show "生成中…" without an extra GET.
    const seeded: InterviewGuideRead = {
      id: data.id,
      user_id: '',
      resume_id: '',
      job_matching_id: payload.job_matching_id ?? null,
      company_name: payload.company_name ?? null,
      position_title: null,
      status: data.status,
      content_markdown: null,
      error_message: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    }
    result.value = seeded
    persist()
    return seeded
  }

  async function fetchGuide(id: string): Promise<InterviewGuideRead> {
    const { data } = await axios.get<InterviewGuideRead>(
      `/api/v1/interview-guides/${id}`,
    )
    result.value = data
    persist()
    return data
  }

  /**
   * V2 module 9 / task 9-?: list the current user's interview guides,
   * newest first. Used by the dashboard's "interview guide" entry to
   * surface previously generated guides. Tolerates both the
   * `{items, total}` envelope and a bare array, so the store stays
   * resilient to API refactors.
   */
  async function listGuides(): Promise<InterviewGuideRead[]> {
    const { data } = await axios.get('/api/v1/interview-guides')
    if (Array.isArray(data)) return data
    if (data && Array.isArray(data.items)) return data.items
    return []
  }

  /**
   * V2 module 9 (refactor): delete a guide. Backend should respond
   * 204 on success, 404 if the id is missing or not owned by the
   * current user. We surface 404 as "记录不存在或已被删除" so the
   * list page can refresh without surprising the user.
   */
  async function deleteGuide(id: string): Promise<void> {
    try {
      await axios.delete(`/api/v1/interview-guides/${id}`)
    } catch (e: unknown) {
      if (
        e &&
        typeof e === 'object' &&
        'response' in e &&
        (e as { response?: { status?: number } }).response?.status === 404
      ) {
        throw new Error('记录不存在或已被删除')
      }
      throw e
    }
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
    polling.value = false
  }

  /**
   * P4：通过后端导出端点下载面试指南（docx / pdf）。
   * 后端返回 OSS 预签名 URL + 文件名，前端用 <a download> 触发下载。
   * 用于全屏指南详情页的 PDF 下载（DOCX 走前端 buildGuideDocx 以保留封面）。
   */
  async function exportGuideFile(
    guideId: string,
    format: 'docx' | 'pdf',
  ): Promise<void> {
    if (!guideId) return
    const { data } = await axios.get<{ url: string; filename: string }>(
      `/api/v1/interview-guides/${guideId}/export`,
      { params: { format } },
    )
    const a = document.createElement('a')
    a.href = data.url
    a.download = data.filename || `interview_guide.${format}`
    a.style.display = 'none'
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    window.setTimeout(() => {
      document.body.removeChild(a)
    }, 100)
  }

  /**
   * Poll until status is DONE or FAILED, or until POLL_TIMEOUT_MS.
   * Returns the final InterviewGuideRead. Caller can navigate or
   * inspect error_message after this resolves.
   */
  async function pollGuide(id: string): Promise<InterviewGuideRead> {
    stopPolling()
    polling.value = true
    pollError.value = ''
    pollStartedAt = Date.now()

    const tick = async () => {
      if (Date.now() - pollStartedAt > POLL_TIMEOUT_MS) {
        stopPolling()
        pollError.value = '生成超时，请刷新页面重试'
        return
      }
      try {
        const r = await fetchGuide(id)
        if (r.status === 'DONE' || r.status === 'FAILED') {
          stopPolling()
        }
      } catch (e: unknown) {
        // 401 is handled globally (redirect). Other errors: keep
        // polling for the next tick unless we've been failing for
        // a while.
        pollError.value = extractMessage(e, '轮询失败')
      }
    }

    await tick()  // first hit immediately
    if (!polling.value) {
      return result.value as InterviewGuideRead
    }
    pollTimer = setInterval(tick, POLL_INTERVAL_MS)
    // Wait until polling flips false (DONE / FAILED / timeout).
    await new Promise<void>((resolve) => {
      const check = () => {
        if (!polling.value) resolve()
        else setTimeout(check, 200)
      }
      check()
    })
    return result.value as InterviewGuideRead
  }

  function clear() {
    stopPolling()
    result.value = null
    pollError.value = ''
    try {
      sessionStorage.removeItem(STORAGE_KEY)
    } catch { /* ignore */ }
  }

  return {
    result,
    polling,
    pollError,
    loadFromStorage,
    createGuide,
    fetchGuide,
    listGuides,
    deleteGuide,
    exportGuideFile,
    pollGuide,
    stopPolling,
    clear,
  }
})

function extractMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    return err.response?.data?.message ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}