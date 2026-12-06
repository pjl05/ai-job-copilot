/**
 * Job matching store — V2 module 6 / task 6-4.
 *
 * Responsibilities:
 *   - Request STS credentials with upload_dir="job-postings"
 *   - Put the user's chosen job-posting image into OSS
 *   - Create a JobMatching record on the backend, which kicks off
 *     the OCR + analysis pipeline asynchronously
 *   - Fetch an existing JobMatching (used by 6-5's result page)
 *
 * The STS + OSS pattern mirrors the resume upload flow in
 * stores/resume.ts but is kept as a separate function (rather than
 * reaching into that store) so the two upload paths stay independent
 * and can evolve separately — job-posting images have a different
 * "shape" of validation downstream (heuristic OCR check, 6-3).
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'
// ali-oss 改为动态 import（见 putObjectToOss 内 `await import('ali-oss')`）。
// 静态 import 会让 store 模块加载时强制拉取 ali-oss chunk，而 ali-oss 内部
// 用了 ES2021+ API（.at / structuredClone 等），在微信 CEF / 旧 Safari 等
// 内核里初始化即抛兼容性错误，拖垮整个 jobMatching store 模块——连不需要
// OSS 的 listJobMatchings 也会被牵连（匹配历史列表一直"加载中"的根因）。
// 动态 import 后，只有真正上传图片时才加载 ali-oss，list 路径零依赖。

const API_BASE = '/api/v1'

export interface StsCredential {
  access_key_id: string
  access_key_secret: string
  security_token: string
  region: string
  bucket: string
  endpoint: string
  upload_dir: string
  key_prefix: string
  expiration: string
}

export type JobMatchingStatus =
  | 'PENDING'
  | 'EXTRACTING'
  | 'ANALYZING'
  | 'DONE'
  | 'FAILED'

export interface JobMatching {
  id: string
  user_id: string
  resume_id: string
  /** 本次匹配基于的简历版本 id（MATCH_GENERATED），null = 基于源简历内容。 */
  resume_version_id: string | null
  resume_image_key: string | null
  resume_image_url: string | null
  // Phase C（区域编辑与匹配模式）：纯文本 JD 时无图片，job_image_key 为 null。
  job_image_key: string | null
  job_image_url: string | null
  // V2 module 6 / task 6-7: ordered list of all OSS keys uploaded for
  // this matching (one per screenshot). Null/empty when the row predates
  // the multi-image feature — fall back to [job_image_key] in the UI.
  job_image_keys: string[] | null
  // Human-readable identifiers supplied by the user. Optional; the
  // history list falls back to "未命名公司 / 未命名岗位" when missing.
  company_name: string | null
  position_title: string | null
  job_content: string | null
  status: JobMatchingStatus
  match_score: number | null
  requirement_summary: string | null
  match_details: Record<string, any> | null
  risk_analysis: string | null
  strategy: string | null
  error_message: string | null
  // 匹配模式 1 页约束：用户在新建匹配时声明「1 页」或「可接受 2 页」偏好。
  // - one_page（默认）：RESUME_GENERATE 后走自适应压缩管线
  // - two_pages_ok：可接受 2 页，保留原模板与完整内容
  // 旧记录后端 DB 默认 one_page；前端可选展示。
  page_preference?: 'one_page' | 'two_pages_ok'
  created_at: string
  updated_at: string
}

export const useJobMatchingStore = defineStore('jobMatching', () => {
  const current = ref<JobMatching | null>(null)
  const loading = ref(false)
  const error = ref<string>('')

  /**
   * Request STS credentials for an OSS upload to the
   * "job-postings" directory by default. Returns the credential blob the
   * frontend needs to call OSS.put() directly from the browser.
   *
   * 2026-08-17 扩展：支持自定义 upload_dir（如 'appack-screenshots'
   * 用于网申界面截图上传，与 job-postings 隔离存储目录）。
   */
  async function requestStsCredential(
    suffix: string,
    uploadDir = 'job-postings',
  ): Promise<StsCredential> {
    const res = await axios.post(`${API_BASE}/uploads/sts`, {
      upload_dir: uploadDir,
      suffix,
    })
    return res.data
  }

  /**
   * Put the job-posting image into OSS using the STS credential.
   * Mirrors resume.putObjectToOss so the upload UX feels identical
   * to the resume upload flow the user already knows.
   */
  async function putObjectToOss(
    cred: StsCredential,
    file: File,
    onProgress?: (p: number) => void,
  ): Promise<void> {
    // 动态加载 ali-oss：仅在上传图片时拉取该 chunk，避免静态 import 让
    // listJobMatchings 等非上传路径被 ali-oss 的兼容性问题牵连。
    const { default: OSS } = await import('ali-oss')
    const client = new OSS({
      region: cred.region,
      bucket: cred.bucket,
      endpoint: 'https://oss-cn-hangzhou.aliyuncs.com',
      accessKeyId: cred.access_key_id,
      accessKeySecret: cred.access_key_secret,
      stsToken: cred.security_token,
      secure: true,
      cname: false,
    })
    await client.put(cred.key_prefix, file, {
      progress: (p: number) => onProgress?.(Math.round(p * 100)),
    })
  }

  /**
   * Create a JobMatching record on the backend, which triggers the
   * OCR + matching analysis pipeline asynchronously. Returns the
   * new record (with status=PENDING or EXTRACTING).
   *
   * V2 module 6 / task 6-7: accepts the full ordered list of OSS keys
   * (`jobImageKeys`), plus the human-readable company / position
   * identifiers. `jobImageKey` stays as the legacy single-image primary
   * key — the backend normalises the list so that keys[0] === key.
   *
   * Phase C（区域编辑与匹配模式）：支持纯文本 JD。`jobImageKey` 放宽为可选，
   * 新增 `jdText`：提供文本而无图片时后端直接写入 job_content 跳过 OCR。
   * 图片与文本至少一项（后端校验）。若同时提供，后端优先走图片 OCR。
   */
  async function createJobMatching(
    resumeId: string,
    jobImageKey?: string | null,
    options?: {
      jobImageKeys?: string[]
      jdText?: string
      companyName?: string
      positionTitle?: string
      // 匹配模式 1 页约束：用户在新建匹配时声明「1 页」或「可接受 2 页」偏好。
      // - one_page（默认）：RESUME_GENERATE 后走自适应压缩管线
      //   （排版压缩 → 内容精简 → 降级到标准模板）
      // - two_pages_ok：可接受 2 页，保留原模板与完整内容
      pagePreference?: 'one_page' | 'two_pages_ok'
      // 仅在当前独立简历内部预览旧 ResumeVersion 时传入。
      // 从简历库选择 match_generated 独立简历时不传，直接使用 resumeId。
      resumeVersionId?: string | null
    },
  ): Promise<JobMatching> {
    const payload: Record<string, unknown> = {
      resume_id: resumeId,
      page_preference: options?.pagePreference || 'one_page',
    }
    if (options?.resumeVersionId) {
      payload.resume_version_id = options.resumeVersionId
    }
    if (jobImageKey) {
      payload.job_image_key = jobImageKey
    }
    if (options?.jobImageKeys && options.jobImageKeys.length > 0) {
      payload.job_image_keys = options.jobImageKeys
    }
    if (options?.jdText && options.jdText.trim()) {
      payload.jd_text = options.jdText.trim()
    }
    if (options?.companyName?.trim()) {
      payload.company_name = options.companyName.trim()
    }
    if (options?.positionTitle?.trim()) {
      payload.position_title = options.positionTitle.trim()
    }
    const res = await axios.post(`${API_BASE}/job-matchings`, payload)
    return res.data
  }

  /**
   * Fetch a single JobMatching by id. Used by 6-5's result page
   * to poll for status updates (or to re-show a previous match).
   */
  async function fetchJobMatching(id: string): Promise<JobMatching> {
    const res = await axios.get(`${API_BASE}/job-matchings/${id}`)
    return res.data
  }

  /**
   * List all JobMatchings for the current user. Used by the upload
   * page (default view) and the dashboard history panel. The backend
   * returns rows ordered by created_at DESC.
   *
   * Phase C：可选 ``resumeId`` 过滤（匹配模式中栏只列当前简历的匹配记录）。
   * 不传则列全部（保持 JobMatchingUploadPanel 既有行为）。
   */
  async function listJobMatchings(resumeId?: string): Promise<JobMatching[]> {
    const params = resumeId ? { resume_id: resumeId } : undefined
    const res = await axios.get(`${API_BASE}/job-matchings`, { params })
    // Backend wraps the list in {items, total}; tolerate the bare-array
    // shape too so this store is robust against future refactors.
    const data = res.data
    if (Array.isArray(data)) return data
    if (data && Array.isArray(data.items)) return data.items
    return []
  }

  /**
   * V2 module 6 / task 6-6: trigger a fresh analysis for an existing
   * JobMatching (typically one that previously failed). The backend
   * resets status to PENDING and runs the OCR + matching pipeline
   * again on the same job_image_key, so the user doesn't have to
   * re-upload the image.
   */
  async function reanalyzeJobMatching(id: string): Promise<JobMatching> {
    const res = await axios.post(`${API_BASE}/job-matchings/${id}/analyze`)
    return res.data
  }

  /**
   * V2 module 6 / task 6-8: delete a JobMatching record. The backend
   * returns 204 on success, 404 if the id is missing or doesn't belong
   * to the current user (ownership is enforced server-side). On 404 we
   * surface a clear message so the history list can show a one-time
   * toast / inline error instead of silently failing.
   */
  async function deleteJobMatching(id: string): Promise<void> {
    try {
      await axios.delete(`${API_BASE}/job-matchings/${id}`)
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

  function reset() {
    current.value = null
    error.value = ''
  }

  return {
    current,
    loading,
    error,
    requestStsCredential,
    putObjectToOss,
    createJobMatching,
    fetchJobMatching,
    listJobMatchings,
    reanalyzeJobMatching,
    deleteJobMatching,
    reset,
  }
})
