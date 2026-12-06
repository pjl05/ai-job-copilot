import { getCustomLLMHeaders } from '@/stores/llmConfig'

/**
 * SSE streaming utility — parses Server-Sent Events from a fetch
 * ReadableStream and dispatches typed callbacks.
 *
 * Used by resume-analysis chats and the job-matching generation pipeline
 * to stream AI responses token-by-token instead of waiting for the full text.
 */

export interface SSEMetaEvent {
  /** 普通对话流：后端持久化的 user message id */
  user_message_id?: string
  /** 岗位匹配阶段流：当前 phase（ANALYZE/RESUME_GENERATE/GUIDE_GENERATE/CHAT_OPEN） */
  phase?: string
  /** GUIDE_GENERATE 阶段：后端预创建的 InterviewGuide id（用于失败重试） */
  guide_id?: string
}

/** 进度文本 delta：后端 ``_sse("delta", {"content": "..."})`` */
export interface SSEProgressDelta {
  /** 判别字段：进度 delta 无 type（undefined），与段落 delta 区分。 */
  type?: undefined
  content: string
}

/** 段落 delta：RESUME_GENERATE 阶段 LLM 流式输出中已完成的段落。
 *  后端 ``_sse("delta", {"type": "paragraph", "paragraph_index": 0, "new_text": "..."})``。
 *  前端 onDelta 收到后调用 addStreamingParagraph → 左侧预览区打字机渲染。 */
export interface SSEParagraphDelta {
  type: 'paragraph'
  paragraph_index: number
  new_text: string
  /** 判别字段：段落 delta 无 content（undefined），与进度 delta 区分。 */
  content?: undefined
}

/** delta 事件联合类型：进度文本 或 段落。
 *  onDelta 回调用 ``data.type === 'paragraph'`` 区分两种 delta。
 *  两个成员互补声明 ``type?`` / ``content?`` 判别字段，使联合类型上
 *  ``data.type``（``'paragraph' | undefined``）与 ``data.content``
 *  （``string | undefined``）均可直接访问，便于类型收窄与防御性 guard。 */
export type SSEDeltaEvent = SSEProgressDelta | SSEParagraphDelta

export interface SSEDoneEvent {
  /** 普通对话流：后端持久化的 AI message id + 完整内容 */
  ai_message_id?: string
  content?: string
  /** 岗位匹配阶段流：完成后的 phase（前端据此自动衔接下一阶段） */
  phase?: string
  /** RESUME_GENERATE 阶段：刚创建的 ResumeVersion id（前端据此渲染卡片） */
  version_id?: string
  /** GUIDE_GENERATE 阶段：刚完成的 InterviewGuide id（前端据此渲染卡片 + 导出） */
  guide_id?: string
  /** 方式A from-screenshots 流：刚创建 PENDING 的 ApplicationPack id（前端据此
   *  渲染 PACK_SUPPLEMENT_CARD 卡片）。方式B auto-generate 流同样下发。
   *  注意：interview-guide/stream 首版已不再内联生成网申包（2026-08-17 改造），
   *  该流 done 事件不含 pack_id，由后续 auto-generate/from-screenshots 流下发。 */
  pack_id?: string | null
  /** P2：RESUME_GENERATE 阶段 done 事件透传的分部分对比数据，
   *  供 ResumeVersionCard 首屏渲染（避免二次请求 preview 接口）。
   *  结构与 SectionComparison[] 对齐。 */
  section_comparisons?: unknown
  /** 1 页约束压缩管线产物：压缩命中阶段（用于卡片角标）。 */
  compression_status?: string
  /** 1 页约束压缩管线产物：压缩后最终页数（用于「仍 N 页」提示）。 */
  final_page_count?: number
  /** 1 页约束压缩管线产物：供三层溯源 modal 中栏按段索引 KB 项。
   *  结构由 store 层 KnowledgeItem[] 定义，这里保持宽松类型以避免循环依赖。 */
  knowledge_items?: unknown
}

export interface SSEErrorEvent {
  message: string
  /** 后端业务错误码（如 'trial_quota_exceeded' / 'trial_modify_blocked'）。
   *  前端据此决定是弹 TrialQuotaModal 还是按普通错误处理。 */
  code?: string
}

/** 岗位网申包生成生命周期事件（interview-guide/stream 内联生成时下发）。
 *  网申包卡片化：与 GUIDE_CARD 同构，每次生成都追加新卡片。
 *  - generating：面试指南已生成，开始生成网申包（pack_id + version_label 可用，
 *    前端据此创建 streaming 卡片）
 *  - done：网申包生成完成（pack_id 可用，前端 finalize 卡片）
 *  - failed：网申包生成失败（可重新生成） */
export interface SSEAppackEvent {
  status: 'generating' | 'done' | 'failed'
  pack_id?: string
  version_label?: string
  message?: string
  phase?: string
}

/** PACK_METHOD_CHOICE 事件：面试指南 DONE 后下发，提示用户选择方式A/B。
 *  phase 停在 APPLICATION_PACK_GENERATE；前端据此渲染 PackMethodChoiceCard 卡片。 */
export interface SSEAppackMethodChoiceEvent {
  phase?: string
}

/** OCR 开始事件（方式A from-screenshots 流期间下发）。
 *  pack_id + total 可用，前端据此创建 PACK_SUPPLEMENT_CARD 卡片（streaming 态）。 */
export interface SSEOcrStartEvent {
  pack_id?: string
  version_label?: string
  /** 上传的截图总数 */
  total?: number
  phase?: string
}

/** 方式A 待补充就绪事件：OCR + LLM + 合并完成，pack.status=PENDING_FILLING。
 *  前端据此渲染 PACK_SUPPLEMENT_CARD 卡片补充表单；用户补充后 PATCH /supplement。 */
export interface SSESupplementReadyEvent {
  pack_id?: string
  version_label?: string
  /** 缺失字段路径清单（如 "basic.phone"），前端高亮对应字段 */
  missing_fields?: string[]
  phase?: string
}

export interface SSECallbacks {
  onMeta?: (data: SSEMetaEvent) => void
  onDelta?: (data: SSEDeltaEvent) => void
  onDone?: (data: SSEDoneEvent) => void
  onError?: (data: SSEErrorEvent) => void
  /** 岗位网申包生成事件（interview-guide/stream 内联生成期间）。 */
  onAppack?: (data: SSEAppackEvent) => void
  /** PACK_METHOD_CHOICE 事件：面试指南 DONE 后下发。 */
  onAppackMethodChoice?: (data: SSEAppackMethodChoiceEvent) => void
  /** OCR 开始事件（方式A from-screenshots 流期间）。 */
  onOcrStart?: (data: SSEOcrStartEvent) => void
  /** 方式A 待补充就绪事件（pack.status=PENDING_FILLING）。 */
  onSupplementReady?: (data: SSESupplementReadyEvent) => void
}

/**
 * Send a POST request and stream the SSE response.
 *
 * @param url     Target endpoint (e.g. `/api/v1/chats/{id}/messages/stream`)
 * @param body    JSON body (request payload)
 * @param signal  AbortSignal — aborting cancels the stream
 * @param callbacks  Event handlers for each SSE event type
 *
 * Resolves when the stream ends normally (``done`` event) or errors.
 * If aborted via signal, the promise rejects with an AbortError.
 */
export async function streamSSE(
  url: string,
  body: Record<string, unknown>,
  signal: AbortSignal,
  callbacks: SSECallbacks,
): Promise<void> {
  const token = localStorage.getItem('token')
  const llmHeaders = getCustomLLMHeaders()
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...llmHeaders,
    },
    body: JSON.stringify(body),
    signal,
  })

  if (!response.ok) {
    // 后端业务错误（如体验模式额度用尽）返回 {code, message} JSON。
    // 解析出 message 抛给调用方，避免把整段 JSON 展示给用户。
    const text = await response.text().catch(() => '')
    let message = text || response.statusText
    try {
      const data = JSON.parse(text)
      if (data && typeof data === 'object' && data.message) {
        message = data.message
      }
    } catch {
      // 非 JSON body，直接使用原始文本。
    }
    throw new Error(message)
  }

  const reader = response.body?.getReader()
  if (!reader) {
    throw new Error('ReadableStream not supported in this browser')
  }

  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })

      // SSE events are separated by a blank line (\n\n).
      // Parse all complete events from the buffer.
      let separatorIndex: number
      while ((separatorIndex = buffer.indexOf('\n\n')) !== -1) {
        const rawEvent = buffer.slice(0, separatorIndex)
        buffer = buffer.slice(separatorIndex + 2)

        const parsed = parseSSEEvent(rawEvent)
        if (!parsed) continue

        switch (parsed.event) {
          case 'meta':
            callbacks.onMeta?.(parsed.data as unknown as SSEMetaEvent)
            break
          case 'delta':
            callbacks.onDelta?.(parsed.data as unknown as SSEDeltaEvent)
            break
          case 'done':
            callbacks.onDone?.(parsed.data as unknown as SSEDoneEvent)
            break
          case 'error': {
            const errData = parsed.data as unknown as SSEErrorEvent
            // 体验模式错误自动弹全局 TrialQuotaModal（与 axios 拦截器行为一致）。
            if (
              errData.code === 'trial_quota_exceeded' ||
              errData.code === 'trial_modify_blocked'
            ) {
              try {
                // 顶层 import 安全：pinia 在 main.ts 中先于 router 装载。
                const { useTrialQuotaStore } = await import(
                  '@/stores/trialQuota'
                )
                useTrialQuotaStore().trigger(errData.code, errData.message)
              } catch {
                // 兜底：Store 不可用时仍走 onError 通道
              }
            }
            callbacks.onError?.(errData)
            break
          }
          case 'appack_generating':
          case 'appack_done':
          case 'appack_failed':
            callbacks.onAppack?.({
              status:
                parsed.event === 'appack_done'
                  ? 'done'
                  : parsed.event === 'appack_failed'
                    ? 'failed'
                    : 'generating',
              ...(parsed.data as Record<string, unknown>),
            } as SSEAppackEvent)
            break
          case 'appack_method_choice':
            callbacks.onAppackMethodChoice?.(
              parsed.data as unknown as SSEAppackMethodChoiceEvent,
            )
            break
          case 'ocr_start':
            callbacks.onOcrStart?.(parsed.data as unknown as SSEOcrStartEvent)
            break
          case 'supplement_ready':
            callbacks.onSupplementReady?.(
              parsed.data as unknown as SSESupplementReadyEvent,
            )
            break
        }
      }
    }
  } finally {
    reader.releaseLock()
  }
}

/**
 * Parse a single SSE event block (text between \n\n separators).
 *
 * SSE format:
 *   event: <type>\n
 *   data: <json>\n
 */
function parseSSEEvent(
  raw: string,
): { event: string; data: Record<string, unknown> } | null {
  let event = 'message'
  let dataStr = ''

  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataStr += line.slice(5).trim()
    }
  }

  if (!dataStr) return null

  try {
    return { event, data: JSON.parse(dataStr) }
  } catch {
    return null
  }
}
