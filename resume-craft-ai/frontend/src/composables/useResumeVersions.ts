/**
 * useResumeVersions — 匹配生成过程的临时预览与进度状态。
 *
 * currentVersionId 仅在匹配流程内指向本次生成结果，供左侧临时预览；
 * 分析区不再提供简历版本切换器，进入分析时始终直接使用当前 Resume。
 */
import { ref } from 'vue'
import axios from 'axios'
import type { TextBlockItem, ResumeRegion } from '@/types/document'

const API_BASE = '/api/v1'

export interface ResumeVersionRead {
  id: string
  resume_id: string
  job_matching_id: string | null
  version_name: string
  /** 用户可读展示名，供匹配详情等历史视图使用。 */
  display_name: string
  file_key: string
  file_url: string | null
  source_type: 'ORIGINAL' | 'MATCH_GENERATED'
  created_at: string
  updated_at: string
}

export interface VersionPreviewData {
  version_id: string
  version_name: string
  source_type: string
  preview_urls: string[]
  page_count: number
  page_width: number
  page_height: number
  paragraphs: { index: number; text: string; style_hint?: string; bold?: boolean; font_size?: number | null }[]
  /** PyMuPDF 像素坐标。 */
  text_blocks?: TextBlockItem[]
  /** 该版本已框选的区域列表（null = 未框选）。 */
  regions?: ResumeRegion[] | null
  /** 分部分对比数据（ResumeVersionCard 用，与框选无关）。 */
  section_comparisons?: unknown[]
}

// 模块级单例 state —— 所有 useResumeVersions() 调用方共享。
const currentVersionId = ref<string | null>(null)

/** 流式预览段落：简历生成过程中，LLM 每完成一段改写就推一条。
 *  LeftPanel 在流式生成期间用这些段落渲染"打字机"预览效果；
 *  done 后 currentVersionId 有值 → 切换到 PNG 预览，streamingParagraphs 清空。 */
export interface StreamingParagraph {
  paragraph_index: number
  new_text: string
}
const streamingParagraphs = ref<StreamingParagraph[]>([])

// ============================================================
// 简历生成步骤进度可视化（取代打字机逐字预览）
//   生成新简历版本（首版 / 迭代 / 补充融入）时，左侧不再逐字渲染内容，
//   而是显示「5 步进度面板」：分析需求 → 匹配定位 → 重写内容 → 校验格式
//   → 生成预览。后端 SSE content delta 按关键词映射到对应步骤；
//   首版的 paragraph delta 计入 paragraphCount 在「重写内容」步骤展示。
//   done 后 finishGenerateProgress 清空 → LeftPanel 自动切到 PNG 预览。
// ============================================================
export interface ProgressStep {
  label: string
  status: 'pending' | 'active' | 'done'
}
export interface GenerateProgress {
  steps: ProgressStep[]
  /** 当前步骤的详细文案（后端 content delta 原文）。 */
  currentText: string
  /** 已改写段落数（首版生成时「重写内容」步骤展示）。 */
  paragraphCount: number
  /** 是否生成中。 */
  active: boolean
}
const STEP_LABELS = ['分析需求', '匹配定位', '重写内容', '校验格式', '生成预览']
// 关键词→步骤映射。匹配顺序敏感：step4(完成/构建) 必须在 step2(改写) 之前，
// 否则「改写完成」会被 step2 的「改写」误匹配。
const STEP_MATCHERS: { idx: number; re: RegExp }[] = [
  { idx: 4, re: /完成|构建|渲染|预览/ },
  { idx: 0, re: /分析|理解/ },
  { idx: 1, re: /匹配|定位|结合/ },
  { idx: 2, re: /重写|执行|融入|改写/ },
  { idx: 3, re: /校验|检查/ },
]
const generateProgress = ref<GenerateProgress | null>(null)

/** 开始一次生成进度（初始化 5 步，第 0 步 active）。 */
function startGenerateProgress(): void {
  generateProgress.value = {
    steps: STEP_LABELS.map((label, i) => ({
      label,
      status: i === 0 ? 'active' as const : 'pending' as const,
    })),
    currentText: '',
    paragraphCount: 0,
    active: true,
  }
}

/** 收到后端 content delta：更新当前文案，并按关键词推进步骤。
 *  单调推进：只前进不后退，避免 delta 片段中关键词反复导致步骤跳跃。 */
function updateGenerateProgress(content: string): void {
  if (!generateProgress.value) return
  generateProgress.value.currentText = content
  let matched = -1
  for (const m of STEP_MATCHERS) {
    if (m.re.test(content)) { matched = m.idx; break }
  }
  if (matched >= 0) {
    // 单调推进：只前进不后退，避免 delta 中关键词反复导致步骤跳跃
    const currentActive = generateProgress.value.steps.findIndex(s => s.status === 'active')
    if (currentActive >= 0 && matched <= currentActive) return
    generateProgress.value.steps = STEP_LABELS.map((label, i) => ({
      label,
      status: i < matched ? 'done' as const : i === matched ? 'active' as const : 'pending' as const,
    }))
  }
  // 未匹配到关键词：保持当前步骤，仅更新文案
}

/** 首版生成收到 paragraph delta：段落计数 +1（「重写内容」步骤展示）。 */
function incGenerateParagraph(): void {
  if (generateProgress.value) generateProgress.value.paragraphCount++
}

/** 生成完成（done 事件）：清空进度 → LeftPanel 自动切到 PNG 预览。 */
function finishGenerateProgress(): void {
  generateProgress.value = null
}

/** 版本预览缓存：key=versionId。快速切换匹配 / 反复查看预览时避免反复 GET
 *  /resume-versions/{id}/preview，减少请求量、降低触发 429 限流的概率。
 *  带时间戳做 TTL 兜底，防止跨会话读到过期预览。 */
const PREVIEW_CACHE_TTL = 60_000 // 60s
const previewCache = ref<Record<string, { data: VersionPreviewData; ts: number }>>({})

/** 拉取指定版本的预览（PNG urls + 段落，无 text_blocks/regions，只读）。
 *  命中缓存且未过期时直接复用，避免同一版本在快速切换中被反复 GET。 */
export async function fetchVersionPreview(versionId: string): Promise<VersionPreviewData> {
  const now = Date.now()
  const hit = previewCache.value[versionId]
  if (hit && now - hit.ts < PREVIEW_CACHE_TTL) {
    return hit.data
  }
  const { data } = await axios.get<VersionPreviewData>(
    `${API_BASE}/resume-versions/${versionId}/preview`,
  )
  previewCache.value = { ...previewCache.value, [versionId]: { data, ts: now } }
  return data
}

/** 使某版本（或全部）的预览缓存失效——apply 后版本内容会变，需强制刷新。 */
function invalidatePreviewCache(versionId?: string): void {
  if (!versionId) {
    previewCache.value = {}
    return
  }
  const next = { ...previewCache.value }
  delete next[versionId]
  previewCache.value = next
}

function selectVersion(versionId: string | null): void {
  currentVersionId.value = versionId
}

/** 流式预览：添加一段 LLM 已完成的改写段落。
 *  同 paragraph_index 的段落会被替换（LLM 流式输出时可能先给部分再补全）。 */
function addStreamingParagraph(para: StreamingParagraph): void {
  const idx = streamingParagraphs.value.findIndex(
    (p) => p.paragraph_index === para.paragraph_index,
  )
  if (idx >= 0) {
    streamingParagraphs.value[idx] = para
  } else {
    streamingParagraphs.value.push(para)
  }
}

/** 清空流式预览段落（done 后切换到 PNG 预览时调用）。 */
function clearStreamingParagraphs(): void {
  streamingParagraphs.value = []
}

export function useResumeVersions() {
  return {
    currentVersionId,
    streamingParagraphs,
    generateProgress,
    startGenerateProgress,
    updateGenerateProgress,
    incGenerateParagraph,
    finishGenerateProgress,
    fetchVersionPreview,
    invalidatePreviewCache,
    selectVersion,
    addStreamingParagraph,
    clearStreamingParagraphs,
  }
}
