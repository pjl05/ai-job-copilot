/**
 * Rewrite types — AI 区域改写功能的前端类型定义
 *
 * 与后端 back/app/schemas/document.py 的 RewriteItem / RewriteResponse
 * 以及 back/app/llm/chains/region_rewriter.py 的 RewriteItem 保持一致。
 *
 * 数据流（对话式触发）：
 *   1. 用户在区域对话中聊修改类问题 → follow-up 返回 offer_modification=true
 *   2. 前端显示「帮你自动修改」按钮 → 用户点击
 *   3. POST /documents/{resume_id}/regions/{region_id}/generate-rewrite
 *      body: { chat_id } → 返回 RewriteResponse
 *   4. 弹出 RewriteCompareModal 模态 → 左右对比原文 vs 修改后
 *   5. 用户点击「采纳并应用」→ POST /documents/{resume_id}/regions/{region_id}/edit
 *      body: { format_mode: "preserve", rewrites: RewriteItem[], source: "ai" }
 *      → 返回刷新后的 DocumentDataResponse
 */

/** 单条段落改写建议（镜像后端 RewriteItem）。 */
export interface RewriteItem {
  /** 目标段落索引（必须属于当前 region 的 paragraph_indices） */
  paragraph_index: number
  /** 改写后的新文本；空字符串表示「合并到相邻段落」 */
  new_text: string
  /** 改写理由（一句话，用于预览卡片展示） */
  reason: string
}

/** 一个完整改写版本（镜像后端 RewriteVariant）。 */
export interface RewriteVariant {
  /** 稳定标识，前端用它记选中态，如 "quantified" */
  key: string
  /** 中文短标签，如 "量化强化版" */
  label: string
  /** 一句话说明该版本侧重，如 "突出数据成果与业务价值" */
  description: string
  /** 该版本的完整段落改写列表 */
  rewrites: RewriteItem[]
}

/** /generate-rewrite 响应体（镜像后端 RewriteResponse）。 */
export interface RewriteResponse {
  /** 一句话总结改了什么 */
  summary: string
  /** 默认推荐版本的改写列表（= variants[0].rewrites），向后兼容 */
  rewrites: RewriteItem[]
  /** 多版本改写供用户对比选择，可能为空（LLM 全失败回退到单版本） */
  variants: RewriteVariant[]
}

/** /generate-rewrite 请求体（镜像后端 GenerateRewriteRequest）。 */
export interface GenerateRewriteRequest {
  /** 当前区域对话 id —— 后端用它拉取聊天历史 + region snapshot */
  chat_id: string
}

/** /generate-variant 请求体（镜像后端 GenerateVariantRequest）。 */
export interface GenerateVariantRequest {
  /** 当前区域对话 id */
  chat_id: string
  /** 要生成的版本策略 key：quantified | impact | concise */
  variant_key: string
}

/** 一条历史改写记录（镜像后端 RewriteHistoryItem）。 */
export interface RewriteHistoryItem {
  /** 唯一标识，前端用它选中 */
  id: string
  /** ISO 时间字符串 */
  created_at: string
  /** 改写概要 */
  summary: string
  /** 版本策略 key */
  variant_key: string
  /** 版本中文标签 */
  variant_label: string
  /** 完整改写列表（用户选中后可直接应用） */
  rewrites: RewriteItem[]
}

/** /rewrite-history 响应体（镜像后端 RewriteHistoryResponse）。 */
export interface RewriteHistoryResponse {
  items: RewriteHistoryItem[]
}

/** /edit 请求体（preserve 模式）—— 复用现有 /edit 端点，只是切换 format_mode。 */
export interface ApplyRewriteEditRequest {
  /** "preserve" —— 走 PythonDocxEditor.apply_rewrite 路径 */
  format_mode: 'preserve'
  /** 选中的改写建议（用户可逐条勾选） */
  rewrites: RewriteItem[]
  /** 来源标记，用于可观测性 */
  source: 'ai'
}

// ============================================================
// Follow-up response (对话式修改触发)
// ============================================================

/**
 * follow-up 端点返回的增强 schema（镜像后端 FollowUpsResponse）。
 *
 * 当 offer_modification=true 时，前端在 follow-up 问题区显示「帮你自动修改」
 * 按钮，用户点击后触发 generate-rewrite → 对比模态流程。
 *
 * 后端兼容：旧格式（纯数组）会被 parseFollowUpResponse 包装成
 * { questions: [...], offer_modification: false }。
 */
export interface FollowUpResponse {
  /** 轮询状态：ready = 已生成，pending = 仍在生成中 */
  status: 'ready' | 'pending'
  /** 推荐的后续问题列表（原 follow_ups 字段） */
  follow_ups: string[]
  /** 是否提议用户自动修改简历（region chat only） */
  offer_modification: boolean
  /** 修改概要（offer_modification=true 时有值，用于按钮 tooltip） */
  modification_summary: string
}

/**
 * 兼容旧格式：后端可能返回纯数组（section chat）或新对象（region chat）。
 * 统一包装成 FollowUpResponse。
 */
export function parseFollowUpResponse(data: unknown): FollowUpResponse {
  if (Array.isArray(data)) {
    // Old format: bare array of questions
    return {
      status: 'ready',
      follow_ups: data,
      offer_modification: false,
      modification_summary: '',
    }
  }
  if (data && typeof data === 'object') {
    const d = data as Record<string, unknown>
    return {
      status: (d.status as 'ready' | 'pending') || 'ready',
      follow_ups: Array.isArray(d.follow_ups) ? (d.follow_ups as string[]) : [],
      offer_modification: Boolean(d.offer_modification),
      modification_summary: String(d.modification_summary || ''),
    }
  }
  return {
    status: 'pending',
    follow_ups: [],
    offer_modification: false,
    modification_summary: '',
  }
}
