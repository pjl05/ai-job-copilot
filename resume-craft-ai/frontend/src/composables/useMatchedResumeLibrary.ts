/**
 * useMatchedResumeLibrary — P6 岗位匹配简历库状态管理
 *
 * 模块级单例：个人专区「匹配简历库」Tab 拉取当前用户所有 MATCH_GENERATED
 * 简历版本（跨简历），前端按 job_matching_id 分组展示。
 *
 * 数据源：
 *   GET /api/v1/resume-versions/match-generated       → 扁平列表（带 jm 信息）
 *   GET /api/v1/resume-versions/{vid}/export?format=   → 下载 presigned URL
 *
 * 预览复用 useResumeVersions.fetchVersionPreview（同 /resume-versions/{vid}/preview
 * 端点），不在此重复封装。
 */
import { ref } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

export interface MatchedResumeVersionItem {
  version_id: string
  version_name: string
  resume_id: string
  job_matching_id: string | null
  company_name: string | null
  position_title: string | null
  match_score: number | null
  /** P7：关联的面试指南 id（jm 已生成指南时非空），供卡片「查看面试指南」跳转 */
  interview_guide_id: string | null
  /** P8：关联的网申包 id（优先按 resume_version_id 精确匹配；否则取 jm 下最新 DONE 包）。未生成时为 None */
  application_pack_id: string | null
  created_at: string
}

// 模块级单例 state —— 所有 useMatchedResumeLibrary() 调用方共享。
const versions = ref<MatchedResumeVersionItem[]>([])
const loading = ref(false)
/** 是否已加载过（避免重复请求；force=true 可强制刷新）。 */
const loaded = ref(false)
const error = ref('')

async function load(force = false): Promise<void> {
  if (loaded.value && !force) return
  loading.value = true
  error.value = ''
  try {
    const { data } = await axios.get<{
      items: MatchedResumeVersionItem[]
      total: number
    }>(`${API_BASE}/resume-versions/match-generated`)
    versions.value = data.items || []
    loaded.value = true
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string } }; message?: string }
    error.value =
      err?.response?.data?.message || err?.message || '加载匹配简历库失败'
    versions.value = []
  } finally {
    loading.value = false
  }
}

/** P6：下载指定版本（docx / pdf）。
 *  调 export 端点拿 OSS presigned URL + filename，用 <a download> 触发。 */
async function downloadVersion(
  versionId: string,
  format: 'docx' | 'pdf',
): Promise<void> {
  if (!versionId) return
  const { data } = await axios.get<{ url: string; filename: string }>(
    `${API_BASE}/resume-versions/${versionId}/export`,
    { params: { format } },
  )
  const a = document.createElement('a')
  a.href = data.url
  a.download = data.filename || `resume.${format}`
  a.style.display = 'none'
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  window.setTimeout(() => {
    document.body.removeChild(a)
  }, 100)
}

export function useMatchedResumeLibrary() {
  return {
    versions,
    loading,
    loaded,
    error,
    load,
    downloadVersion,
  }
}
