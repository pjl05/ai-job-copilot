/**
 * Document preview types (v3 方案一).
 *
 * Mirrors `back/app/schemas/document.py`. The left panel fetches a
 * `DocumentData` and renders PNG pages + a transparent coordinate overlay
 * built from `text_blocks`.
 */

/** One python-docx paragraph — the frontend groups these into sections. */
export interface ParagraphItem {
  index: number
  text: string
  /** Light structural hint from the paragraph style: "" / "# " / "## " / "### " */
  style_hint: string
  bold: boolean
  /** Font size in points (pt); null when the run doesn't specify one. */
  font_size: number | null
}

/** One PyMuPDF text block with pixel coordinates for the overlay layer. */
export interface TextBlockItem {
  index: number
  page: number
  x0: number
  y0: number
  x1: number
  y1: number
  text: string
  /** Paragraph this block was fuzzy-matched to; null when no match found. */
  paragraph_index: number | null
}

export type DocumentStatus = 'RENDERING' | 'READY' | 'FAILED'

/** Full render result returned by POST /documents/{resume_id}/render and
 *  GET /documents/{resume_id}. */
export interface DocumentData {
  id: string
  resume_id: string
  status: DocumentStatus
  page_count: number
  page_width: number
  page_height: number
  /** Public OSS URLs of each PNG page, in page order. */
  preview_urls: string[]
  paragraphs: ParagraphItem[]
  text_blocks: TextBlockItem[]
  /** User-drawn selection regions; null when the user hasn't boxed any yet. */
  regions: ResumeRegion[] | null
  error_message: string | null
  created_at: string
  updated_at: string
}

/**
 * User-selectable region categories (区域框选方案 §三.3). Standardized so
 * the later edit-backfill phase can pick a rewrite prompt per type.
 */
export type RegionType =
  | 'personal'
  | 'education'
  | 'work'
  | 'project'
  | 'skills'
  | 'awards'
  | 'summary'
  | 'other'

/** 中文显示名 + 颜色，供区域渲染与类型选择浮层复用。 */
export interface RegionTypeMeta {
  type: RegionType
  label: string
  color: string
}

/** 预设区域类型表（类型 → 中文标签 + 描边色）。 */
export const REGION_TYPES: RegionTypeMeta[] = [
  { type: 'personal', label: '个人信息', color: '#2563eb' },
  { type: 'education', label: '教育背景', color: '#0891b2' },
  { type: 'work', label: '工作经历', color: '#16a34a' },
  { type: 'project', label: '项目经历', color: '#ea580c' },
  { type: 'skills', label: '专业技能', color: '#9333ea' },
  { type: 'awards', label: '获奖荣誉', color: '#ca8a04' },
  { type: 'summary', label: '自我评价', color: '#db2777' },
  { type: 'other', label: '其他', color: '#6b7280' },
]

/**
 * One user-drawn selection rectangle on a preview page (区域框选方案 §5.2).
 * Coordinates are in PNG pixel space; the frontend applies its CSS-display
 * scale to render. `paragraph_indices` is computed from the blocks the
 * rectangle covers and is the binding the edit-backfill phase will use.
 */
export interface ResumeRegion {
  id: string
  type: RegionType
  type_label: string
  page: number
  x0: number
  y0: number
  x1: number
  y1: number
  paragraph_indices: number[]
  /**
   * 软删除时间戳（ISO 字符串）。非空表示区域已被用户归档，绑定到该 region 的
   * 聊天进入只读态。仅由前端 archive 路径写入，hard delete（regions_json 移除条目）
   * 不写此字段。见区域列表与AI对话 §三.5 / §七。
   */
  deleted_at: string | null
}
