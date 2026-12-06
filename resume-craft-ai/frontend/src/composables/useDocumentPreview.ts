/**
 * useDocumentPreview — 简历预览渲染的 API + 状态管理（方案一）
 *
 * LeftPanel 用它加载/触发 PNG 预览渲染：
 *   - ensureDocument(resumeId)：先 GET 已渲染数据（快路径，命中缓存）；
 *     404 或非 READY 则 POST 触发渲染（首次约 3-5 秒）。
 *   - reloadDocument(resumeId)：区域内容编辑回填后强制 re-GET，刷新 PNG。
 *
 * 状态为**模块级单例**：LeftPanel 渲染 PNG 依赖此 `document`，区域编辑
 * （由 RegionChatPanel 触发）需让 LeftPanel 同步刷新，故所有调用方共享同一份
 * 响应式 state，而非各自独立实例。
 *
 * 状态：document（DocumentData|null）、loading、rendering、error。
 */
import { ref } from 'vue'
import axios from 'axios'
import type { DocumentData } from '@/types/document'

const API_BASE = '/api/v1'

// 模块级单例 state —— 所有 useDocumentPreview() 调用方共享。
const document = ref<DocumentData | null>(null)
const loading = ref(false)
const rendering = ref(false)
const error = ref('')

// 竞态保护 token：快速切换简历（A 的分析页 → 库 → 点 B 进分析）时，
// A 的 GET/render 请求可能晚于 B 返回，旧 token 的结果会被丢弃，
// 防止旧简历的 preview/regions 覆盖新简历（「框选区域乱出现」）。
let ensureToken = 0

async function getDocument(resumeId: string): Promise<DocumentData> {
  const res = await axios.get<DocumentData>(`${API_BASE}/documents/${resumeId}`)
  return res.data
}

async function renderDocument(resumeId: string): Promise<DocumentData> {
  const res = await axios.post<DocumentData>(`${API_BASE}/documents/${resumeId}/render`)
  return res.data
}

export function useDocumentPreview() {
  /**
   * LeftPanel onMounted 调用：先尝试 GET 已渲染数据；
   * 404（未渲染）或状态非 READY 则触发 POST render。
   */
  async function ensureDocument(resumeId: string) {
    const token = ++ensureToken
    loading.value = true
    error.value = ''
    try {
      // 1. fast path — cached READY render
      try {
        const data = await getDocument(resumeId)
        if (token !== ensureToken) return
        if (data.status === 'READY') {
          document.value = data
          return
        }
        // RENDERING / FAILED → fall through to re-render
      } catch (e: unknown) {
        // 404 = not rendered yet, expected; anything else bubbles up.
        const status = (e as { response?: { status?: number } })?.response?.status
        if (status !== 404) throw e
      }
      // 2. trigger render
      rendering.value = true
      const data = await renderDocument(resumeId)
      if (token !== ensureToken) return
      document.value = data
    } catch (e: unknown) {
      if (token !== ensureToken) return
      const err = e as { response?: { data?: { detail?: string } }; message?: string }
      error.value = err?.response?.data?.detail || err?.message || '预览生成失败'
      throw e
    } finally {
      // 仅当仍是最新请求时才归零 loading/rendering，避免误清新请求的加载态
      if (token === ensureToken) {
        loading.value = false
        rendering.value = false
      }
    }
  }

  /**
   * 强制 re-GET 当前渲染数据（忽略缓存）。区域内容编辑回填后由
   * RegionChatPanel 调用，触发 LeftPanel PNG + overlay 刷新。
   */
  async function reloadDocument(resumeId: string) {
    error.value = ''
    try {
      const data = await getDocument(resumeId)
      document.value = data
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } }; message?: string }
      error.value = err?.response?.data?.detail || err?.message || '刷新预览失败'
      throw e
    }
  }

  function reset() {
    document.value = null
    loading.value = false
    rendering.value = false
    error.value = ''
  }

  return {
    document,
    loading,
    rendering,
    error,
    ensureDocument,
    reloadDocument,
    getDocument,
    renderDocument,
    reset,
  }
}
