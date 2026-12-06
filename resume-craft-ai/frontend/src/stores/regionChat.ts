/**
 * Region Chat Store（区域列表与AI对话 §六）
 *
 * 集中持有：
 *   - activeRegions: 当前 Document 里来自后端的活跃区域（含 deleted_at）
 *   - activeRegionId: 当前激活（用户选中或 hover）的区域
 *   - regionChats: 用户所有 region chats（含 archived / orphaned 两条来源）
 *   - messages: 按 chat_id 索引的消息列表
 *   - sending / loading 状态
 *
 * 动作：
 *   - syncFromDocument(resumeId, regionsJson, docId): 拉或写 regions_json 进来
 *   - syncRegionChats(): 拉 GET /chats/region-chats
 *   - selectRegion / hoverRegion: 联动 LeftPanel
 *   - archiveRegion(regionId): POST archive + 本地写 deleted_at
 *   - sendMessage / loadHistory / loadMore...
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import axios from 'axios'
import type { ResumeRegion, DocumentData } from '@/types/document'
import {
  type RegionChatRead,
  type RegionChatMessageRead,
  type RegionListRow,
  type RegionRowSource,
  type RegionChatCreatePayload,
} from '@/types/regionChat'

const API_BASE = '/api/v1'

function errorMsg(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string; detail?: string } } }
    return err.response?.data?.message || err.response?.data?.detail || fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

export const useRegionChatStore = defineStore('regionChat', () => {
  // 当前 Document 中的 ResumeRegion 列表（含 deleted_at 字段）
  const activeRegions = ref<ResumeRegion[]>([])

  // 当前 Document 全文（来自 useDocumentPreview；ResumeCenterPanel 用其 paragraphs 构造 LLM context）
  const currentDocument = ref<DocumentData | null>(null)

  // 当前激活 region（点击 / hover）
  const activeRegionId = ref<string | null>(null)

  // 当前展示的简历 id（进入另一份简历时更新，用于严格过滤列表 orphaned chats）
  const currentResumeId = ref<string | null>(null)

  // 用户所有 region chats（已按 currentResumeId 在后端预过滤；前端再对非空 resume_id 做一道防线）
  const regionChats = ref<RegionChatRead[]>([])

  // 当前选中 region 对应的 chat.id（如有）
  const selectedChatId = ref<string | null>(null)
  // 用于 highlight 当前选中行（独立于 activeRegionId——hover 会变）
  const selectedRowKey = ref<string | null>(null)

  // === Phase C：分析 / 匹配 模式 toggle ===
  // chatMode 控制右栏布局：analysis = 区域列表 + 区域对话；
  // matching = 匹配历史列表 + JD 输入/匹配对话。默认 analysis。
  // activeJobMatchingId：matching 模式下当前选中的匹配记录 id；null 表示
  // 处于「新建匹配（JD 输入）」态。
  const chatMode = ref<'analysis' | 'matching'>('analysis')
  const activeJobMatchingId = ref<string | null>(null)

  // 消息列表按 chat.id
  const messagesByChat = ref<Record<string, RegionChatMessageRead[]>>({})

  // 历史加载 + 发送状态
  const loadingHistory = ref(false)
  const sending = ref(false)
  const error = ref('')

  // ensureChat 进行中标记：用户点击新区域行 → selectRow 设置 selectedChatId=null
  // → watch 触发 ensureChat（POST /chats/by-region）。在此期间 chatId 仍是 null，
  // RegionChatPanel 输入框会 disabled 并显示「正在创建对话…」而非「先从左侧选一个
  // 区域」，避免用户误以为点击无效（用户反馈"右侧聊天框点击不了"的次因）。
  const creatingChat = ref(false)

  // === Action: 同步 regions（来自 Document.regions_json）===
  function syncActiveRegions(regions: ResumeRegion[] | null) {
    activeRegions.value = regions ? regions.map((r) => ({ ...r })) : []
    // 当前活跃 selection 若 region 已 hard delete（不在列表中），保留 activeRegionId
    // 以便 RegionListPanel 仍可高亮对应聊天（孤立条目）
  }

  /** 同步整个 Document（regions + paragraphs + text_blocks）—— 由 LeftPanel 在
   *  ensureDocument 完成后调用，让 ResumeCenterPanel 可以构造 LLM context。 */
  function syncDocument(doc: DocumentData | null) {
    currentDocument.value = doc ? { ...doc } : null
    // doc 为 null（进入新简历分析前清空）时同样清空 activeRegions，
    // 避免旧简历的框选残留到中栏 RegionListPanel / 右栏对话（「乱出现」）。
    syncActiveRegions((doc?.regions as ResumeRegion[] | null) ?? null)
  }

  // === Action: 拉所有 region chats ===
  async function syncRegionChats(resumeId: string | null = null) {
    // 先同步「当前简历上下文」：如果传了 resumeId，更新 currentResumeId
    // 并清空 selection（旧简历的 chat 不可能在新简历中继续显示）。
    if (resumeId) setCurrentResumeContext(resumeId)
    error.value = ''
    try {
      const params: Record<string, string> = {}
      if (resumeId) params.resume_id = resumeId
      const res = await axios.get<RegionChatRead[]>(`${API_BASE}/chats/region-chats`, {
        params: Object.keys(params).length ? params : undefined,
      })
      regionChats.value = Array.isArray(res.data) ? res.data : []
    } catch (e) {
      error.value = errorMsg(e, '加载区域对话列表失败')
    }
  }

  /** 进入另一份简历时调用：更新当前简历 id + 清空区域选择/聊天选择。
   *
   * 解决两个问题：
   * 1. 列表 orphaned chats 可以据此过滤（chat.resume_id 非空但与当前
   *    简历不匹配的坚决不显示，即使后端过滤漏了也防住）
   * 2. 右侧聊天区不会继续显示旧简历的对话 — selectedChatId 清空
   *    后 RegionChatPanel 会切到「先选一个区域」占位视图
   */
  function setCurrentResumeContext(resumeId: string | null) {
    currentResumeId.value = resumeId
    selectedRowKey.value = null
    selectedChatId.value = null
    activeRegionId.value = null
    // messagesByChat 不做清理：避免切回 A 简历时又重新发一次 GET /messages 请求。
    // 反正 selectedChatId 已经 null 了，旧消息不会显示。
  }

  // === Action: 确保 chat 存在（首次 selected 时调）===
  async function ensureChat(
    region: ResumeRegion,
    paragraphs_for_context: RegionChatCreatePayload['region_snapshot']['context_paragraph_text'],
    global_regions: RegionChatCreatePayload['region_snapshot']['global_regions'],
    /** 该 region 所属的简历 id。写入 Chat.resume_id 用于按简历过滤。 */
    resume_id: string,
  ): Promise<RegionChatRead> {
    const payload: RegionChatCreatePayload = {
      region_id: region.id,
      region_type: region.type,
      region_type_label: region.type_label,
      resume_id,
      region_snapshot: {
        page: region.page,
        x0: region.x0,
        y0: region.y0,
        x1: region.x1,
        y1: region.y1,
        paragraph_indices: region.paragraph_indices,
        context_paragraph_text: paragraphs_for_context,
        global_regions,
      },
    }
    const res = await axios.post<RegionChatRead>(`${API_BASE}/chats/by-region`, payload)
    // sync in-place（created → 插入；reused → 不动索引但刷新时间）
    const idx = regionChats.value.findIndex((c) => c.region_id === region.id)
    if (idx >= 0) regionChats.value[idx] = res.data
    else regionChats.value.unshift(res.data)
    return res.data
  }

  // === Action: 加载 chat 历史 ===
  async function loadHistory(chatId: string) {
    loadingHistory.value = true
    error.value = ''
    try {
      const res = await axios.get<RegionChatMessageRead[]>(
        `${API_BASE}/chats/${chatId}/messages`,
      )
      messagesByChat.value[chatId] = Array.isArray(res.data) ? res.data : []
    } catch (e) {
      error.value = errorMsg(e, '加载历史消息失败')
      // 即使失败也置空数组便于"无消息"展示
      messagesByChat.value[chatId] = []
    } finally {
      loadingHistory.value = false
    }
  }

  // === Action: 归档区域（只读历史，软删除）===
  async function archiveRegion(regionId: string): Promise<RegionChatRead | null> {
    error.value = ''
    try {
      const res = await axios.post<RegionChatRead>(
        `${API_BASE}/chats/by-region/${regionId}/archive`,
      )
      // 同步 regionChats
      const idx = regionChats.value.findIndex((c) => c.region_id === regionId)
      if (idx >= 0) regionChats.value[idx] = res.data
      // 同步 activeRegions：写入 deleted_at（前端层而非 regions_json 持久化）
      const r = activeRegions.value.find((x) => x.id === regionId)
      if (r) r.deleted_at = res.data.region_archived_at
      return res.data
    } catch (e) {
      error.value = errorMsg(e, '归档失败')
      return null
    }
  }

  // === Selection ===
  function selectRow(key: string | null) {
    selectedRowKey.value = key
    if (key == null) {
      selectedChatId.value = null
      activeRegionId.value = null
      return
    }
    // 找出 row 关联的 region_id / chat_id
    const row = listRows.value.find((x) => x.key === key)
    if (!row) return
    activeRegionId.value = row.region_id
    selectedChatId.value = row.chat_id
  }

  function hoverRegion(regionId: string | null) {
    // hover 不改 selectedRowKey，只改 activeRegionId 供下游（LeftPanel PNG 高亮）
    activeRegionId.value = regionId
  }

  // === Phase C：模式切换 ===
  // 切到 matching：清空 analysis 侧的选中态（避免右栏误渲染区域对话）。
  // 切回 analysis：清空 matching 侧的选中态。matching 模式的对话消息由
  // jobMatchingChat store 独立管理，切换时其 reset() 由 MatchingPanel 自行触发。
  function setChatMode(mode: 'analysis' | 'matching') {
    if (chatMode.value === mode) return
    chatMode.value = mode
    if (mode === 'matching') {
      selectedRowKey.value = null
      selectedChatId.value = null
      activeRegionId.value = null
    } else {
      activeJobMatchingId.value = null
    }
  }

  // matching 模式下选中一条匹配记录（点击历史列表项）；null = 回到新建态。
  function selectJobMatching(id: string | null) {
    activeJobMatchingId.value = id
  }

  // === Derived: 列表行 ===
  /** 行项状态判定：
   *   - active: region 在 activeRegions 且 deleted_at 为空
   *   - archived-active: region 在 activeRegions 且 deleted_at 非空
   *   - orphaned: region_id 没出现在 activeRegions，但对应 chat 存在（region 已 hard delete）
   *
   * 多层防御，保证"当前简历只显示自己的历史"：
   *   (A) activeRegions / currentResumeId 本身就是按当前简历设置的，第一关
   *   (B) 后端 GET /region-chats?resume_id= 已经按简历过滤，第二关
   *   (C) 前端再额外过滤：任何行若对应 chat.resume_id 非空且不等于
   *       currentResumeId → 丢弃。旧 chat.resume_id=NULL 的（后端已按
   *       Document 反查命中）通过。第三关。
   *   (D) orphaned 只在当前简历至少有 1 个框选区域时才生成 — 空框选
   *       的新简历不可能有任何已删除历史，直接跳过（否则可能混入其
   *       他简历的 NULL-resume_id 兼容行）。第四关。
   */
  const listRows = computed<RegionListRow[]>(() => {
    const curId = currentResumeId.value
    const activeIds = new Set(activeRegions.value.map((r) => r.id))
    const chatById = new Map(
      regionChats.value.map((c) => [c.region_id, c] as const),
    )
    const hasAnyRegions = activeRegions.value.length > 0

    /** 判断某个 chat 是否属于当前简历。resume_id 为 NULL 的旧数据通过
     *  — 因为后端已经按 Document 反查过滤过了；非 NULL 的必须精确匹配。
     */
    function belongsToCurrentResume(c: RegionChatRead | null): boolean {
      if (!c) return true // 无 chat = 新区域，当然属于当前简历
      if (!c.resume_id) return true
      return !!curId && c.resume_id === curId
    }

    const rows: RegionListRow[] = []

    // 1. activeRegions 中的条目
    for (const r of activeRegions.value) {
      const chat = chatById.get(r.id) ?? null
      if (!belongsToCurrentResume(chat)) continue
      const archived_at = r.deleted_at ?? chat?.region_archived_at ?? null
      const isArchived = !!archived_at
      rows.push({
        key: r.id,
        source: isArchived ? 'archived-active' : 'active',
        region_id: r.id,
        chat_id: chat?.id ?? null,
        type: r.type,
        type_label: r.type_label,
        page: r.page,
        paragraph_count: r.paragraph_indices.length,
        region: r,
        chat,
        archived_at,
        updated_at: chat?.updated_at ?? null,
        isReadOnly: isArchived,
      })
    }

    // 2. 孤立 chats（仅当 hasAnyRegions=true 时生成）
    if (hasAnyRegions) {
      for (const c of regionChats.value) {
        if (!c.region_id) continue
        if (activeIds.has(c.region_id)) continue
        if (!belongsToCurrentResume(c)) continue
        const snap = (c as any).region_snapshot ?? null
        rows.push({
          key: c.id, // orphans use chat.id as key
          source: 'orphaned',
          region_id: c.region_id,
          chat_id: c.id,
          type: c.region_type ?? 'other',
          type_label: c.region_type_label ?? '已删除区域',
          page: snap?.page ?? -1,
          paragraph_count: (snap?.paragraph_indices || []).length,
          region: null,
          chat: c,
          archived_at: c.region_archived_at,
          updated_at: c.updated_at,
          isReadOnly: true,
        })
      }
    }

    return rows
  })

  /** 按 source 分组 + 按 (page, type_label) 排序 */
  const rowsBySource = computed(() => {
    const groups: Record<RegionRowSource, RegionListRow[]> = {
      active: [],
      'archived-active': [],
      orphaned: [],
    }
    for (const r of listRows.value) groups[r.source].push(r)
    for (const k of Object.keys(groups) as RegionRowSource[]) {
      groups[k].sort((a, b) => {
        if (a.page !== b.page) return a.page - b.page
        return a.type_label.localeCompare(b.type_label, 'zh-CN')
      })
    }
    return groups
  })

  /** 当前选中行 */
  const activeRow = computed<RegionListRow | null>(() => {
    if (!selectedRowKey.value) return null
    return listRows.value.find((r) => r.key === selectedRowKey.value) ?? null
  })

  // === Helpers for callers ===
  function messagesForChat(chatId: string | null): RegionChatMessageRead[] {
    if (!chatId) return []
    return messagesByChat.value[chatId] ?? []
  }

  function isRegionReadOnly(regionId: string | null): boolean {
    if (!regionId) return false
    const r = activeRegions.value.find((x) => x.id === regionId)
    if (r?.deleted_at) return true
    const chat = regionChats.value.find((c) => c.region_id === regionId)
    return !!chat?.region_archived_at
  }

  return {
    // state
    activeRegions,
    activeRegionId,
    currentResumeId,
    regionChats,
    selectedChatId,
    selectedRowKey,
    messagesByChat,
    loadingHistory,
    sending,
    error,
    creatingChat,
    currentDocument,
    // Phase C：模式 toggle
    chatMode,
    activeJobMatchingId,
    // computed
    listRows,
    rowsBySource,
    activeRow,
    // actions
    syncActiveRegions,
    syncDocument,
    syncRegionChats,
    setCurrentResumeContext,
    ensureChat,
    loadHistory,
    archiveRegion,
    selectRow,
    hoverRegion,
    messagesForChat,
    isRegionReadOnly,
    // Phase C actions
    setChatMode,
    selectJobMatching,
  }
})
