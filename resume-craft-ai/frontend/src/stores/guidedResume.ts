/**
 * guidedResume.ts — 引导式「从0生成简历」8 步向导 store
 * --------------------------------------------------------------
 * 会话持久化在后端 guided_sessions 表（每用户至多 1 行）：
 *   - current_node 跟踪步骤（STEP1_PROFILE…STEP8_DONE）
 *   - state_json 存各步进度（directions/experiences/soft/photo/preview/generated）
 *   - active_resume_id 非空即「已锁定」，不可再操作
 *
 * 断点续作：进入页面 loadSession() → 按 current_node + state_json 恢复。
 * 一次性锁定：active_resume_id 非空 → hasGenerated=true，向导入口关闭。
 *
 * 纯 DB 路径（GET/PATCH /session）不计 LLM 配额；6 个 POST 端点计配额。
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

// ============================================================
// 步骤节点 ↔ 序号映射
// ============================================================

export type StepNode =
  | 'STEP1_PROFILE'
  | 'STEP2_DIRECTION'
  | 'STEP3_EXPERIENCE'
  | 'STEP4_STAR'
  | 'STEP5_SOFT'
  | 'STEP6_PHOTO'
  | 'STEP7_PREVIEW'
  | 'STEP8_DONE'

const NODE_BY_STEP: Record<number, StepNode> = {
  1: 'STEP1_PROFILE',
  2: 'STEP2_DIRECTION',
  3: 'STEP3_EXPERIENCE',
  4: 'STEP4_STAR',
  5: 'STEP5_SOFT',
  6: 'STEP6_PHOTO',
  7: 'STEP7_PREVIEW',
  8: 'STEP8_DONE',
}
const STEP_BY_NODE: Record<string, number> = {
  STEP1_PROFILE: 1,
  STEP2_DIRECTION: 2,
  STEP3_EXPERIENCE: 3,
  STEP4_STAR: 4,
  STEP5_SOFT: 5,
  STEP6_PHOTO: 6,
  STEP7_PREVIEW: 7,
  STEP8_DONE: 8,
}

// ============================================================
// 类型定义（对应后端 state_json 结构）
// ============================================================

export interface DirectionOption {
  name: string
  why: string
  notes: string
  required_skills: string
  // v2: 与用户意愿的对齐点 + 匹配度（来自 /directions/match 接口）
  match_score?: number
  aligned_with_wish?: string[]
}

export type SelectedDirection = {
  name: string
  source: 'wish' | 'ai_pick'
}

export interface DirectionsState {
  portrait: string
  options: DirectionOption[]
  selected: SelectedDirection[]
  // v2 字段
  wishes: string[]
  wish_courses_text: string
  wish_empty_explained: boolean
}

export interface StarState {
  s: string
  t: string
  a: string
  r: string
}

export interface ExperienceItem {
  id: string
  type: 'intern' | 'project'
  time: string
  org: string
  role: string
  duty: string
  result: string
  star: StarState | null
}

export interface SoftState {
  personality: string
  vision: string
  dislikedRoles: string
  skills: string[]
  selfEval: string
}

export interface PhotoState {
  url: string | null
}

export interface PreviewState {
  moduleOrder: string[]
  fieldEdits: Record<string, string>
}

export interface GeneratedState {
  resumeId: string
  previewUrls: string[]
  downloadUrls: Record<string, string>
  pageCount?: number
  density?: string
  compactApplied?: boolean
  contentCompacted?: boolean
  downgraded?: boolean
  templateId?: string
  templateName?: string
  templateVersion?: number
  pagePreference?: string
}

export interface GenerationPreferences {
  templateId: string | null
  pagePreference: 'one_page' | 'two_pages_ok' | null
}

// generateResume 返回类型（对应后端 GenerateResponse，字段为 snake_case）
export interface GenerateResult {
  resume_id: string
  preview_urls: string[]
  download_urls: Record<string, string>
  locked: boolean
  page_count: number
  page_preference: string
  compact_applied: boolean
  content_compacted: boolean
  downgraded: boolean
  template_id: string
  template_name: string
  template_version: number
}

export interface SessionState {
  profile?: Record<string, unknown>
  directions?: DirectionsState
  experiences?: ExperienceItem[]
  soft?: SoftState
  photo?: PhotoState
  preview?: PreviewState
  generation?: GenerationPreferences
  generated?: GeneratedState
}

export interface SessionRead {
  id: string
  user_id: string
  current_node: string
  state_json: SessionState
  active_resume_id: string | null
  is_locked: boolean
  created_at: string
  updated_at: string
}

// 模块元信息（Step7 排序用）
export interface ModuleMeta {
  key: string
  label: string
}
export const MODULE_CATALOG: ModuleMeta[] = [
  { key: 'intention', label: '求职意向' },
  { key: 'education', label: '教育背景' },
  { key: 'experience', label: '实习/工作经历' },
  { key: 'project', label: '项目经历' },
  { key: 'skill', label: '技能特长' },
  { key: 'award', label: '荣誉奖项' },
  { key: 'summary', label: '自我评价' },
]

// ============================================================
// 默认值
// ============================================================

function emptyDirections(): DirectionsState {
  return {
    portrait: '',
    options: [],
    selected: [],
    wishes: [],
    wish_courses_text: '',
    wish_empty_explained: true,
  }
}

// 兼容旧 schema（v1 selected=[str]）和老脏数据；返回 v2 结构
function migrateDirections(raw: any): DirectionsState {
  const base = emptyDirections()
  if (!raw || typeof raw !== 'object') return base
  const selRaw: any[] = Array.isArray(raw.selected) ? raw.selected : []
  const selected: SelectedDirection[] = []
  for (const s of selRaw) {
    if (typeof s === 'string' && s) {
      selected.push({ name: s, source: 'ai_pick' })
    } else if (
      s &&
      typeof s === 'object' &&
      typeof s.name === 'string' &&
      s.name
    ) {
      selected.push({
        name: s.name,
        source: s.source === 'wish' ? 'wish' : 'ai_pick',
      })
    }
  }
  return {
    portrait: typeof raw.portrait === 'string' ? raw.portrait : '',
    options: Array.isArray(raw.options) ? raw.options : [],
    selected,
    wishes: Array.isArray(raw.wishes)
      ? raw.wishes.filter((w: any) => typeof w === 'string' && w)
      : [],
    wish_courses_text:
      typeof raw.wish_courses_text === 'string' ? raw.wish_courses_text : '',
    wish_empty_explained:
      typeof raw.wish_empty_explained === 'boolean'
        ? raw.wish_empty_explained
        : selected.length === 0 &&
          (!Array.isArray(raw.wishes) || raw.wishes.length === 0) &&
          (typeof raw.wish_courses_text !== 'string' ||
            raw.wish_courses_text === ''),
  }
}
function emptySoft(): SoftState {
  return { personality: '', vision: '', dislikedRoles: '', skills: [], selfEval: '' }
}
function emptyPhoto(): PhotoState {
  return { url: null }
}
function emptyPreview(): PreviewState {
  return { moduleOrder: [], fieldEdits: {} }
}

// ============================================================
// Store
// ============================================================

export const useGuidedResumeStore = defineStore('guidedResume', () => {
  const session = ref<SessionRead | null>(null)
  const currentStep = ref<number>(1)
  const loading = ref(false)
  const saving = ref(false)
  const loaded = ref(false)

  // 各步 LLM 调用中状态
  const directionLoading = ref(false)
  const analyzeLoading = ref(false)
  const generateExpLoading = ref(false)
  const starLoading = ref(false)
  const selfEvalLoading = ref(false)
  const generateResumeLoading = ref(false)
  const resetting = ref(false)

  // 已完成的最大步骤序号（用于进度条「可点回」判定）
  // 进入向导后，currentStep 之前的步骤视为已完成。
  const maxReachedStep = ref<number>(1)

  // —— 计算属性 ——
  const hasGenerated = computed(
    () => !!session.value?.active_resume_id || !!session.value?.state_json?.generated,
  )
  const isLocked = computed(() => !!session.value?.is_locked)

  const state = computed<SessionState>(() => session.value?.state_json || {})

  const directions = computed<DirectionsState>(
    () => migrateDirections(state.value.directions),
  )
  const experiences = computed<ExperienceItem[]>(
    () => state.value.experiences || [],
  )
  const soft = computed<SoftState>(() => state.value.soft || emptySoft())
  const photo = computed<PhotoState>(() => state.value.photo || emptyPhoto())
  const preview = computed<PreviewState>(() => state.value.preview || emptyPreview())
  const generated = computed<GeneratedState | undefined>(() => state.value.generated)

  // —— 防抖暂存 ——
  let saveTimer: ReturnType<typeof setTimeout> | null = null
  function scheduleSave(statePatch: Record<string, unknown>, step?: number) {
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      void doSave(statePatch, step)
    }, 500)
  }
  async function doSave(statePatch: Record<string, unknown>, step?: number) {
    if (!session.value || hasGenerated.value) return
    saving.value = true
    try {
      const node = step ? NODE_BY_STEP[step] : undefined
      const res = await axios.patch(`${API_BASE}/resumes/guided/session`, {
        current_node: node,
        state_patch: statePatch,
      })
      session.value = res.data as SessionRead
    } catch (e) {
      // 暂存失败不阻断用户编辑，静默上报
      console.warn('[guidedResume] save failed:', e)
    } finally {
      saving.value = false
    }
  }

  // 立即落库（切步/退出时调用，清掉防抖定时器）
  async function flushSave(statePatch?: Record<string, unknown>, step?: number) {
    if (saveTimer) {
      clearTimeout(saveTimer)
      saveTimer = null
    }
    if (statePatch) {
      await doSave(statePatch, step)
    } else if (saving.value) {
      // 等待在途保存完成
      while (saving.value) await new Promise((r) => setTimeout(r, 50))
    }
  }

  // —— 加载会话（断点续作 + 锁定判定） ——
  async function loadSession(): Promise<SessionRead> {
    loading.value = true
    try {
      const res = await axios.get(`${API_BASE}/resumes/guided/session`)
      session.value = res.data as SessionRead
      loaded.value = true
      const step = STEP_BY_NODE[session.value.current_node] || 1
      currentStep.value = step
      maxReachedStep.value = step
      return session.value
    } finally {
      loading.value = false
    }
  }

  // —— 切换步骤（更新 current_node，可点回已完成步骤） ——
  function goToStep(step: number) {
    if (step < 1 || step > 8) return
    if (hasGenerated.value) return
    currentStep.value = step
    if (step > maxReachedStep.value) maxReachedStep.value = step
    // 同步 current_node 到后端（纯 DB，不计配额）
    void doSave({}, step)
  }

  // —— Step2 v1 老端点（保留兼容） ——
  async function suggestDirections(): Promise<{ portrait: string; options: DirectionOption[] }> {
    directionLoading.value = true
    try {
      const res = await axios.post(`${API_BASE}/resumes/guided/directions`)
      const data = res.data as { portrait: string; options: DirectionOption[] }
      const directionsState: DirectionsState = {
        ...directions.value,
        portrait: data.portrait,
        options: data.options || [],
      }
      scheduleSave({ directions: directionsState })
      return data
    } finally {
      directionLoading.value = false
    }
  }

  // —— Step2 v2：保存用户意愿（标签 + 自填） ——
  async function saveWishes(wishes: string[]): Promise<void> {
    const cleaned = Array.from(
      new Set(
        wishes
          .map((w) => (typeof w === 'string' ? w.trim() : ''))
          .filter((w) => w),
      ),
    ).slice(0, 8)
    const next: DirectionsState = {
      ...directions.value,
      wishes: cleaned,
      wish_empty_explained:
        cleaned.length === 0 &&
        (directions.value.wish_courses_text || '').trim() === '',
    }
    // 已选 selected 中源自「wish」的项，若对应意愿被移除，从 selected 里剔除
    const wishSet = new Set(cleaned)
    const wishSelectedNames = new Set(
      (next.selected || [])
        .filter((s) => s.source === 'wish' && wishSet.has(s.name))
        .map((s) => s.name),
    )
    next.selected = (next.selected || []).filter(
      (s) => !(s.source === 'wish' && !wishSet.has(s.name)),
    )
    void wishSelectedNames // 保持本地 reference 避免 unused
    scheduleSave({ directions: next })
  }

  // —— Step2 v2：保存 Step2B(b) 课程输入 ——
  async function saveWishCourses(coursesText: string): Promise<void> {
    const v = (coursesText || '').trim()
    const next: DirectionsState = {
      ...directions.value,
      wish_courses_text: v,
      wish_empty_explained:
        (directions.value.wishes || []).length === 0 && v === '',
    }
    scheduleSave({ directions: next })
  }

  // —— Step2 v2：调 /directions/match 拿 AI 推荐（带 match_score） ——
  async function matchDirections(payload?: {
    wishes?: string[]
    courses_text?: string
  }): Promise<{
    portrait: string
    options: DirectionOption[]
    wishes: string[]
    wish_courses_text: string
    wish_empty_explained: boolean
  }> {
    directionLoading.value = true
    try {
      const body = {
        wishes: payload?.wishes ?? directions.value.wishes ?? [],
        courses_text:
          payload?.courses_text ?? directions.value.wish_courses_text ?? '',
      }
      const res = await axios.post(
        `${API_BASE}/resumes/guided/directions/match`,
        body,
      )
      const data = res.data as {
        portrait: string
        options: DirectionOption[]
        wishes: string[]
        wish_courses_text: string
        wish_empty_explained: boolean
      }
      const next: DirectionsState = {
        ...directions.value,
        portrait: data.portrait,
        options: data.options || [],
        wishes: data.wishes || [],
        wish_courses_text: data.wish_courses_text || '',
        wish_empty_explained: !!data.wish_empty_explained,
        // selected 不动
      }
      scheduleSave({ directions: next })
      return data
    } finally {
      directionLoading.value = false
    }
  }

  // —— Step2 v2：合并写入最终 selected（Step2C 终态确认） ——
  async function confirmSelected(
    selected: SelectedDirection[],
  ): Promise<void> {
    // 去重 + 限长 3
    const seen = new Set<string>()
    const cleaned: SelectedDirection[] = []
    for (const s of selected || []) {
      if (!s || typeof s.name !== 'string' || !s.name) continue
      if (seen.has(s.name)) continue
      seen.add(s.name)
      cleaned.push({
        name: s.name,
        source: s.source === 'wish' ? 'wish' : 'ai_pick',
      })
      if (cleaned.length >= 3) break
    }
    const next: DirectionsState = { ...directions.value, selected: cleaned }
    scheduleSave({ directions: next })
  }

  // —— Step2 v2：单条增删 selected（子步内使用，限时 3） ——
  function addSelected(name: string, source: 'wish' | 'ai_pick'): boolean {
    const cur = directions.value.selected || []
    if (cur.some((s) => s.name === name)) return false
    if (cur.length >= 3) return false
    const next: DirectionsState = {
      ...directions.value,
      selected: [...cur, { name, source }],
    }
    scheduleSave({ directions: next })
    return true
  }
  function removeSelected(name: string): void {
    const cur = directions.value.selected || []
    const next: DirectionsState = {
      ...directions.value,
      selected: cur.filter((s) => s.name !== name),
    }
    scheduleSave({ directions: next })
  }
  function moveSelected(name: string, dir: -1 | 1): void {
    const cur = [...(directions.value.selected || [])]
    const i = cur.findIndex((s) => s.name === name)
    const j = i + dir
    if (i < 0 || j < 0 || j >= cur.length) return
    ;[cur[i], cur[j]] = [cur[j], cur[i]]
    const next: DirectionsState = { ...directions.value, selected: cur }
    scheduleSave({ directions: next })
  }

  // —— Step3 兜底① 包装校园经历 ——
  async function analyzeExperience(rawText: string): Promise<ExperienceItem[]> {
    analyzeLoading.value = true
    try {
      const res = await axios.post(`${API_BASE}/resumes/guided/experiences/analyze`, {
        raw_text: rawText,
      })
      const data = res.data as { experiences: ExperienceItem[] }
      session.value = {
        ...(session.value as SessionRead),
        state_json: { ...state.value, experiences: data.experiences },
      }
      return data.experiences
    } finally {
      analyzeLoading.value = false
    }
  }

  // —— Step3 兜底② 生成经历 ——
  async function generateExperience(): Promise<ExperienceItem[]> {
    generateExpLoading.value = true
    try {
      const res = await axios.post(`${API_BASE}/resumes/guided/experiences/generate`)
      const data = res.data as { experiences: ExperienceItem[] }
      session.value = {
        ...(session.value as SessionRead),
        state_json: { ...state.value, experiences: data.experiences },
      }
      return data.experiences
    } finally {
      generateExpLoading.value = false
    }
  }

  // —— Step4 STAR 结构化 ——
  async function starizeExperiences(): Promise<ExperienceItem[]> {
    starLoading.value = true
    try {
      const res = await axios.post(`${API_BASE}/resumes/guided/star`)
      const data = res.data as { experiences: ExperienceItem[] }
      session.value = {
        ...(session.value as SessionRead),
        state_json: { ...state.value, experiences: data.experiences },
      }
      return data.experiences
    } finally {
      starLoading.value = false
    }
  }

  // —— Step5 自我评价生成 ——
  async function generateSelfEval(): Promise<string> {
    selfEvalLoading.value = true
    try {
      const res = await axios.post(`${API_BASE}/resumes/guided/self-eval`)
      const data = res.data as { self_eval: string }
      const softState: SoftState = { ...soft.value, selfEval: data.self_eval }
      scheduleSave({ soft: softState })
      return data.self_eval
    } finally {
      selfEvalLoading.value = false
    }
  }

  // —— Step8 最终生成（整合→docx→PDF/PNG→入库→锁定） ——
  // pagePreference: 'one_page'(1页约束,超页自动压缩排版→精简内容→降级2页)
  //               | 'two_pages_ok'(可接受2页,正常生成) —— 默认 two_pages_ok
  async function generateResume(
    pagePreference: 'one_page' | 'two_pages_ok' = 'two_pages_ok',
    templateId?: string,
  ): Promise<GenerateResult> {
    generateResumeLoading.value = true
    try {
      // 切步前先落库最新状态
      await flushSave()
      const res = await axios.post(`${API_BASE}/resumes/guided/generate`, {
        page_preference: pagePreference,
        template_id: templateId || null,
      })
      const data = res.data as GenerateResult
      // 刷新 session（后端已锁定 active_resume_id）
      await loadSession()
      return data
    } finally {
      generateResumeLoading.value = false
    }
  }

  // —— 重新生成：重置会话回第 1 步（保留旧简历，清空进度，解除锁定） ——
  async function resetSession() {
    resetting.value = true
    try {
      const res = await axios.post(`${API_BASE}/resumes/guided/reset`)
      session.value = res.data as SessionRead
      currentStep.value = 1
      maxReachedStep.value = 1
    } finally {
      resetting.value = false
    }
  }

  return {
    // state
    session,
    currentStep,
    maxReachedStep,
    loading,
    saving,
    loaded,
    directionLoading,
    analyzeLoading,
    generateExpLoading,
    starLoading,
    selfEvalLoading,
    generateResumeLoading,
    resetting,
    // computed
    hasGenerated,
    isLocked,
    state,
    directions,
    experiences,
    soft,
    photo,
    preview,
    generated,
    // actions
    loadSession,
    goToStep,
    scheduleSave,
    flushSave,
    suggestDirections,
    saveWishes,
    saveWishCourses,
    matchDirections,
    confirmSelected,
    addSelected,
    removeSelected,
    moveSelected,
    analyzeExperience,
    generateExperience,
    starizeExperiences,
    generateSelfEval,
    generateResume,
    resetSession,
  }
})
