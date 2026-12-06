/**
 * 信息墙（InfoWall）共享类型定义
 * --------------------------------------------------------------
 * 2026-08-04 重构：信息墙仅展示 4 类个人源信息卡片：
 *   - basic        基本信息
 *   - education    教育经历
 *   - awards       个人奖项
 *   - socials      社交账号
 *
 * 其它类型（求职期望 / 自我评价 / 工作·项目·实习经历 / 技能）已从信息墙
 * 剥离到 ApplicationPack（每次 JD 匹配独立生成）。
 */

export type CardType = 'basic' | 'education' | 'awards' | 'socials'

/** 旧版 experience 子类型（保留 export 以兼容 InfoCard/CardDetailView 中残留引用） */
export type ExperienceSubtype = 'work' | 'project' | 'internship'

/** 旧版 experience subtype -> 中文标签（保留兼容） */
export const EXP_SUBTYPE_LABEL: Record<ExperienceSubtype, string> = {
  work: '工作经历',
  project: '项目经历',
  internship: '实习经历',
}

/** 一张信息墙卡片（对应 source 的某个区块或区块内某条记录） */
export interface CardInfo {
  /** 唯一标识：basic-0 / education-0 / awards-0 / socials-0 */
  id: string
  type: CardType
  /** 卡片标题，如 "基本信息"、"清华大学" */
  title: string
  /** 副标题，如 "本科 · 计算机科学" */
  subtitle?: string
  /** 卡片正面摘要（1-2 行），用于信息墙上的预览 */
  summary: string
  /** 已填字段数（用于卡片右下角徽标） */
  fieldCount: number
  /** 总字段数 */
  totalCount: number
}

/** 详情视图中的单行字段 */
export interface FieldItem {
  /** 字段键，如 "name"、"school"、"awards_text" */
  key: string
  /** 中文标签，如 "姓名"、"学校" */
  label: string
  /** 字段值 */
  value: string
  /** 是否多行文本（true 用 textarea 编辑）。为兼容旧代码，等价于 type==='textarea' */
  multiline?: boolean
  /** 字段编辑控件类型（优先级高于 multiline） */
  type?: 'text' | 'textarea' | 'select' | 'date' | 'month'
  /** type==='select' 时的下拉选项 */
  options?: Array<{ label: string; value: string }>
}

/** 卡片类型 -> 主题色（用于卡片左侧色条与类型标签） */
export const CARD_THEME: Record<CardType, { color: string; label: string; icon: string }> = {
  basic:     { color: '#3b82f6', label: '基本信息', icon: '◉' },
  education: { color: '#10b981', label: '教育经历', icon: '◆' },
  awards:    { color: '#ec4899', label: '个人奖项', icon: '★' },
  socials:   { color: '#06b6d4', label: '社交账号', icon: '◍' },
}
