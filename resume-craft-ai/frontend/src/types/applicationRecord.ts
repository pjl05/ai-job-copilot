/**
 * 独立投递记录册 + 纯文本个人记录类型定义
 *
 * 与后端 schemas/application_record.py 对齐。
 * 详见 docs/superpowers/specs/2026-08-18-delivery-records-and-review-notes-design.md
 */

/** 投递状态枚举 */
export type RecordStatus = '已投递' | '待笔试' | '待面试'

/** 投递结果枚举 */
export type RecordResult = '进行中' | '通过' | '未通过'

export const RECORD_STATUS_VALUES: RecordStatus[] = ['已投递', '待笔试', '待面试']
export const RECORD_RESULT_VALUES: RecordResult[] = ['进行中', '通过', '未通过']

/** 个人记录读取结构 */
export interface ReviewNoteRead {
  id: string
  application_record_id: string
  content: string
  created_at: string
  updated_at: string
}

/** 投递记录详情（含 notes 列表） */
export interface ApplicationRecordRead {
  id: string
  application_pack_id: string | null
  resume_id: string | null
  company_name: string
  position_title: string
  url: string
  status: RecordStatus
  result: RecordResult
  created_at: string
  updated_at: string
  notes: ReviewNoteRead[]
}

/** 投递记录列表项（不含 notes，用 notes_count 代替） */
export interface ApplicationRecordListItem {
  id: string
  application_pack_id: string | null
  resume_id: string | null
  company_name: string
  position_title: string
  url: string
  status: RecordStatus
  result: RecordResult
  created_at: string
  updated_at: string
  notes_count: number
}

/** PATCH 记录入参 */
export interface ApplicationRecordUpdatePayload {
  company_name?: string
  position_title?: string
  url?: string
  resume_id?: string
  applied_at?: string
  status?: RecordStatus
  result?: RecordResult
}

/** 用户在独立投递记录册中手动新建记录。 */
export interface ApplicationRecordCreatePayload {
  company_name: string
  position_title: string
  url: string
  resume_id: string
  applied_at: string
  status: RecordStatus
}

/** 创建个人记录入参 */
export interface ReviewNoteCreatePayload {
  content: string
}

/** 更新个人记录入参 */
export interface ReviewNoteUpdatePayload {
  content?: string
}
