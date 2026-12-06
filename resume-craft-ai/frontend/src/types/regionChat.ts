/**
 * Region chat types — region-based AI chat UI bindings (区域列表与AI对话 §6)
 *
 * Mirrors the ChatRead / ChatMessageRead schemas from the backend with
 * region-specific fields added. The store (`stores/regionChat.ts`)
 * derives UI-friendly shapes (grouped lists, archive badges) from these.
 */
import type { ResumeRegion, TextBlockItem, ParagraphItem } from './document'

/** Wire-format ChatRead for region chats (region_id 非空). */
export interface RegionChatRead {
  id: string
  /** section_id 始终为 null for region chats. */
  section_id: string | null
  region_id: string
  region_type: string
  region_type_label: string
  /** 非空 = 已归档（只读历史） */
  region_archived_at: string | null
  /** 新数据非空 = 关联的简历 id；旧数据为 NULL。用于按简历过滤 orphaned chats。 */
  resume_id: string | null
  /** 历史兼容字段；新分析对话统一按独立 resume_id 关联。 */
  resume_version_id: string | null
  title: string
  created_at: string
  updated_at: string
}

export interface RegionChatMessageRead {
  id: string
  chat_id: string
  role: 'user' | 'assistant'
  content: string
  focused_point_id: string | null
  created_at: string
}

/** UI-level message with streaming/retry UI state (mirrors SectionChatPanel). */
export interface RegionLocalMessage extends RegionChatMessageRead {
  status?: 'sending' | 'failed' | 'streaming'
  wasStreamed?: boolean
  thinkingExpanded?: boolean
  streamStartedAt?: number
}

/**
 * Payload POSTed to /chats/by-region when binding a chat to a brand-new region.
 *
 * The two large fields (context_paragraph_text, global_regions) are
 * server-stored alongside the rectangle snapshot so the LLM can reproduce
 * its context on every subsequent message without re-asking the frontend.
 */
export interface RegionChatCreatePayload {
  region_id: string
  region_type: string
  region_type_label: string
  /** 该 region 所属的简历 id。写入 Chat.resume_id 用于后端按简历过滤；
   *  同时兼容旧后端（会忽略该字段）。 */
  resume_id: string
  /** 历史后端兼容字段；新请求不再传入。 */
  resume_version_id?: string | null
  region_snapshot: {
    page: number
    x0: number
    y0: number
    x1: number
    y1: number
    paragraph_indices: number[]
    /** 已绑定的段落拼成的纯文本（LLM 用） */
    context_paragraph_text: string
    /** 简历全局区域列表的紧凑摘要（LLM 用，避免重复） */
    global_regions: Array<{
      type: string
      type_label: string
      page: number
      paragraph_indices: number[]
    }>
  }
}

/**
 * 行项状态（RegionListPanel 渲染时用）。
 *
 * - source: 'active' = 当前 Document.regions_json 里的实时区域
 *           'archived-active' = Document.regions_json 里但 chat.region_archived_at 非空
 *           'orphaned' = chat.region_id 没出现在当前任何 Document.regions_json
 *
 * isReadOnly 与 source 联动：archived-active 与 orphaned 均为只读。
 */
export type RegionRowSource = 'active' | 'archived-active' | 'orphaned'

export interface RegionListRow {
  /** RegionListPanel 行项的主键：active 用 ResumeRegion.id（region_id 也是它）；
   *  orphaned 用 chat.id（因为没有匹配 region） */
  key: string
  source: RegionRowSource
  /** RegionListPanel 渲染所需展示字段——archived/orphaned 仍可显示 label/pg/cnt。 */
  region_id: string | null
  chat_id: string | null
  type: string
  type_label: string
  page: number
  paragraph_count: number
  /** 原始 ResumeRegion 引用（如有）。 */
  region?: ResumeRegion | null
  /** RegionChatRead（如有）。 */
  chat?: RegionChatRead | null
  /** 软删除时间（如有）。 */
  archived_at?: string | null
  /** 更新时间（用于排序和孤立条目展示）。 */
  updated_at?: string | null
  isReadOnly: boolean
}

/** Utility：构建 LLM context_paragraph_text —— 从 paragraphs × indices 拼接。 */
export function buildContextParagraphText(
  indices: number[],
  paragraphs: ParagraphItem[],
): string {
  const byIdx = new Map(paragraphs.map((p) => [p.index, p.text]))
  const lines: string[] = []
  for (const idx of indices) {
    const t = byIdx.get(idx)
    if (t && t.trim()) lines.push(`[段落 ${idx}] ${t.trim()}`)
  }
  return lines.join('\n')
}

/**
 * Utility：拼接区域段落原文（无 LLM 标记）—— 给「编辑区域内容」入口预填。
 *
 * 与 ``buildContextParagraphText`` 的区别：不添加 ``[段落 N]`` 前缀。
 * 那个前缀是给 LLM 喂 context 用的（让模型知道哪段是哪段），但用作编辑框
 * 预填内容时会污染 docx —— 用户保存后 ``[段落 N]`` 字样会被原样写进 docx，
 * 在简历预览里显示出来（用户反馈的 bug）。
 *
 * 同时为防御性兜底：如果传入的段落文本本身就以 ``[段落 N]`` 开头（可能来自
 * 之前已污染的 docx），剥掉前缀后再拼接。
 */
export function buildPlainRegionText(
  indices: number[],
  paragraphs: ParagraphItem[],
): string {
  const byIdx = new Map(paragraphs.map((p) => [p.index, p.text]))
  const lines: string[] = []
  // Match "[段落 N]" or "段落 N:" etc. at the START of a paragraph text.
  // Same variants as backend _STRIP_PARA_PREFIX in docx_editor.py — keep in sync.
  const paraPrefixRe = /^\s*(?:\[段落\s*\d+\]|【段落\s*\d+】|段落\s*\d+|<p\s*\d+>|\[p\s*\d+\])[)）:：>\s]*/
  for (const idx of indices) {
    const raw = byIdx.get(idx)
    if (!raw || !raw.trim()) continue
    const cleaned = raw.replace(paraPrefixRe, '').trim()
    if (cleaned) lines.push(cleaned)
  }
  return lines.join('\n')
}

/** Utility：构建 global_regions（区域摘要）给 LLM 作为全局上下文。 */
export function buildGlobalRegions(regions: ResumeRegion[]): RegionChatCreatePayload['region_snapshot']['global_regions'] {
  return regions.map((r) => ({
    type: r.type,
    type_label: r.type_label,
    page: r.page,
    paragraph_indices: r.paragraph_indices,
  }))
}
