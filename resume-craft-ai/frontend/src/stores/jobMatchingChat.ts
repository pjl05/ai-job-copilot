/**
 * JobMatching 流水线消息 store。
 *
 * 只负责读取和维护匹配分析、适配简历、面试指南、网申包等阶段消息；
 * 岗位匹配右栏不再提供自由对话或生成后的迭代修改。
 */
import { acceptHMRUpdate, defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'
import { streamSSE } from '@/utils/sse'
import { useResumeVersions } from '@/composables/useResumeVersions'
import { useResumeStore, type ResumeRecord } from '@/stores/resume'

/** 消息渲染类型（与后端 JobMatchingChatMessageKind 对齐）。
 *  前端按 kind 分发到不同渲染组件：
 *  - ANALYSIS：ANALYZE 阶段流式整体分析（markdown）
 *  - RESUME_CARD：RESUME_GENERATE 阶段生成的简历版本卡片
 *  - GUIDE_CARD：GUIDE_GENERATE 阶段生成的面试指南卡片
 *  - APP_PACK_CARD：岗位网申包卡片（关联 application_pack_id），与 GUIDE_CARD
 *    同构，每次生成都追加新卡片，历史可追溯
 *  - PACK_METHOD_CHOICE / PACK_SUPPLEMENT_CARD：仅为旧流程历史兼容保留，
 *    新流程由简历完成后的“生成网申包”按钮直接触发自动生成
 *  - SYSTEM_NOTICE：阶段衔接的居中浅色提示条
 *
 * 旧 CHAT / SUPPLEMENT_* 值仅为后端历史数据兼容保留，结果区会过滤掉。 */
export type JobMatchingMessageKind =
  | 'CHAT'
  | 'ANALYSIS'
  | 'RESUME_CARD'
  | 'GUIDE_CARD'
  | 'APP_PACK_CARD'
  | 'PACK_METHOD_CHOICE'
  | 'PACK_SUPPLEMENT_CARD'
  | 'SYSTEM_NOTICE'
  | 'SUPPLEMENT_USER'
  | 'SUPPLEMENT_AI'

const PIPELINE_MESSAGE_KINDS = new Set<JobMatchingMessageKind>([
  'ANALYSIS',
  'RESUME_CARD',
  'GUIDE_CARD',
  'APP_PACK_CARD',
  'SYSTEM_NOTICE',
])

/** 岗位匹配 5 阶段（与后端 JobMatchingPhase 对齐）。 */
export type JobMatchingPhase =
  | 'ANALYZE'
  | 'RESUME_GENERATE'
  | 'GUIDE_GENERATE'
  | 'APPLICATION_PACK_GENERATE'
  | 'CHAT_OPEN'

export interface JobMatchingChatMessageRead {
  id: string
  job_matching_id: string
  role: 'user' | 'assistant'
  content: string
  /** 消息渲染类型；旧消息默认 CHAT。 */
  kind: JobMatchingMessageKind
  /** RESUME_CARD 关联的简历版本 id；其他 kind 为 null。 */
  resume_version_id: string | null
  /** GUIDE_CARD 关联的面试指南 id；其他 kind 为 null。 */
  interview_guide_id: string | null
  /** APP_PACK_CARD 关联的岗位网申包 id；其他 kind 为 null。 */
  application_pack_id: string | null
  created_at: string
}

/** P2：分部分对比的单条 item（与后端 _build_section_comparisons 输出对齐）。 */
export interface SectionComparisonItem {
  paragraph_index: number
  original_text: string
  new_text: string
  reason: string
  /** 匹配模式三层溯源：LLM 标注的 KB 引用索引（["KB-1", "KB-3"]）。
   *  ParagraphCompareModal 中栏据此索引到 knowledge_items 展示「该段引用了哪些 KB 项」。
   * 旧的局部改写数据可能不输出该字段，默认空数组兜底。 */
  knowledge_sources?: string[]
}

/** 三层溯源对比 modal 中栏展示的 KB 项（来自 ResumeVersion.parsed_json.knowledge_items）。 */
export interface KnowledgeItem {
  kb_id: string
  label: string
  content: string
  category: string
}

/** P2：分部分对比的一个 section 分组。 */
export interface SectionComparison {
  section_label: string
  section_type: string
  category: string
  items: SectionComparisonItem[]
}

/** RESUME_CARD 卡片视图状态（前端 store 持有，供 ResumeVersionCard 渲染）。 */
export interface ResumeVersionCardState {
  version_id: string
  /** LLM 生成的版本摘要（来自消息 content / done 事件）。 */
  summary: string
  /** 流式生成中的进度文本（delta 累积，完成前展示）。 */
  streaming_text: string
  /** 是否正在流式生成中。 */
  streaming: boolean
  /** 是否已应用（用户命名 + 应用后置 true）。 */
  applied: boolean
  /** 应用后的版本名（apply 接口返回）。 */
  version_name: string
  /** 应用中（apply 请求 in-flight）。 */
  applying: boolean
  /** 生成失败错误信息。 */
  error: string
  /** P2：分部分对比数据（done 事件透传 / preview 接口回填）。
   *  apply 后保留，让用户继续查看已应用版本的改动详情。 */
  section_comparisons: SectionComparison[]
  /** 匹配模式 1 页约束压缩管线产物：
   *  - "none"：未压缩（normal docx 即 ≤1 页 或 2 页容忍模式）
   *  - "density_compact" / "density_ultra"：排版压缩命中
   *  - "content_compacted"：内容精简命中
   *  - "downgraded_to_standard_template"：降级到标准模板（仍 >1 页）
   * 旧 ResumeVersion 无此字段时按 "none" 兜底。 */
  compression_status?: string
  /** 压缩后最终页数（-1 表示探测失败）。 */
  final_page_count?: number
  /** 三层溯源对比 modal 中栏所需的 KB 索引表（[KB-N] → label/content/category）。
   *  旧 ResumeVersion 无此字段时按空数组兜底，modal 中栏显示「无 KB 引用数据」。 */
  knowledge_items?: KnowledgeItem[]
}

/** GUIDE_CARD 卡片视图状态（前端 store 持有，供 MatchingInterviewGuideCard 渲染）。 */
export interface GuideCardState {
  guide_id: string
  /** 流式累积的指南 markdown。 */
  markdown: string
  /** 是否正在流式生成中。 */
  streaming: boolean
  /** 是否生成完成（可导出）。 */
  done: boolean
  /** 导出中（export 请求 in-flight）。 */
  exporting: boolean
  /** 生成失败错误信息。 */
  error: string
}

/** APP_PACK_CARD 卡片视图状态（前端 store 持有，供 ApplicationPackCard 渲染）。
 *  按 pack_id 索引（packCards），与 GuideCardState 同构。
 *  - SSE 期间：由 appack_generating / appack_done / appack_failed 事件驱动
 *  - reload 时：从 APP_PACK_CARD 消息重建（status 从消息内容推断）
 *  - 手动重生成：regeneratePack 推临时消息 + 轮询 pollPackStatus 更新 */
export interface PackCardState {
  pack_id: string
  /** generating：生成中（streaming 卡片）；done：已生成；failed：生成失败 */
  status: 'generating' | 'done' | 'failed'
  version_label: string
  error: string
}

/** PACK_METHOD_CHOICE 卡片视图状态（单数，最新选择卡片状态）。
 *  由 startInterviewGuideStream 的 done 事件（appack_method_choice）置 true；
 *  用户选择方式A/B 后置 chosen，卡片置灰；reload 时从 PACK_METHOD_CHOICE
 *  消息 + 阶段重建（若 phase 已推进到 CHAT_OPEN，说明已选择过）。 */
export interface PackMethodChoiceCardState {
  /** 是否展示选择卡片（interview-guide/stream 完成后置 true） */
  visible: boolean
  /** 用户是否已选择（'auto' / 'screenshots' / null） */
  chosen: 'auto' | 'screenshots' | null
}

/** PACK_SUPPLEMENT_CARD 卡片视图状态（按 pack_id 索引）。
 *  方式A OCR+LLM 识别后插入，status=PENDING_FILLING。用户在卡片填写
 *  缺失字段后确认 → PATCH /supplement → status=DONE。
 *  - SSE 期间：由 ocr_start（pending）+ supplement_ready（ready）+ appack_* 事件驱动
 *  - reload 时：从 PACK_SUPPLEMENT_CARD 消息重建（status 从消息内容推断） */
export interface PackSupplementCardState {
  pack_id: string
  /** pending：OCR 进行中；ready：识别完成待用户补充；done：用户补充完已确认；
   *  failed：生成失败 */
  status: 'pending' | 'ready' | 'done' | 'failed'
  version_label: string
  /** supplement_ready 事件透传的缺失字段路径清单（如 ["basic.phone"]） */
  missing_fields: string[]
  /** 上传的截图总数（ocr_start 事件透传） */
  total_screenshots: number
  /** 提交中（PATCH /supplement in-flight） */
  submitting: boolean
  error: string
}

/** APPLICATION_PACK_CARD 卡片视图状态（单数，最新包状态，用于阶段判断）。
 *  由 fetchLatestPack 在 reload 时从 /application-packs/latest 重建。
 *  packCards（按 pack_id 索引）用于消息流卡片渲染；packCard（单数）仅用于
 *  追踪最新包状态（如判断是否有进行中的后台生成任务）。 */
export interface ApplicationPackCardState {
  status: 'idle' | 'generating' | 'done' | 'failed'
  pack_id: string | null
  version_label: string
  error: string
}

export type LocalMessage = JobMatchingChatMessageRead & {
  status?: 'failed' | 'streaming'
  /** P4-5: marks messages whose content was streamed live — those
   * get a collapsible "思考过程" header above the final answer. */
  wasStreamed?: boolean
  /** P4-5: per-message UI state — which streamed messages have their
   * "思考过程" block expanded. */
  thinkingExpanded?: boolean
  /** P4-5: timestamp when streaming started, used to show "已思考 Ns". */
  streamStartedAt?: number
}

/** 阶段流结果（done 事件透传，MatchingPanel 据此衔接下一阶段）。 */
export interface PhaseStreamResult {
  ok: boolean
  phase?: string
  version_id?: string
  guide_id?: string
  /** 网申包 id（startAutoGeneratePack / startFromScreenshotsPack done 事件透传，
   *  供 MatchingPanel 衔接 APP_PACK_CARD / PACK_SUPPLEMENT_CARD 卡片渲染）。 */
  pack_id?: string | null
}

export const useJobMatchingChatStore = defineStore('jobMatchingChat', () => {
  const messages = ref<LocalMessage[]>([])
  const loadingHistory = ref(false)
  const error = ref<string>('')
  // V2 module 9 (refactor): the chat endpoint returns 404 both when
  // the JobMatching id doesn't exist and when it belongs to another
  // user (P0-2 posture). Surface this distinctly so the page can show
  // a "记录不存在或已删除" panel with a recovery action instead of a
  // generic "加载失败" toast.
  const notFound = ref(false)
  const currentJobMatchingId = ref<string>('')

  // ============================================================
  // 岗位匹配主流程状态：自动执行 ANALYZE → RESUME_GENERATE；应用匹配简历
  // 后停在 GUIDE_GENERATE（兼作“简历已就绪”兼容状态）。指南和网申包的
  // 生成状态分别由 guideCards / packCard 管理，不再依赖 phase 串行推进。
  // ============================================================
  const currentPhase = ref<JobMatchingPhase>('ANALYZE')
  /** 阶段流式中（analyze / resume-variant / guide / application pack）。 */
  const phaseStreaming = ref(false)
  /** RESUME_CARD 卡片状态，按 version_id 索引。
   *  历史加载时从 RESUME_CARD 消息重建；流式生成时实时更新 streaming_text。 */
  const versionCards = ref<Record<string, ResumeVersionCardState>>({})
  /** GUIDE_CARD 卡片状态，按 guide_id 索引。 */
  const guideCards = ref<Record<string, GuideCardState>>({})
  /** APP_PACK_CARD 卡片状态，按 pack_id 索引（消息流卡片渲染用）。
   *  SSE 期间由 appack 事件驱动；reload 时从 APP_PACK_CARD 消息重建。 */
  const packCards = ref<Record<string, PackCardState>>({})
  /** APPLICATION_PACK_CARD 最新包状态（单数，用于追踪后台生成任务）。
 *  interview-guide/stream 完成面试指南后内联生成网申包，由 appack 事件驱动；
 *  reload 时由 fetchLatestPack 从 /application-packs/latest 重建。
 *  2026-08-17 改造：interview-guide/stream 不再内联生成网申包，改为插入
 *  PACK_METHOD_CHOICE 卡片让用户点选方式A/B，故该状态仅在用户点选后由
 *  auto-generate / from-screenshots 流驱动。 */
  const packCard = ref<ApplicationPackCardState>({
    status: 'idle',
    pack_id: null,
    version_label: '',
    error: '',
  })
  /** PACK_METHOD_CHOICE 卡片状态（单数）：是否展示选择卡片 + 用户已选择方式。
   *  由 startInterviewGuideStream 的 appack_method_choice 事件置 visible=true；
   *  startAutoGeneratePack / startFromScreenshotsPack 调用时置 chosen；reload
   *  时从 PACK_METHOD_CHOICE 消息重建（若 phase=CHAT_OPEN 说明已选过 → chosen='auto'
   *  兜底，避免用户重复操作）。 */
  const methodChoiceCard = ref<PackMethodChoiceCardState>({
    visible: false,
    chosen: null,
  })
  /** PACK_SUPPLEMENT_CARD 卡片状态，按 pack_id 索引（方式A专用）。
   *  SSE 期间由 ocr_start（pending）+ supplement_ready（ready）+ appack_*
   *  事件驱动；reload 时从 PACK_SUPPLEMENT_CARD 消息重建。 */
  const supplementCards = ref<Record<string, PackSupplementCardState>>({})
  /** 当前已应用的简历版本 id（用于左侧预览区切换器高亮）。
   *  apply 成功后设置；历史加载时从最新 RESUME_CARD 且 applied 推断。 */
  const appliedVersionId = ref<string | null>(null)

  /** 阶段流（analyze/resume-variant/guide/application-pack）的 AbortController，
   *  stopPhaseStream / reset 时取消。 */
  let phaseAbortController: AbortController | null = null

  /** 历史消息缓存：key=jobMatchingId。快速切换匹配时避免反复 GET 历史消息，
   *  减少请求量、降低触发 429 限流的概率。带时间戳做 TTL 兜底，防止过期数据。
   *  阶段推进后由 invalidateHistoryCache 失效对应缓存。 */
  interface HistoryCacheEntry {
    messages: LocalMessage[]
    ts: number
  }
  const HISTORY_CACHE_TTL = 30_000 // 30s
  const historyCache = ref<Record<string, HistoryCacheEntry>>({})

  function invalidateHistoryCache(jobMatchingId?: string): void {
    if (!jobMatchingId) {
      historyCache.value = {}
      return
    }
    const next = { ...historyCache.value }
    delete next[jobMatchingId]
    historyCache.value = next
  }

  function reset() {
    cancelPackPoll()
    if (phaseAbortController) phaseAbortController.abort()
    phaseAbortController = null
    messages.value = []
    error.value = ''
    notFound.value = false
    currentJobMatchingId.value = ''
    currentPhase.value = 'ANALYZE'
    phaseStreaming.value = false
    versionCards.value = {}
    guideCards.value = {}
    packCards.value = {}
    packCard.value = { status: 'idle', pack_id: null, version_label: '', error: '' }
    methodChoiceCard.value = { visible: false, chosen: null }
    supplementCards.value = {}
    appliedVersionId.value = null
    // 注意：不在此清空 historyCache —— 保留跨切换缓存，减少重复 GET。
    // 仅在用户主动发送新消息 / 阶段推进产生新消息时，对对应 jm 失效。
  }

  /** 取消阶段流（analyze/resume-variant/guide）。保留已生成的部分内容。 */
  function stopPhaseStream() {
    if (phaseAbortController) {
      phaseAbortController.abort()
      phaseAbortController = null
    }
    phaseStreaming.value = false
  }

  /** 设置当前阶段（MatchingPanel 从 jm 元信息同步）。 */
  function setCurrentPhase(phase: JobMatchingPhase) {
    currentPhase.value = phase
  }

  async function fetchHistory(
    jobMatchingId: string,
    currentPhase?: JobMatchingPhase,
  ) {
    loadingHistory.value = true
    error.value = ''
    notFound.value = false
    try {
      // 缓存命中且未过期：直接复用已加载的历史消息，避免快速切换匹配时反复 GET。
      const entry = historyCache.value[jobMatchingId]
      const now = Date.now()
      if (entry && entry.messages.length > 0 && now - entry.ts < HISTORY_CACHE_TTL) {
        messages.value = entry.messages
        currentJobMatchingId.value = jobMatchingId
        if (currentPhase) setCurrentPhase(currentPhase)
        // 卡片状态已随首次加载重建并保存在 historyCache 之外（versionCards 等），
        // 但切换 jm 时 reset() 已清空卡片，这里需要从消息重建。
        rebuildCardsFromMessages(entry.messages, currentPhase)
        return
      }
      const { data } = await axios.get<JobMatchingChatMessageRead[]>(
        `/api/v1/job-matchings/${jobMatchingId}/messages`,
      )
      const raw = (Array.isArray(data) ? data : []).filter((message) =>
        PIPELINE_MESSAGE_KINDS.has(message.kind as JobMatchingMessageKind),
      )
      // 过滤旧自由对话消息后，按需重建流水线卡片状态。
      // 阶段消息（ANALYSIS/RESUME_CARD/GUIDE_CARD/SYSTEM_NOTICE）的渲染数据
      // 不存在 messages.content 里就是完整状态——RESUME_CARD/GUIDE_CARD 的
      // 流式 markdown / applied 标记等由 store 单独持有，消息只作为占位锚点。
      // P2：applied 由阶段推导——只有阶段已推进过 RESUME_GENERATE（即
      // GUIDE_GENERATE / CHAT_OPEN）才视为已应用。若仍停留在 RESUME_GENERATE，
      // 说明用户生成但未应用，卡片需保留"应用 / 换个版本"按钮可点。
      const phaseAdvanced =
        currentPhase === 'GUIDE_GENERATE' ||
        currentPhase === 'APPLICATION_PACK_GENERATE' ||
        currentPhase === 'CHAT_OPEN'
      if (currentPhase) setCurrentPhase(currentPhase)
      const cards: Record<string, ResumeVersionCardState> = {}
      const guides: Record<string, GuideCardState> = {}
      const packs: Record<string, PackCardState> = {}
      const supplements: Record<string, PackSupplementCardState> = {}
      /** PACK_METHOD_CHOICE 卡片是否要展示（看是否有该 kind 消息且 phase 还停在 APPLICATION_PACK_GENERATE） */
      let hasMethodChoice = false
      const resumeVersionIdsToBackfill: string[] = []
      const normalized: LocalMessage[] = raw.map((m) => {
        const kind = m.kind as JobMatchingMessageKind
        if (kind === 'RESUME_CARD' && m.resume_version_id) {
          cards[m.resume_version_id] = {
            version_id: m.resume_version_id,
            summary: m.content || '已生成新简历版本',
            streaming_text: '',
            streaming: false,
            // 阶段已推进 → 视为已应用（避免旧卡出现可用的 apply 按钮导致
            // apply 接口因 phase 不符报错）；阶段未推进 → 未应用，可继续操作
            applied: phaseAdvanced,
            version_name: '', // 版本名需要从 resume_versions 列表补全（切换器加载时）
            applying: false,
            error: '',
            section_comparisons: [], // P2：异步从 preview 接口回填
            // 压缩管线产物也通过 preview 接口异步回填；先初始化默认值，
            // 避免卡片渲染时 undefined 报错（feature 上线前生成的历史记录将
            // 保持 none / 0 / []，前端按既定默认渲染：无角标、无降级提示）。
            compression_status: 'none',
            final_page_count: 0,
            knowledge_items: [],
          }
          resumeVersionIdsToBackfill.push(m.resume_version_id)
        }
        if (kind === 'GUIDE_CARD' && m.interview_guide_id) {
          guides[m.interview_guide_id] = {
            guide_id: m.interview_guide_id,
            markdown: '', // 指南 markdown 需另外从 /interview-guides/{id} 拉
            streaming: false,
            done: true,
            exporting: false,
            error: '',
          }
        }
        // APP_PACK_CARD：从消息内容推断 status（含"生成失败"→failed，否则→done）
        if (kind === 'APP_PACK_CARD' && m.application_pack_id) {
          const isFailed = (m.content || '').includes('生成失败')
          packs[m.application_pack_id] = {
            pack_id: m.application_pack_id,
            status: isFailed ? 'failed' : 'done',
            version_label: '', // card 组件 mount 时 fetch pack 详情补充
            error: isFailed ? m.content : '',
          }
        }
        // PACK_METHOD_CHOICE：仅记录是否出现过；是否 visible 由 phase 决定
        // （若 phase=APPLICATION_PACK_GENERATE，则 visible=true；若 phase=CHAT_OPEN
        // 则 visible=false，卡片仅保留为历史置灰记录）
        if (kind === 'PACK_METHOD_CHOICE') {
          hasMethodChoice = true
        }
        // PACK_SUPPLEMENT_CARD：从消息内容推断 status（"待补充"→ready；"已生成"→done；
        // "生成失败"→failed），关联 application_pack_id 索引到 supplementCards
        // 注意：消息内容是「首版初次出现」时的快照（"待补充 N 项"），用户
        // 后续 PATCH /supplement 不会更新该消息原文，只会新增 APP_PACK_CARD
        // 消息。所以仅凭消息文本判断 status 不可靠 —— 必须 reload 后再异步
        // fetch 真实 pack.status 纠正（见 backfillSupplementCardStatus）。
        if (kind === 'PACK_SUPPLEMENT_CARD' && m.application_pack_id) {
          const content = m.content || ''
          const isFailed = content.includes('生成失败')
          const isDone = content.includes('已生成')
          supplements[m.application_pack_id] = {
            pack_id: m.application_pack_id,
            status: isFailed ? 'failed' : isDone ? 'done' : 'ready',
            version_label: '',
            missing_fields: [], // 历史消息无此信息，组件 mount 时 fetch 详情补全
            total_screenshots: 0,
            submitting: false,
            error: isFailed ? content : '',
          }
        }
        return { ...m, kind } as LocalMessage
      })
      messages.value = normalized
      versionCards.value = cards
      guideCards.value = guides
      packCards.value = packs
      supplementCards.value = supplements
      // 重建 methodChoiceCard：phase=APPLICATION_PACK_GENERATE 时 visible=true
      // （用户尚未选择）；phase 已推进到 CHAT_OPEN 时 visible=false（已选过）。
      // chosen：phase=CHAT_OPEN 兜底为 'auto'（无法精确判断，仅标记"已选过"）。
      if (hasMethodChoice) {
        const alreadyChosen = currentPhase === 'CHAT_OPEN'
        methodChoiceCard.value = {
          visible: !alreadyChosen,
          chosen: alreadyChosen ? 'auto' : null,
        }
      } else {
        methodChoiceCard.value = { visible: false, chosen: null }
      }
      // 已应用版本 = 最后一个 RESUME_CARD（apply 后才持久化，时序上最后一个是当前应用版）
      const lastResumeCard = [...normalized]
        .reverse()
        .find((m) => m.kind === 'RESUME_CARD' && m.resume_version_id)
      appliedVersionId.value = lastResumeCard?.resume_version_id ?? null
      currentJobMatchingId.value = jobMatchingId
      // P2：异步回填每个 RESUME_CARD 的 section_comparisons + version_name，
      // 走 preview 接口（done 事件只在生成时下发，历史消息需补全）。fire-and-forget。
      for (const vid of resumeVersionIdsToBackfill) {
        void backfillVersionPreview(vid)
      }
      // 简历已就绪后可能已有用户按需生成的网申包。从 /latest 拉一次
      // 重建 packCard，避免 reload 后丢失网申包状态（404 = 尚未生成，保持 idle）。
      if (
        currentPhase === 'GUIDE_GENERATE' ||
        currentPhase === 'CHAT_OPEN' ||
        currentPhase === 'APPLICATION_PACK_GENERATE'
      ) {
        void fetchLatestPack(jobMatchingId)
      }
      // 缓存归一化后的历史消息（含 kind 与卡片占位），供后续切换复用。
      historyCache.value = {
        ...historyCache.value,
        [jobMatchingId]: { messages: normalized, ts: Date.now() },
      }
      // 2026-08-18：异步回填每个 PACK_SUPPLEMENT_CARD 真实 status（仅凭消息
      // 内容会停留在 ready，需从 /application-packs/{id} 拉真实状态纠正）。
      for (const packId of Object.keys(supplements)) {
        void backfillSupplementCardStatus(packId)
      }
    } catch (e: unknown) {
      if (isNotFoundError(e)) {
        notFound.value = true
        error.value = '记录不存在或已被删除'
      } else {
        error.value = extractMessage(e, '加载历史消息失败')
      }
    } finally {
      loadingHistory.value = false
    }
  }

  /** 从缓存/已加载的消息重建卡片状态（RESUME_CARD/GUIDE_CARD/APP_PACK_CARD +
   *  appliedVersionId）。切换匹配时 reset() 会清空卡片，命中历史缓存后需重建。
   *  与 fetchHistory 首次加载的映射逻辑保持一致。 */
  function rebuildCardsFromMessages(
    list: LocalMessage[],
    currentPhase?: JobMatchingPhase,
  ): void {
    const phaseAdvanced =
      currentPhase === 'GUIDE_GENERATE' ||
      currentPhase === 'APPLICATION_PACK_GENERATE' ||
      currentPhase === 'CHAT_OPEN'
    const cards: Record<string, ResumeVersionCardState> = {}
    const guides: Record<string, GuideCardState> = {}
    const packs: Record<string, PackCardState> = {}
    const supplements: Record<string, PackSupplementCardState> = {}
    let hasMethodChoice = false
    for (const m of list) {
      const kind = m.kind
      if (kind === 'RESUME_CARD' && m.resume_version_id) {
        cards[m.resume_version_id] = {
          version_id: m.resume_version_id,
          summary: m.content || '已生成新简历版本',
          streaming_text: '',
          streaming: false,
          applied: phaseAdvanced,
          version_name: '',
          applying: false,
          error: '',
          section_comparisons: [],
          // 压缩管线产物先初始化默认值，待 backfillVersionPreview 异步回填。
          compression_status: 'none',
          final_page_count: 0,
          knowledge_items: [],
        }
      }
      if (kind === 'GUIDE_CARD' && m.interview_guide_id) {
        guides[m.interview_guide_id] = {
          guide_id: m.interview_guide_id,
          markdown: '',
          streaming: false,
          done: true,
          exporting: false,
          error: '',
        }
      }
      if (kind === 'APP_PACK_CARD' && m.application_pack_id) {
        const isFailed = (m.content || '').includes('生成失败')
        packs[m.application_pack_id] = {
          pack_id: m.application_pack_id,
          status: isFailed ? 'failed' : 'done',
          version_label: '',
          error: isFailed ? m.content : '',
        }
      }
      if (kind === 'PACK_METHOD_CHOICE') {
        hasMethodChoice = true
      }
      if (kind === 'PACK_SUPPLEMENT_CARD' && m.application_pack_id) {
        const content = m.content || ''
        const isFailed = content.includes('生成失败')
        const isDone = content.includes('已生成')
        supplements[m.application_pack_id] = {
          pack_id: m.application_pack_id,
          status: isFailed ? 'failed' : isDone ? 'done' : 'ready',
          version_label: '',
          missing_fields: [],
          total_screenshots: 0,
          submitting: false,
          error: isFailed ? content : '',
        }
      }
    }
    versionCards.value = cards
    guideCards.value = guides
    packCards.value = packs
    supplementCards.value = supplements
    if (hasMethodChoice) {
      const alreadyChosen = currentPhase === 'CHAT_OPEN'
      methodChoiceCard.value = {
        visible: !alreadyChosen,
        chosen: alreadyChosen ? 'auto' : null,
      }
    } else {
      methodChoiceCard.value = { visible: false, chosen: null }
    }
    const lastResumeCard = [...list]
      .reverse()
      .find((m) => m.kind === 'RESUME_CARD' && m.resume_version_id)
    appliedVersionId.value = lastResumeCard?.resume_version_id ?? null
    // 2026-08-18：异步回填 supplementCards 真实 status（同 fetchHistory）
    for (const packId of Object.keys(supplements)) {
      void backfillSupplementCardStatus(packId)
    }
  }

  /** P2：异步回填某个 ResumeVersion 的 section_comparisons + version_name
   *  + 压缩管线产物（compression_status / final_page_count / knowledge_items）。
   *  历史消息重渲染时调 preview 接口（done 事件只在生成时下发，历史需补全）。
   *  fire-and-forget：失败静默（卡片仍能用 summary 占位渲染）。 */
  async function backfillVersionPreview(versionId: string): Promise<void> {
    if (!versionId) return
    try {
      const { data } = await axios.get<{
        version_name: string
        section_comparisons: SectionComparison[]
        compression_status?: string
        final_page_count?: number
        knowledge_items?: KnowledgeItem[]
      }>(`/api/v1/resume-versions/${versionId}/preview`)
      const card = versionCards.value[versionId]
      if (!card) return // 卡片已被 reset 清空
      versionCards.value = {
        ...versionCards.value,
        [versionId]: {
          ...card,
          version_name: data.version_name || card.version_name,
          section_comparisons:
            (data.section_comparisons as SectionComparison[]) || [],
          // 压缩管线产物回填（preview 接口在 get_version_preview 中从 parsed_json 读取）：
          // - 历史匹配记录（feature 上线前生成）parsed_json 无此字段，后端按默认值返回
          //   （compression_status='none' / final_page_count=page_count / knowledge_items=[]），
          //   前端按既定默认渲染（无角标 / 不显示降级提示 / 中栏显示「无 KB 引用数据」）。
          compression_status: data.compression_status || 'none',
          final_page_count:
            typeof data.final_page_count === 'number'
              ? data.final_page_count
              : 0,
          knowledge_items:
            (data.knowledge_items as KnowledgeItem[]) || [],
        },
      }
    } catch {
      // 静默：preview 接口失败时卡片继续用 summary 渲染
    }
  }

  function clearError() {
    error.value = ''
  }

  // ============================================================
  // 岗位网申包卡片化：appack 事件统一处理器
  //   appack 事件驱动消息流中的 APP_PACK_CARD
  //   卡片（与 GUIDE_CARD 同构），每次生成都追加新卡片。
  // ============================================================

  /** 处理 appack_generating / appack_done / appack_failed 事件。
   *  - generating + pack_id：创建 packCards[pack_id]（generating 态）+ 推送
   *    APP_PACK_CARD 消息（streaming 态），前端渲染 spinner 卡片。
   *  - done + pack_id：更新 packCards[pack_id] 为 done + finalize 消息内容。
   *  - failed + pack_id：更新 packCards[pack_id] 为 failed + finalize 消息。
   *  - failed 无 pack_id（create 前异常）：推送 SYSTEM_NOTICE 兜底。 */
  function handleAppackEvent(
    data: { status: 'generating' | 'done' | 'failed'; pack_id?: string; version_label?: string; message?: string },
    jobMatchingId: string,
  ) {
    const packId = data.pack_id
    const label = data.version_label || ''
    if (data.status === 'generating' && packId) {
      // 创建 packCards 条目（generating 态）
      packCards.value = {
        ...packCards.value,
        [packId]: {
          pack_id: packId,
          status: 'generating',
          version_label: label,
          error: '',
        },
      }
      // 同步更新 packCard（单数，最新包状态）
      packCard.value = { status: 'generating', pack_id: packId, version_label: label, error: '' }
      // 推送 APP_PACK_CARD 消息（streaming 态）
      messages.value.push({
        id: `phase-appack-${packId}`,
        job_matching_id: jobMatchingId,
        role: 'assistant',
        content: label ? `正在生成岗位网申包「${label}」…` : '正在生成岗位网申包…',
        kind: 'APP_PACK_CARD',
        resume_version_id: null,
        interview_guide_id: null,
        application_pack_id: packId,
        created_at: new Date().toISOString(),
        status: 'streaming',
      })
    } else if (data.status === 'done' && packId) {
      // 更新 packCards 为 done
      const card = packCards.value[packId]
      if (card) {
        packCards.value = {
          ...packCards.value,
          [packId]: { ...card, status: 'done', version_label: label || card.version_label, error: '' },
        }
      } else {
        // 边界：generating 事件丢失（如热更新），补建 done 态
        packCards.value = {
          ...packCards.value,
          [packId]: { pack_id: packId, status: 'done', version_label: label, error: '' },
        }
      }
      packCard.value = { status: 'done', pack_id: packId, version_label: label, error: '' }
      // finalize 消息内容
      const idx = messages.value.findIndex((m) => m.id === `phase-appack-${packId}`)
      if (idx >= 0) {
        messages.value.splice(idx, 1, {
          ...messages.value[idx],
          content: label ? `岗位网申包「${label}」已生成` : '岗位网申包已生成',
          status: undefined,
        })
      }
    } else if (data.status === 'failed' && packId) {
      // 更新 packCards 为 failed
      const card = packCards.value[packId]
      const errMsg = data.message || '生成失败'
      if (card) {
        packCards.value = {
          ...packCards.value,
          [packId]: { ...card, status: 'failed', error: errMsg },
        }
      } else {
        packCards.value = {
          ...packCards.value,
          [packId]: { pack_id: packId, status: 'failed', version_label: label, error: errMsg },
        }
      }
      packCard.value = { status: 'failed', pack_id: packId, version_label: label, error: errMsg }
      // finalize 消息内容
      const idx = messages.value.findIndex((m) => m.id === `phase-appack-${packId}`)
      if (idx >= 0) {
        messages.value.splice(idx, 1, {
          ...messages.value[idx],
          content: label ? `岗位网申包「${label}」生成失败` : '岗位网申包生成失败',
          status: undefined,
        })
      }
    } else if (data.status === 'failed' && !packId) {
      // 异常边界（create 之前就失败）：推一条 SYSTEM_NOTICE 兜底
      messages.value.push({
        id: `notice-appack-fail-${Date.now()}`,
        job_matching_id: jobMatchingId,
        role: 'assistant',
        content: '岗位网申包生成失败，可重新生成重试。',
        kind: 'SYSTEM_NOTICE',
        resume_version_id: null,
        interview_guide_id: null,
        application_pack_id: null,
        created_at: new Date().toISOString(),
      })
    }
  }

  // ============================================================
  // 岗位匹配新流程：4 阶段流水线 actions
  //   前 3 阶段 SSE 流式 + 阶段间自动衔接。MatchingPanel 调用顺序：
  //     1. startAnalyzeStream  → done 返回 phase=RESUME_GENERATE
  //     2. startResumeVariantStream → done 返回 version_id
  //     3. applyResumeVersion  → 返回 phase=GUIDE_GENERATE
  //     4. startInterviewGuideStream → done 返回 phase=CHAT_OPEN
  //   每个流式 action 在内部维护临时消息（streaming 状态），done 后 finalize
  //   并返回结果对象，MatchingPanel 据此触发下一阶段。
  // ============================================================

  /** ANALYZE 阶段：拉 /analyze/stream，流式输出整体分析 markdown。
   *  done 后后端已推进 phase=RESUME_GENERATE 并发了 SYSTEM_NOTICE。
   *  本地 finalize ANALYSIS 消息 + 追加 SYSTEM_NOTICE + setCurrentPhase。 */
  async function startAnalyzeStream(jobMatchingId: string): Promise<PhaseStreamResult> {
    if (!jobMatchingId || phaseStreaming.value) return { ok: false }
    invalidateHistoryCache(jobMatchingId)
    phaseStreaming.value = true
    error.value = ''
    if (phaseAbortController) phaseAbortController.abort()
    phaseAbortController = new AbortController()

    const { startGenerateProgress, finishGenerateProgress } = useResumeVersions()
    // 激活生成进度面板：分析阶段展示「分析需求」步骤，LeftPanel 从简历预览切换到进度页
    // 不调用 updateGenerateProgress：5步进度是为简历重写设计的，分析阶段保持 step 0 即可
    startGenerateProgress()

    const tempId = `phase-analyze-${Date.now()}`
    messages.value.push({
      id: tempId,
      job_matching_id: jobMatchingId,
      role: 'assistant',
      content: '',
      kind: 'ANALYSIS',
      resume_version_id: null,
      interview_guide_id: null,
      application_pack_id: null,
      created_at: new Date().toISOString(),
      status: 'streaming',
      wasStreamed: true,
      streamStartedAt: Date.now(),
    })

    let result: PhaseStreamResult = { ok: false }
    try {
      await streamSSE(
        `/api/v1/job-matchings/${jobMatchingId}/analyze/stream`,
        {},
        phaseAbortController.signal,
        {
          onMeta: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
          },
          onDelta: (data) => {
            // 防御：非进度文本 delta（如段落 delta 无 content）跳过，避免拼接 "undefined"
            if (typeof data.content !== 'string') return
            // ANALYZE 阶段不推进步骤：分析内容直接追加到右侧消息，左侧进度保持「分析需求」
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value[idx] = {
                ...messages.value[idx],
                content: messages.value[idx].content + data.content,
              }
            }
          },
          onDone: (data) => {
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value.splice(idx, 1, {
                ...messages.value[idx],
                status: undefined,
              })
            }
            // 本地追加 SYSTEM_NOTICE（后端已持久化，但本地直接构造避免重拉历史）
            messages.value.push({
              id: `notice-after-analyze-${Date.now()}`,
              job_matching_id: jobMatchingId,
              role: 'assistant',
              content: '接下来针对该 JD 为你重新生成简历（保留个人信息与教育背景），请选择并应用版本。',
              kind: 'SYSTEM_NOTICE',
              resume_version_id: null,
              interview_guide_id: null,
              application_pack_id: null,
              created_at: new Date().toISOString(),
            })
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            result = { ok: true, phase: data.phase }
          },
          onError: (data) => {
            error.value = `分析生成中断：${data.message}`
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value[idx] = { ...messages.value[idx], status: 'failed' }
            }
          },
        },
      )
    } catch (e: unknown) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        error.value = extractMessage(e, '分析生成失败')
      }
    } finally {
      phaseStreaming.value = false
      phaseAbortController = null
      finishGenerateProgress()
    }
    return result
  }

  /** RESUME_GENERATE 阶段：拉 /resume-variants/stream，流式生成 1 个简历版本。
   *  delta 是进度文本（非最终简历）；done 后拿到 version_id → 创建 versionCard
   *  + 更新消息 resume_version_id。**不推进 phase**（apply 时才推进）。 */
  async function startResumeVariantStream(jobMatchingId: string): Promise<PhaseStreamResult> {
    if (!jobMatchingId || phaseStreaming.value) return { ok: false }
    invalidateHistoryCache(jobMatchingId)
    phaseStreaming.value = true
    error.value = ''
    if (phaseAbortController) phaseAbortController.abort()
    phaseAbortController = new AbortController()

    // 清空上一次的流式预览，启动步骤进度面板
    const {
      addStreamingParagraph,
      clearStreamingParagraphs,
      startGenerateProgress,
      updateGenerateProgress,
      incGenerateParagraph,
      finishGenerateProgress,
    } = useResumeVersions()
    clearStreamingParagraphs()
    startGenerateProgress()

    const tempId = `phase-resume-${Date.now()}`
    messages.value.push({
      id: tempId,
      job_matching_id: jobMatchingId,
      role: 'assistant',
      content: '',
      kind: 'RESUME_CARD',
      resume_version_id: null, // done 后才知道
      interview_guide_id: null,
      application_pack_id: null,
      created_at: new Date().toISOString(),
      status: 'streaming',
      wasStreamed: true,
      streamStartedAt: Date.now(),
    })

    let result: PhaseStreamResult = { ok: false }
    try {
      await streamSSE(
        `/api/v1/job-matchings/${jobMatchingId}/resume-variants/stream`,
        {},
        phaseAbortController.signal,
        {
          onMeta: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
          },
          onDelta: (data) => {
            // 段落 delta（type=paragraph）：LLM 已完成的改写段落 → 左侧预览区打字机渲染
            if (data.type === 'paragraph' && data.paragraph_index !== undefined) {
              addStreamingParagraph({
                paragraph_index: data.paragraph_index,
                new_text: data.new_text || '',
              })
              incGenerateParagraph()
              return
            }
            // 进度文本 delta —— 防御：段落 delta（无 content 字段）不应走到这里，
            // 若因 HMR/缓存导致旧 onDelta 仍在运行，跳过而非拼接 "undefined"
            if (typeof data.content !== 'string') return
            updateGenerateProgress(data.content)
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value[idx] = {
                ...messages.value[idx],
                content: messages.value[idx].content + data.content,
              }
            }
          },
          onDone: (data) => {
            const idx = messages.value.findIndex((m) => m.id === tempId)
            const vid = data.version_id
            if (idx >= 0 && vid) {
              messages.value.splice(idx, 1, {
                ...messages.value[idx],
                status: undefined,
                resume_version_id: vid,
              })
              // 创建 versionCard（未应用）。P2：done 事件透传 section_comparisons，
              // 首屏即可渲染分部分对比，无需二次请求 preview 接口。
              versionCards.value = {
                ...versionCards.value,
                [vid]: {
                  version_id: vid,
                  summary: messages.value[idx].content || '已生成新简历版本',
                  streaming_text: '',
                  streaming: false,
                  applied: false,
                  version_name: '',
                  applying: false,
                  error: '',
                  section_comparisons:
                    (data.section_comparisons as SectionComparison[]) || [],
                  // 1 页约束压缩管线产物（done 事件透传 / preview 接口回填）：
                  // compression_status 用于卡片角标显示压缩命中阶段；
                  // final_page_count 用于降级到标准模板时的「仍 N 页」提示；
                  // knowledge_items 供三层溯源 modal 中栏按段索引 KB 项。
                  compression_status:
                    (data.compression_status as string) || 'none',
                  final_page_count:
                    typeof data.final_page_count === 'number'
                      ? data.final_page_count
                      : 0,
                  knowledge_items:
                    (data.knowledge_items as KnowledgeItem[]) || [],
                },
              }
            }
            // done 后清空进度面板，左侧切换到 PNG 预览
            clearStreamingParagraphs()
            finishGenerateProgress()
            result = { ok: true, phase: data.phase, version_id: vid }
          },
          onError: (data) => {
            error.value = `简历生成中断：${data.message}`
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value[idx] = { ...messages.value[idx], status: 'failed' }
            }
          },
        },
      )
    } catch (e: unknown) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        error.value = extractMessage(e, '简历生成失败')
      }
    } finally {
      phaseStreaming.value = false
      phaseAbortController = null
      finishGenerateProgress()
    }
    return result
  }

  /** 应用简历版本：POST /apply → 命名 + 渲染预览并进入简历已就绪状态。
   *  成功后更新 versionCard（applied=true, version_name）+ appliedVersionId。 */
  async function applyResumeVersion(
    jobMatchingId: string,
    versionId: string,
    versionName: string,
  ): Promise<PhaseStreamResult> {
    if (!jobMatchingId || !versionId || !versionName.trim()) return { ok: false }
    invalidateHistoryCache(jobMatchingId)
    const card = versionCards.value[versionId]
    if (card) {
      versionCards.value = {
        ...versionCards.value,
        [versionId]: { ...card, applying: true, error: '' },
      }
    }
    try {
      const { data } = await axios.post(
        `/api/v1/job-matchings/${jobMatchingId}/resume-variants/${versionId}/apply`,
        { version_name: versionName.trim() },
      )
      const phase = (data?.phase as string) || 'GUIDE_GENERATE'
      setCurrentPhase(phase as JobMatchingPhase)
      // apply 会把 MATCH_GENERATED 版本同步创建为独立 Resume。立即写入简历
      // Store，使用户返回简历库时无需刷新页面即可看到新卡片。
      if (data?.resume?.id) {
        useResumeStore().upsertResume(data.resume as ResumeRecord)
      }
      if (card) {
        versionCards.value = {
          ...versionCards.value,
          [versionId]: {
            ...card,
            applying: false,
            applied: true,
            version_name: versionName.trim(),
          },
        }
      }
      appliedVersionId.value = versionId
      return { ok: true, phase }
    } catch (e: unknown) {
      const msg = extractMessage(e, '应用版本失败')
      if (card) {
        versionCards.value = {
          ...versionCards.value,
          [versionId]: { ...card, applying: false, error: msg },
        }
      }
      error.value = msg
      return { ok: false }
    }
  }

  /** 2026-08-18：异步回填 PACK_SUPPLEMENT_CARD 的真实 status。
   *  reload 后 store 仅凭消息内容（"待补充 N 项"）会把 status 误判为 ready，
   *  但实际后端 pack 已是 DONE（用户已点确认生成）。此时需 fetch 真实状态
   *  纠正 store，否则「确认生成」按钮会残留在 DONE 卡片上。
   *  fire-and-forget：失败静默（PackSupplementCard mount 时也会单独 fetch）。 */
  async function backfillSupplementCardStatus(packId: string): Promise<void> {
    if (!packId) return
    try {
      const { data } = await axios.get<{ status: string }>(
        `/api/v1/application-packs/${packId}`,
      )
      const card = supplementCards.value[packId]
      if (!card) return // 卡片已被 reset 清空
      const mapped: PackSupplementCardState['status'] =
        data.status === 'DONE'
          ? 'done'
          : data.status === 'FAILED'
            ? 'failed'
            : data.status === 'PENDING_FILLING'
              ? 'ready'
              : data.status === 'GENERATING' || data.status === 'PENDING'
                ? 'pending'
                : card.status
      if (card.status !== mapped) {
        supplementCards.value = {
          ...supplementCards.value,
          [packId]: { ...card, status: mapped },
        }
      }
    } catch {
      // 静默：PackSupplementCard mount 时也会单独 fetchPack 兜底
    }
  }

  /** 用户主动触发面试指南生成。meta 拿 guide_id → 创建 guideCard（streaming）；
   *  done 后 finalize，保持匹配主流程阶段不变。 */
  async function startInterviewGuideStream(jobMatchingId: string): Promise<PhaseStreamResult> {
    if (!jobMatchingId || phaseStreaming.value) return { ok: false }
    invalidateHistoryCache(jobMatchingId)
    phaseStreaming.value = true
    error.value = ''
    if (phaseAbortController) phaseAbortController.abort()
    phaseAbortController = new AbortController()

    const tempId = `phase-guide-${Date.now()}`
    messages.value.push({
      id: tempId,
      job_matching_id: jobMatchingId,
      role: 'assistant',
      content: '',
      kind: 'GUIDE_CARD',
      resume_version_id: null,
      interview_guide_id: null, // meta 后才知道
      application_pack_id: null,
      created_at: new Date().toISOString(),
      status: 'streaming',
      wasStreamed: true,
      streamStartedAt: Date.now(),
    })

    let result: PhaseStreamResult = { ok: false }
    try {
      await streamSSE(
        `/api/v1/job-matchings/${jobMatchingId}/interview-guide/stream`,
        {},
        phaseAbortController.signal,
        {
          onMeta: (data) => {
            const gid = data.guide_id
            if (gid) {
              // 更新消息关联 + 创建 guideCard
              const idx = messages.value.findIndex((m) => m.id === tempId)
              if (idx >= 0) {
                messages.value[idx] = {
                  ...messages.value[idx],
                  interview_guide_id: gid,
                }
              }
              guideCards.value = {
                ...guideCards.value,
                [gid]: {
                  guide_id: gid,
                  markdown: '',
                  streaming: true,
                  done: false,
                  exporting: false,
                  error: '',
                },
              }
            }
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
          },
          onDelta: (data) => {
            // 防御：非进度文本 delta 跳过，避免拼接 "undefined"
            if (typeof data.content !== 'string') return
            // 找到 tempId 对应的 guide_id，累积 markdown 到 guideCard
            const idx = messages.value.findIndex((m) => m.id === tempId)
            const gid = idx >= 0 ? messages.value[idx].interview_guide_id : null
            if (gid && guideCards.value[gid]) {
              guideCards.value = {
                ...guideCards.value,
                [gid]: {
                  ...guideCards.value[gid],
                  markdown: guideCards.value[gid].markdown + data.content,
                },
              }
            }
          },
          onDone: (data) => {
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value.splice(idx, 1, {
                ...messages.value[idx],
                status: undefined,
              })
            }
            const gid = data.guide_id
            if (gid && guideCards.value[gid]) {
              guideCards.value = {
                ...guideCards.value,
                [gid]: {
                  ...guideCards.value[gid],
                  streaming: false,
                  done: true,
                },
              }
            }
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            result = { ok: true, phase: data.phase, guide_id: gid }
          },
          onError: (data) => {
            error.value = `指南生成中断：${data.message}`
            const idx = messages.value.findIndex((m) => m.id === tempId)
            if (idx >= 0) {
              messages.value[idx] = { ...messages.value[idx], status: 'failed' }
              const gid = messages.value[idx].interview_guide_id
              if (gid && guideCards.value[gid]) {
                guideCards.value = {
                  ...guideCards.value,
                  [gid]: {
                    ...guideCards.value[gid],
                    streaming: false,
                    done: false,
                    error: data.message || '生成失败',
                  },
                }
              }
            }
          },
        },
      )
    } catch (e: unknown) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        const message = extractMessage(e, '指南生成失败')
        error.value = message
        const idx = messages.value.findIndex((m) => m.id === tempId)
        if (idx >= 0) {
          messages.value[idx] = { ...messages.value[idx], status: 'failed' }
          const gid = messages.value[idx].interview_guide_id
          if (gid && guideCards.value[gid]) {
            guideCards.value = {
              ...guideCards.value,
              [gid]: { ...guideCards.value[gid], streaming: false, done: false, error: message },
            }
          }
        }
      }
    } finally {
      phaseStreaming.value = false
      phaseAbortController = null
    }
    return result
  }

  /** 用户主动触发网申包自动生成（SSE）。
   *  SSE 事件流：
   *    - appack_generating {pack_id, version_label} → 推 APP_PACK_CARD streaming 卡片
   *    - appack_done / appack_failed → finalize 卡片
   *    - done → 关流，保持匹配主流程阶段不变
   *  与 startInterviewGuideStream 同构（共享 phaseAbortController / phaseStreaming）。 */
  async function startAutoGeneratePack(
    jobMatchingId: string,
  ): Promise<PhaseStreamResult> {
    if (!jobMatchingId || phaseStreaming.value) return { ok: false }
    invalidateHistoryCache(jobMatchingId)
    phaseStreaming.value = true
    error.value = ''
    if (phaseAbortController) phaseAbortController.abort()
    phaseAbortController = new AbortController()

    let result: PhaseStreamResult = { ok: false }
    try {
      await streamSSE(
        `/api/v1/job-matchings/${jobMatchingId}/application-packs/auto-generate`,
        {},
        phaseAbortController.signal,
        {
          onAppack: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            handleAppackEvent(data, jobMatchingId)
          },
          onDone: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            result = { ok: true, phase: data.phase, pack_id: data.pack_id ?? null }
          },
          onError: (data) => {
            error.value = `网申包生成中断：${data.message}`
          },
        },
      )
    } catch (e: unknown) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        error.value = extractMessage(e, '网申包生成失败')
      }
    } finally {
      phaseStreaming.value = false
      phaseAbortController = null
    }
    return result
  }

  /** APPLICATION_PACK_GENERATE 阶段：方式A首版生成（SSE）。
   *  用户在 PACK_METHOD_CHOICE 卡片点选「上传截图识别」并上传 N 张截图后调用。
   *  SSE 事件流：
   *    - ocr_start {pack_id, version_label, total} → 推 PACK_SUPPLEMENT_CARD
   *      pending 卡片（OCR 进行中，streaming 态）
   *    - supplement_ready {pack_id, version_label, missing_fields} → 卡片转 ready
   *      态，前端展示补充表单，高亮 missing_fields
   *    - appack_done / appack_failed（极端边界：无缺失或生成失败）→ finalize
   *    - done → 关流，phase 停在 APPLICATION_PACK_GENERATE（待用户补充） */
  async function startFromScreenshotsPack(
    jobMatchingId: string,
    screenshotKeys: string[],
  ): Promise<PhaseStreamResult> {
    if (!jobMatchingId || phaseStreaming.value) return { ok: false }
    if (!screenshotKeys.length) {
      error.value = '未上传网申界面截图'
      return { ok: false }
    }
    invalidateHistoryCache(jobMatchingId)
    phaseStreaming.value = true
    error.value = ''
    if (phaseAbortController) phaseAbortController.abort()
    phaseAbortController = new AbortController()
    // 用户已选择方式A → methodChoiceCard.chosen 置 'screenshots'（卡片置灰）
    methodChoiceCard.value = { visible: true, chosen: 'screenshots' }

    let result: PhaseStreamResult = { ok: false }
    try {
      await streamSSE(
        `/api/v1/job-matchings/${jobMatchingId}/application-packs/from-screenshots`,
        { screenshot_keys: screenshotKeys },
        phaseAbortController.signal,
        {
          onOcrStart: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            const packId = data.pack_id || ''
            const label = data.version_label || ''
            const total = data.total || 0
            // 推 PACK_SUPPLEMENT_CARD 消息（streaming 态，OCR 进行中）
            messages.value.push({
              id: `phase-supplement-${packId}`,
              job_matching_id: jobMatchingId,
              role: 'assistant',
              content: label
                ? `正在识别网申界面截图「${label}」（共 ${total} 张）…`
                : `正在识别网申界面截图（共 ${total} 张）…`,
              kind: 'PACK_SUPPLEMENT_CARD',
              resume_version_id: null,
              interview_guide_id: null,
              application_pack_id: packId,
              created_at: new Date().toISOString(),
              status: 'streaming',
            })
            supplementCards.value = {
              ...supplementCards.value,
              [packId]: {
                pack_id: packId,
                status: 'pending',
                version_label: label,
                missing_fields: [],
                total_screenshots: total,
                submitting: false,
                error: '',
              },
            }
          },
          onSupplementReady: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            const packId = data.pack_id || ''
            const label = data.version_label || ''
            const missing = data.missing_fields || []
            // finalize PACK_SUPPLEMENT_CARD 消息（待补充态）
            const idx = messages.value.findIndex(
              (m) => m.id === `phase-supplement-${packId}`,
            )
            if (idx >= 0) {
              messages.value.splice(idx, 1, {
                ...messages.value[idx],
                content: label
                  ? `网申包「${label}」识别完成，请补充 ${missing.length} 项缺失信息`
                  : '网申包识别完成，请补充缺失信息',
                status: undefined,
              })
            }
            if (supplementCards.value[packId]) {
              supplementCards.value = {
                ...supplementCards.value,
                [packId]: {
                  ...supplementCards.value[packId],
                  status: 'ready',
                  version_label: label || supplementCards.value[packId].version_label,
                  missing_fields: missing,
                },
              }
            }
            // packCards 也同步（前端 ApplicationPackCard 组件可能也需要展示）
            packCard.value = {
              status: 'generating',
              pack_id: packId,
              version_label: label,
              error: '',
            }
            invalidateHistoryCache(jobMatchingId)
          },
          onAppack: (data) => {
            // 极端边界：无缺失 → 直接 done；或失败 → appack_failed
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            handleAppackEvent(data, jobMatchingId)
          },
          onDone: (data) => {
            if (data.phase) setCurrentPhase(data.phase as JobMatchingPhase)
            result = { ok: true, phase: data.phase, pack_id: data.pack_id ?? null }
            // 若 phase 推进到 CHAT_OPEN（极端边界：无缺失或失败），选择卡片置不可见
            if (data.phase === 'CHAT_OPEN') {
              methodChoiceCard.value = { visible: false, chosen: 'screenshots' }
            }
          },
          onError: (data) => {
            error.value = `网申包识别中断：${data.message}`
          },
        },
      )
    } catch (e: unknown) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) {
        error.value = extractMessage(e, '网申包识别失败')
      }
    } finally {
      phaseStreaming.value = false
      phaseAbortController = null
    }
    return result
  }

  /** 方式A 用户补充表单后确认生成（PATCH /supplement）。
   *  成功 → pack.status=DONE，phase 推进 CHAT_OPEN，后端持久化 APP_PACK_CARD
   *  消息（done 态）。前端同步：
   *    - supplementCards[packId].status='done' + submitting=false
   *    - PACK_SUPPLEMENT_CARD 消息内容更新为「已生成」+ status 清空
   *    - 推一条 APP_PACK_CARD 消息（done 态，前端单工渲染）
   *    - methodChoiceCard.visible=false
   *
   *  失败 → submitting=false，error 设置，supplementCards 仍 ready（可重试） */
  async function submitPackSupplement(
    jobMatchingId: string,
    packId: string,
    packJson: Record<string, unknown>,
  ): Promise<boolean> {
    if (!packId) return false
    const card = supplementCards.value[packId]
    if (!card || card.status !== 'ready') return false
    // submitting 标记，前端按钮显示 loading
    supplementCards.value = {
      ...supplementCards.value,
      [packId]: { ...card, submitting: true, error: '' },
    }
    try {
      const { data } = await axios.patch(
        `/api/v1/application-packs/${packId}/supplement`,
        { pack_json: packJson },
      )
      // 同步 supplementCards 状态
      supplementCards.value = {
        ...supplementCards.value,
        [packId]: {
          ...card,
          status: 'done',
          submitting: false,
          error: '',
        },
      }
      // 同步 packCards + packCard（最新包状态）
      const label = data?.version_label || card.version_label
      packCards.value = {
        ...packCards.value,
        [packId]: {
          pack_id: packId,
          status: 'done',
          version_label: label,
          error: '',
        },
      }
      packCard.value = { status: 'done', pack_id: packId, version_label: label, error: '' }
      // 将 PACK_SUPPLEMENT_CARD 消息原地替换为 APP_PACK_CARD（done 态）。
      // 后端同步把 DB 中 PACK_SUPPLEMENT_CARD 消息更新为 APP_PACK_CARD，
      // 前端必须同步：否则消息流会出现两张卡片（PackSupplementCard done
      // 态显示「8 类信息源 + 截图识别额外字段」+ ApplicationPackCard done
      // 态显示「8 类信息源」），内容重复。
      // 按 kind + application_pack_id 查找（而非 id），兼容 reload 后消息
      // id 为 DB 生成（jmcm_xxx）的场景。找不到时兜底新增一条占位。
      const idx = messages.value.findIndex(
        (m) => m.kind === 'PACK_SUPPLEMENT_CARD' && m.application_pack_id === packId,
      )
      if (idx >= 0) {
        messages.value.splice(idx, 1, {
          ...messages.value[idx],
          kind: 'APP_PACK_CARD',
          content: label ? `岗位网申包「${label}」已生成` : '岗位网申包已生成',
          status: undefined,
        })
      } else {
        messages.value.push({
          id: `phase-appack-${packId}`,
          job_matching_id: jobMatchingId,
          role: 'assistant',
          content: label ? `岗位网申包「${label}」已生成` : '岗位网申包已生成',
          kind: 'APP_PACK_CARD',
          resume_version_id: null,
          interview_guide_id: null,
          application_pack_id: packId,
          created_at: new Date().toISOString(),
        })
      }
      // 选择卡片置不可见（phase 已推进 CHAT_OPEN）
      methodChoiceCard.value = { visible: false, chosen: 'screenshots' }
      // 同步 phase（后端已推进到 CHAT_OPEN）
      setCurrentPhase('CHAT_OPEN')
      invalidateHistoryCache(jobMatchingId)
      return true
    } catch (e: unknown) {
      const msg = extractMessage(e, '补充提交失败')
      const cur = supplementCards.value[packId]
      if (cur) {
        supplementCards.value = {
          ...supplementCards.value,
          [packId]: { ...cur, submitting: false, error: msg },
        }
      }
      error.value = msg
      return false
    }
  }

  // ============================================================
  // 岗位网申包（ApplicationPack）actions
  //   - fetchLatestPack：reload 时从 /latest 重建 packCard
  //   - regeneratePack：POST /regenerate + 轮询 /{id} 直到 DONE/FAILED
  // ============================================================

  /** 网申包轮询定时器（regeneratePack 后轮询直到 DONE/FAILED）。 */
  let packPollTimer: ReturnType<typeof setTimeout> | null = null

  function cancelPackPoll() {
    if (packPollTimer) {
      clearTimeout(packPollTimer)
      packPollTimer = null
    }
  }

  /** 从 /application-packs/latest 重建 packCard（fetchHistory 后调用）。
   *  404 视为「尚未生成」，packCard 保持 idle。
   *  若最新包仍在 GENERATING/PENDING（后台任务进行中）且消息流中无对应
   *  APP_PACK_CARD（尚未持久化），则推临时卡片 + 轮询，避免 reload 丢失进度。 */
  async function fetchLatestPack(jobMatchingId: string) {
    if (!jobMatchingId) return
    try {
      const { data } = await axios.get(
        `/api/v1/job-matchings/${jobMatchingId}/application-packs/latest`,
      )
      if (data?.id) {
        const st: string = data.status || ''
        const status: ApplicationPackCardState['status'] =
          st === 'DONE' ? 'done' : st === 'FAILED' ? 'failed' : 'generating'
        packCard.value = {
          status,
          pack_id: data.id,
          version_label: data.version_label || '',
          error: data.error_message || '',
        }
        // 边界：后台生成进行中 + 消息流无 APP_PACK_CARD（尚未持久化）→ 补临时卡片
        if (status === 'generating' && !packCards.value[data.id]) {
          packCards.value = {
            ...packCards.value,
            [data.id]: {
              pack_id: data.id,
              status: 'generating',
              version_label: data.version_label || '',
              error: '',
            },
          }
          messages.value.push({
            id: `phase-appack-${data.id}`,
            job_matching_id: jobMatchingId,
            role: 'assistant',
            content: data.version_label
              ? `正在生成岗位网申包「${data.version_label}」…`
              : '正在生成岗位网申包…',
            kind: 'APP_PACK_CARD',
            resume_version_id: null,
            interview_guide_id: null,
            application_pack_id: data.id,
            created_at: new Date().toISOString(),
            status: 'streaming',
          })
          pollPackStatus(data.id)
        }
      }
    } catch {
      // 404 = 尚未生成网申包，保持 idle
    }
  }

  /** 轮询网申包状态直到 DONE/FAILED（regeneratePack 后台任务期间）。
   *  更新 packCards[packId] + 消息内容 + packCard（单数）。 */
  async function pollPackStatus(packId: string) {
    cancelPackPoll()
    packPollTimer = setTimeout(async () => {
      try {
        const { data } = await axios.get(`/api/v1/application-packs/${packId}`)
        const st: string = data?.status || ''
        const label = data.version_label || ''
        if (st === 'DONE') {
          packCards.value = {
            ...packCards.value,
            [packId]: { pack_id: packId, status: 'done', version_label: label, error: '' },
          }
          packCard.value = { status: 'done', pack_id: packId, version_label: label, error: '' }
          // finalize 消息内容
          const idx = messages.value.findIndex((m) => m.id === `phase-appack-${packId}`)
          if (idx >= 0) {
            messages.value.splice(idx, 1, {
              ...messages.value[idx],
              content: label ? `岗位网申包「${label}」已生成` : '岗位网申包已生成',
              status: undefined,
            })
          }
          return
        }
        if (st === 'FAILED') {
          const errMsg = data.error_message || '生成失败'
          packCards.value = {
            ...packCards.value,
            [packId]: { pack_id: packId, status: 'failed', version_label: label, error: errMsg },
          }
          packCard.value = { status: 'failed', pack_id: packId, version_label: label, error: errMsg }
          const idx = messages.value.findIndex((m) => m.id === `phase-appack-${packId}`)
          if (idx >= 0) {
            messages.value.splice(idx, 1, {
              ...messages.value[idx],
              content: label ? `岗位网申包「${label}」生成失败` : '岗位网申包生成失败',
              status: undefined,
            })
          }
          return
        }
        // 仍 PENDING/GENERATING → 继续轮询
        pollPackStatus(packId)
      } catch {
        // 网络错误 → 继续轮询（避免一次抖动中断状态更新）
        pollPackStatus(packId)
      }
    }, 2000)
  }

  /** 重新生成网申包（失败重试 / 手动重新生成）。
   *  POST /regenerate 创建新 PENDING + 后台生成，立即返回。本地推 APP_PACK_CARD
   *  消息（generating 态）+ 轮询 /application-packs/{id} 直到 DONE/FAILED。
   *  后台任务完成后后端持久化 APP_PACK_CARD 消息（reload 时 fetchHistory 重建）。 */
  async function regeneratePack(jobMatchingId: string): Promise<boolean> {
    if (!jobMatchingId) return false
    invalidateHistoryCache(jobMatchingId)
    cancelPackPoll()
    try {
      const { data } = await axios.post(
        `/api/v1/job-matchings/${jobMatchingId}/application-packs/regenerate`,
        {},
      )
      if (data?.id) {
        const packId = data.id
        const label = data.version_label || ''
        // 创建 packCards 条目 + 推 APP_PACK_CARD 消息（generating 态）
        packCards.value = {
          ...packCards.value,
          [packId]: { pack_id: packId, status: 'generating', version_label: label, error: '' },
        }
        packCard.value = { status: 'generating', pack_id: packId, version_label: label, error: '' }
        messages.value.push({
          id: `phase-appack-${packId}`,
          job_matching_id: jobMatchingId,
          role: 'assistant',
          content: label ? `正在生成岗位网申包「${label}」…` : '正在生成岗位网申包…',
          kind: 'APP_PACK_CARD',
          resume_version_id: null,
          interview_guide_id: null,
          application_pack_id: packId,
          created_at: new Date().toISOString(),
          status: 'streaming',
        })
        pollPackStatus(packId)
      }
      return true
    } catch (e: unknown) {
      const msg = extractMessage(e, '重新生成网申包失败')
      error.value = msg
      packCard.value = {
        status: 'failed',
        pack_id: null,
        version_label: '',
        error: msg,
      }
      return false
    }
  }

  return {
    messages,
    loadingHistory,
    error,
    notFound,
    currentJobMatchingId,
    // 阶段流状态
    currentPhase,
    phaseStreaming,
    versionCards,
    guideCards,
    packCards,
    packCard,
    methodChoiceCard,
    supplementCards,
    appliedVersionId,
    // 基础 actions
    reset,
    fetchHistory,
    clearError,
    // 阶段流 actions
    setCurrentPhase,
    stopPhaseStream,
    startAnalyzeStream,
    startResumeVariantStream,
    applyResumeVersion,
    startInterviewGuideStream,
    startAutoGeneratePack,
    startFromScreenshotsPack,
    submitPackSupplement,
    // 岗位网申包 actions
    fetchLatestPack,
    regeneratePack,
    cancelPackPoll,
  }
})

// Pinia HMR：修改本 store 后热更新正确替换 setup 方法（避免 HMR 后旧方法残留）
if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useJobMatchingChatStore, import.meta.hot))
}

function extractMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    return err.response?.data?.message ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

function isNotFoundError(e: unknown): boolean {
  if (!e || typeof e !== 'object' || !('response' in e)) return false
  const status = (e as { response?: { status?: number } }).response?.status
  return status === 404
}
