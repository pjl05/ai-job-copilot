import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import axios from 'axios'
import OSS from 'ali-oss'

const API_BASE = '/api/v1'

export interface ResumeRecord {
  id: string
  status: string
  file_key: string
  file_url: string | null
  file_type: string
  file_size: number
  created_at: string
  source?: string
  /** 2026-09-13 统一简历模型：'upload' = 用户上传；'match_generated' = 匹配生成
   *  （独立 Resume 行，id 形如 rv_xxx，version_id == resume.id）。 */
  source_kind?: string
  /** 匹配生成简历的来源匹配 id（source_kind='match_generated' 时非空） */
  source_matching_id?: string | null
  /** 匹配生成简历的源上传简历 id */
  source_upload_resume_id?: string | null
  parsed_json?: Record<string, any> | null
  raw_text?: string | null
  /** 回收站（软删除）：非 NULL 表示该简历处于"已删除待恢复"状态 */
  deleted_at?: string | null
  /** 距离物理清除的剩余天数（仅 deleted_at 非 NULL 时有意义） */
  days_until_purge?: number | null
  /** 2026-08-31: PDF 上传链路的重建 .docx（仅 source='pdf_upload' 非空） */
  converted_key?: string | null
  converted_url?: string | null
  /** 2026-08-31: 用户上传的证件照 OSS key/url */
  photo_key?: string | null
  photo_url?: string | null
}

export interface FocusPoint {
  id: string
  point_text: string
  point_type: string
  source_quote: string | null
  order: number
}

export interface ResumeSection {
  id: string
  section_type: string
  category: string
  raw_text: string
  analysis_text: string
  focus_count: number
  order: number
  focus_points: FocusPoint[]
}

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

export const useResumeStore = defineStore('resume', () => {
  const resumes = ref<ResumeRecord[]>([])
  const hasResume = ref(false)
  const checked = ref(false)
  const loading = ref(false)

  // 用户在「个人专区」简历库里点击选中的那份简历 id。
  // null 时回退到 latestResume —— 保证旧入口（直接进简历专区）仍展示最新简历。
  // 由 ResumeCard.goAnalyze 设置；LeftPanel / ResumeCenterPanel 通过 currentResume 读取。
  const currentResumeId = ref<string | null>(null)

  // Convenience getter for the most recent resume. The API returns rows
  // sorted by created_at DESC so index 0 is the latest. Returns null
  // when the user hasn't uploaded any resume yet (or the list hasn't
  // been fetched). Used by JobRecommendationPage for prefill and by
  // any other code that wants "the user's current resume".
  const latestResume = computed<ResumeRecord | null>(
    () => resumes.value[0] ?? null
  )

  // 当前生效的简历：优先用户在列表里选中的那份（currentResumeId 命中），
  // 否则回退 latestResume。LeftPanel / ResumeCenterPanel 都用它来加载文档，
  // 这样点击非最新简历也能在左侧展示对应预览。
  const currentResume = computed<ResumeRecord | null>(() => {
    const id = currentResumeId.value
    if (id) {
      const hit = resumes.value.find((r) => r.id === id)
      if (hit) return hit
      // currentResumeId 指向的简历已不在列表（被删除）→ 回退 latest
      currentResumeId.value = null
    }
    return latestResume.value
  })

  function setCurrentResume(id: string) {
    currentResumeId.value = id
  }

  /** 新建/生成/恢复简历后的统一本地写入，避免必须整页刷新才能看到新节点。 */
  function upsertResume(record: ResumeRecord) {
    const exists = resumes.value.some((resume) => resume.id === record.id)
    const next = exists
      ? resumes.value.map((resume) => (resume.id === record.id ? record : resume))
      : [record, ...resumes.value]
    // 恢复旧简历时也保持与列表接口一致的 created_at 倒序，避免把恢复记录
    // 误当成 latestResume，影响默认分析/匹配目标。
    resumes.value = next.sort(
      (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    )
    hasResume.value = resumes.value.length > 0
    checked.value = true
  }

  async function requestStsCredential(
    suffix: string,
    uploadDir: 'resumes' | 'job-postings' | 'fragments' | 'avatars' = 'resumes',
  ): Promise<StsCredential> {
    const res = await axios.post(`${API_BASE}/uploads/sts`, {
      upload_dir: uploadDir,
      suffix,
    })
    return res.data
  }

  async function fetchMyResumes() {
    loading.value = true
    try {
      const res = await axios.get(`${API_BASE}/resumes`)
      resumes.value = res.data
      hasResume.value = res.data.length > 0
      checked.value = true
    } catch (e) {
      // Do NOT swallow 401 here — the global axios interceptor (see main.ts)
      // will clear auth and bounce the user to /login. For any other error
      // (network, 5xx, etc.) we still mark the lookup as "done" so the UI
      // stops spinning, but we don't pretend there are no resumes.
      const status = (e as any)?.response?.status
      if (status !== 401) {
        checked.value = true
        hasResume.value = false
      }
      throw e
    } finally {
      loading.value = false
    }
  }

  async function putObjectToOss(cred: StsCredential, file: File, onProgress?: (p: number) => void) {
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

  async function createResumeRecord(
    fileKey: string,
    fileType: string,
    fileSize: number,
    options?: { photoKey?: string; source?: 'upload' | 'pdf_upload' },
  ) {
    // v3 改动（决策1）：不再传 raw_text，后端统一从 OSS 下载 .docx 提取文本。
    // 2026-08-31 PDF 拓展：上传 PDF 时 source='pdf_upload' + 同步 photoKey（可选）。
    const res = await axios.post(`${API_BASE}/resumes`, {
      file_key: fileKey,
      file_type: fileType,
      file_size: fileSize,
      page_count: 1,
      source: options?.source ?? 'upload',
      photo_key: options?.photoKey ?? null,
    })
    const record = res.data as ResumeRecord
    upsertResume(record)
    return record
  }

  async function fetchLatestResume(): Promise<ResumeRecord | null> {
    await fetchMyResumes()
    return resumes.value[0] || null
  }

  /**
   * Soft-delete one resume via DELETE /resumes/{id}.
   * 上传与匹配生成简历均为独立记录；这里只移动当前记录到回收站，
   * 不删除其他简历或关联数据。
   * 调用方应使用 fetchRecycleBin() 读取回收站中的简历，可调用
   * restoreResume() 还原（7 天内）或 purgeResume() 立即物理清除。
   */
  async function deleteResume(resumeId: string) {
    await axios.delete(`${API_BASE}/resumes/${resumeId}`)
    resumes.value = resumes.value.filter((r) => r.id !== resumeId)
    hasResume.value = resumes.value.length > 0
    // 删除的正是当前选中简历 → 清空，currentResume 会自动回退到 latest
    if (currentResumeId.value === resumeId) {
      currentResumeId.value = null
    }
  }

  /** 拉取当前用户回收站中的简历（仅未过期的，按删除时间 DESC）。 */
  async function fetchRecycleBin(): Promise<ResumeRecord[]> {
    const res = await axios.get(`${API_BASE}/resumes/recycle-bin`)
    return res.data as ResumeRecord[]
  }

  /** 恢复回收站中的简历（仅 7 天保留期内有效，内容与关联数据完整保留）。 */
  async function restoreResume(resumeId: string): Promise<ResumeRecord> {
    const res = await axios.post(`${API_BASE}/resumes/${resumeId}/restore`)
    const record = res.data as ResumeRecord
    upsertResume(record)
    return record
  }

  /** 立即物理清除回收站中的简历（不等 7 天）。 */
  async function purgeResume(resumeId: string) {
    await axios.delete(`${API_BASE}/resumes/${resumeId}/purge`)
  }

  async function fetchSections(resumeId: string): Promise<ResumeSection[]> {
    const res = await axios.get(`${API_BASE}/resumes/${resumeId}/sections`)
    return res.data
  }

  function reset() {
    resumes.value = []
    hasResume.value = false
    checked.value = false
    currentResumeId.value = null
  }

  return {
    resumes,
    hasResume,
    checked,
    loading,
    currentResumeId,
    latestResume,
    currentResume,
    setCurrentResume,
    upsertResume,
    fetchMyResumes,
    requestStsCredential,
    createResumeRecord,
    putObjectToOss,
    fetchLatestResume,
    deleteResume,
    fetchRecycleBin,
    restoreResume,
    purgeResume,
    fetchSections,
    reset,
  }
})
