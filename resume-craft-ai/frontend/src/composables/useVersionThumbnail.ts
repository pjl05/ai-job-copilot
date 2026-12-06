/**
 * useVersionThumbnail — 匹配生成版本（MATCH_GENERATED）的缩略图懒加载
 *
 * 复用 /resume-versions/{vid}/preview 端点，仅取首页 PNG（preview_urls[0]）作为
 * 画板堆叠标记的缩略图。
 *
 * 与 useResumeThumbnail 的区别：
 *   - useResumeThumbnail 针对上传简历（resume_id），走 /documents/{rid}，可触发渲染
 *   - 本 composable 针对匹配版本（version_id），走 /resume-versions/{vid}/preview，
 *     只读（匹配版本在生成时已渲染，无需 POST 触发）
 *
 * 模块级单例缓存，多组件共享；inflight 去重防止并发重复请求。
 */
import { reactive, computed, type ComputedRef } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

export type VersionThumbStatus = 'idle' | 'loading' | 'ready' | 'failed'

export interface VersionThumbState {
  url: string | null
  status: VersionThumbStatus
  error: string
}

// —— 模块级单例 ——
const cache = reactive<Record<string, VersionThumbState>>({})
const inflight = new Set<string>()

function ensureEntry(versionId: string): VersionThumbState {
  if (!cache[versionId]) {
    cache[versionId] = { url: null, status: 'idle', error: '' }
  }
  return cache[versionId]
}

async function loadThumbnail(versionId: string): Promise<void> {
  const entry = ensureEntry(versionId)
  if (entry.status === 'ready') return
  if (inflight.has(versionId)) return
  inflight.add(versionId)
  entry.status = 'loading'
  entry.error = ''
  try {
    const { data } = await axios.get<{
      preview_urls?: string[]
    }>(`${API_BASE}/resume-versions/${versionId}/preview`)
    if (Array.isArray(data.preview_urls) && data.preview_urls.length > 0) {
      entry.url = data.preview_urls[0]
      entry.status = 'ready'
    } else {
      entry.status = 'failed'
      entry.error = '无预览图'
    }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    entry.status = 'failed'
    entry.error = err?.response?.data?.detail || err?.message || '加载预览失败'
  } finally {
    inflight.delete(versionId)
  }
}

export function useVersionThumbnail() {
  /** 取某版本的响应式缩略图状态（不存在则创建 idle 条目） */
  function getThumbState(versionId: string): ComputedRef<VersionThumbState> {
    ensureEntry(versionId)
    return computed(() => cache[versionId])
  }

  /** 直接返回 reactive 状态对象引用（用于模板 v-for 中直接访问 .status/.url） */
  function getThumbEntry(versionId: string): VersionThumbState {
    return ensureEntry(versionId)
  }

  /** 懒加载入口：GET 版本预览，取首页 PNG。重复调用自动去重。 */
  async function ensureThumbnail(versionId: string): Promise<void> {
    await loadThumbnail(versionId)
  }

  return { getThumbState, getThumbEntry, ensureThumbnail }
}
