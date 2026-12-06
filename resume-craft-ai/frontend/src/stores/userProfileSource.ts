/**
 * userProfileSource.ts — 个人源信息 store
 *
 * 2026-08-04 重构：替代旧的 quickfill store。收敛为 4 类源信息：
 *   basic         {name, gender, birth, phone, email, ...}  （基本信息）
 *   education     [{school, degree, major, start, end, gpa}] （教育经历）
 *   awards_text   string                                    （个人奖项，自由文本）
 *   socials       [{platform, account, url}]                （社交账号）
 *
 * 这些字段同时被：
 *   - 信息墙 InfoWallPanel 直接读写
 *   - 岗位网申包 ApplicationPack 生成时作为 4 类快照源
 *
 * 注：匹配输入源（工作/项目/实习经历、技能、自我评价）不再由本 store 承载，
 * 而由每次 JD 匹配独立生成（见 application_pack_extractor）。
 *
 * 匹配类型 ExperienceItem 仍从 quickfill store 复用导出（向后兼容）。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

export interface BasicBlock {
  name: string
  gender: string
  birth: string
  phone: string
  email: string
  location: string
  hukou: string
  politics: string
  nationality: string
  hometown: string
}

export interface EducationItem {
  school: string
  degree: string
  major: string
  major_courses: string
  start: string
  end: string
  gpa: string
}

export interface SocialItem {
  platform: string
  account: string
  url: string
}

// 信息墙卡片位置：{ cardId: { x: number, y: number } }
// cardId 形如 "basic-0" / "education-0" / "awards-0" / "socials-0"
export type CardPositions = Record<string, { x: number; y: number }>

// 简历画板位置：上传简历 + 匹配堆叠各自独立坐标
//   resumes: { <resume_id>: { x, y } }
//   stacks:  { <job_matching_id>: { x, y } }
export interface ResumeCanvasPositions {
  resumes: Record<string, { x: number; y: number }>
  stacks: Record<string, { x: number; y: number }>
}
export function emptyResumeCanvasPositions(): ResumeCanvasPositions {
  return { resumes: {}, stacks: {} }
}

export interface UserProfileSource {
  id: string
  user_id: string
  basic: BasicBlock
  education: EducationItem[]
  awards_text: string
  socials: SocialItem[]
  // 英文版（占位；本次不实现翻译 chain）
  basic_en: BasicBlock | null
  education_en: EducationItem[] | null
  awards_en: string | null
  socials_en: SocialItem[] | null
  card_positions: CardPositions
  // 简历画板位置（上传简历 + 匹配堆叠）
  resume_canvas_positions: ResumeCanvasPositions
  // 个人头像（base64 data URL 或 OSS URL）
  avatar_url: string | null
  // 4 类核心字段是否全填（后端 service 维护）
  is_complete: boolean
  // 未补齐的类名列表（按 basic → education → awards → socials 顺序）
  incomplete_sections: string[]
  source: 'manual'
  backfilled_field_count: number
  created_at: string
  updated_at: string
}

function emptyBasic(): BasicBlock {
  return { name: '', gender: '', birth: '', phone: '', email: '', location: '', hukou: '', politics: '', nationality: '', hometown: '' }
}
function emptyEducation(): EducationItem {
  return { school: '', degree: '', major: '', major_courses: '', start: '', end: '', gpa: '' }
}
function emptySocial(): SocialItem {
  return { platform: '', account: '', url: '' }
}

function emptySource(): UserProfileSource {
  return {
    id: '',
    user_id: '',
    basic: emptyBasic(),
    education: [emptyEducation()],
    awards_text: '',
    socials: [emptySocial()],
    basic_en: null,
    education_en: null,
    awards_en: null,
    socials_en: null,
    card_positions: {},
    resume_canvas_positions: emptyResumeCanvasPositions(),
    avatar_url: null,
    is_complete: false,
    incomplete_sections: [],
    source: 'manual',
    backfilled_field_count: 0,
    created_at: '',
    updated_at: '',
  }
}

export const useUserProfileSourceStore = defineStore('userProfileSource', () => {
  const source = ref<UserProfileSource>(emptySource())
  const loading = ref(false)
  const saving = ref(false)
  const loaded = ref(false)

  async function fetchSource() {
    loading.value = true
    try {
      const res = await axios.get(`${API_BASE}/profile-source`)
      const data = res.data as UserProfileSource
      source.value = {
        ...emptySource(),
        ...data,
        basic: { ...emptyBasic(), ...(data.basic || {}) },
        education: (data.education && data.education.length) ? data.education : [emptyEducation()],
        socials: (data.socials && data.socials.length) ? data.socials : [emptySocial()],
        card_positions: data.card_positions || {},
        resume_canvas_positions: data.resume_canvas_positions || emptyResumeCanvasPositions(),
        avatar_url: data.avatar_url ?? null,
        is_complete: data.is_complete ?? false,
        incomplete_sections: data.incomplete_sections ?? [],
      }
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  // Partial update — only the provided block is sent. Used by blur-time
  // autosave in the page so we don't overwrite unrelated fields.
  async function patchBlock(block: Partial<{
    basic: BasicBlock
    education: EducationItem[]
    awards_text: string
    socials: SocialItem[]
    card_positions: CardPositions
    resume_canvas_positions: ResumeCanvasPositions
    avatar_url: string | null
  }>) {
    saving.value = true
    try {
      const res = await axios.patch(`${API_BASE}/profile-source`, block)
      const data = res.data as UserProfileSource
      source.value = {
        ...emptySource(),
        ...data,
        basic: { ...emptyBasic(), ...(data.basic || {}) },
        education: (data.education && data.education.length) ? data.education : [emptyEducation()],
        socials: (data.socials && data.socials.length) ? data.socials : [emptySocial()],
        card_positions: data.card_positions || {},
        resume_canvas_positions: data.resume_canvas_positions || emptyResumeCanvasPositions(),
        avatar_url: data.avatar_url ?? null,
        is_complete: data.is_complete ?? false,
        incomplete_sections: data.incomplete_sections ?? [],
      }
      // 2026-08-06：patchBlock 成功后也视为已加载，避免引导流程 watch
      // 再次调 fetchSource（用户可能没经过 onboarding，但 PATCH 会自动 upsert
      // 创建空行，再次 GET 会拿到空 source）
      loaded.value = true
    } finally {
      saving.value = false
    }
  }

  // Convenience wrappers that the page can call without thinking about
  // which block a field belongs to.
  function patchBasic(b: BasicBlock)                { return patchBlock({ basic: b }) }
  function patchEducation(items: EducationItem[])   { return patchBlock({ education: items }) }
  function patchAwards(text: string)                { return patchBlock({ awards_text: text }) }
  function patchSocials(items: SocialItem[])        { return patchBlock({ socials: items }) }
  // 信息墙卡片位置持久化（拖拽完成后调用，整体覆盖后端字段）
  function patchCardPositions(pos: CardPositions)   { return patchBlock({ card_positions: pos }) }
  // 简历画板位置持久化（拖拽完成后调用，整体覆盖后端字段）
  function patchResumeCanvasPositions(pos: ResumeCanvasPositions) {
    return patchBlock({ resume_canvas_positions: pos })
  }
  function patchAvatar(url: string | null)           { return patchBlock({ avatar_url: url }) }

  return {
    source,
    loading,
    saving,
    loaded,
    fetchSource,
    patchBlock,
    patchBasic,
    patchEducation,
    patchAwards,
    patchSocials,
    patchCardPositions,
    patchResumeCanvasPositions,
    patchAvatar,
  }
})