/**
 * 独立投递记录册 + 纯文本个人记录 store
 *
 * 详见 docs/superpowers/specs/2026-08-18-delivery-records-and-review-notes-design.md
 *
 * Actions:
 *   fetchRecords()                GET /application-records?status=&result=
 *   createRecord(payload)         POST /application-records
 *   updateRecord(id, patch)       PATCH，乐观更新
 *   deleteRecord(id)              DELETE，从列表移除
 *   fetchNotes(recordId)          GET /application-records/{id}/notes
 *   createNote(recordId, payload) POST
 *   updateNote(recordId, noteId, patch)  PATCH
 */
import { acceptHMRUpdate, defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'

import type {
  ApplicationRecordListItem,
  ApplicationRecordRead,
  ApplicationRecordCreatePayload,
  ApplicationRecordUpdatePayload,
  ReviewNoteCreatePayload,
  ReviewNoteRead,
  ReviewNoteUpdatePayload,
} from '@/types/applicationRecord'

const API_BASE = '/api/v1'

export const useApplicationRecordStore = defineStore('applicationRecord', () => {
  const records = ref<ApplicationRecordListItem[]>([])
  const loading = ref(false)
  const error = ref<string>('')
  const filters = ref<{ status: string | null; result: string | null }>({
    status: null,
    result: null,
  })

  // 个人记录按投递 recordId 分组缓存
  const notesByRecord = ref<Record<string, ReviewNoteRead[]>>({})
  const notesLoadingByRecord = ref<Record<string, boolean>>({})
  const notesErrorByRecord = ref<Record<string, string>>({})

  /** 加载投递记录列表 */
  async function fetchRecords(): Promise<void> {
    loading.value = true
    error.value = ''
    try {
      const params: Record<string, string> = {}
      if (filters.value.status) params.status = filters.value.status
      if (filters.value.result) params.result = filters.value.result
      const { data } = await axios.get<ApplicationRecordListItem[]>(
        `${API_BASE}/application-records`,
        { params },
      )
      records.value = Array.isArray(data) ? data : []
    } catch (e: any) {
      error.value = e?.response?.data?.message || e?.message || '加载失败'
      records.value = []
    } finally {
      loading.value = false
    }
  }

  /** 更新记录（乐观更新） */
  async function updateRecord(
    id: string,
    patch: ApplicationRecordUpdatePayload,
  ): Promise<void> {
    const idx = records.value.findIndex((r) => r.id === id)
    if (idx < 0) return
    const original = records.value[idx]
    const optimistic = {
      ...original,
      ...patch,
      // API 将 applied_at 写入历史兼容字段 created_at；本地也立即同步排序/显示。
      ...(patch.applied_at ? { created_at: patch.applied_at } : {}),
    }
    records.value[idx] = optimistic
    try {
      await axios.patch(`${API_BASE}/application-records/${id}`, patch)
      // 服务端确认（乐观值与最终值一致，无需额外拉取）
    } catch (e: any) {
      // 回滚
      records.value[idx] = original
      throw new Error(e?.response?.data?.message || e?.message || '更新失败')
    }
  }

  /** 在记录册内手动创建记录，不依赖网申包或浏览器插件。 */
  async function createRecord(
    payload: ApplicationRecordCreatePayload,
  ): Promise<ApplicationRecordListItem> {
    const { data } = await axios.post<ApplicationRecordRead>(
      `${API_BASE}/application-records`,
      payload,
    )
    const item: ApplicationRecordListItem = {
      ...data,
      notes_count: data.notes?.length || 0,
    }
    records.value = [item, ...records.value]
    return item
  }

  /** 删除记录（级联删笔记） */
  async function deleteRecord(id: string): Promise<void> {
    const idx = records.value.findIndex((r) => r.id === id)
    if (idx < 0) return
    const original = records.value[idx]
    records.value.splice(idx, 1)
    delete notesByRecord.value[id]
    try {
      await axios.delete(`${API_BASE}/application-records/${id}`)
    } catch (e: any) {
      // 回滚
      records.value.splice(idx, 0, original)
      throw new Error(e?.response?.data?.message || e?.message || '删除失败')
    }
  }

  /** 加载某记录下的笔记列表 */
  async function fetchNotes(recordId: string): Promise<void> {
    notesLoadingByRecord.value[recordId] = true
    notesErrorByRecord.value[recordId] = ''
    try {
      const { data } = await axios.get<ReviewNoteRead[]>(
        `${API_BASE}/application-records/${recordId}/notes`,
      )
      notesByRecord.value[recordId] = Array.isArray(data) ? data : []
    } catch (e: any) {
      notesErrorByRecord.value[recordId] =
        e?.response?.data?.message || e?.message || '加载笔记失败'
      notesByRecord.value[recordId] = []
    } finally {
      notesLoadingByRecord.value[recordId] = false
    }
  }

  /** 创建个人记录 */
  async function createNote(
    recordId: string,
    payload: ReviewNoteCreatePayload,
  ): Promise<ReviewNoteRead> {
    const { data } = await axios.post<ReviewNoteRead>(
      `${API_BASE}/application-records/${recordId}/notes`,
      payload,
    )
    // 每条投递目前只展示最新一条个人记录，新内容置顶。
    const list = notesByRecord.value[recordId] || []
    notesByRecord.value[recordId] = [data, ...list]
    // 同步 records 列表里的 notes_count
    const idx = records.value.findIndex((r) => r.id === recordId)
    if (idx >= 0) {
      records.value[idx] = {
        ...records.value[idx],
        notes_count: records.value[idx].notes_count + 1,
      }
    }
    return data
  }

  /** 更新个人记录 */
  async function updateNote(
    recordId: string,
    noteId: string,
    patch: ReviewNoteUpdatePayload,
  ): Promise<ReviewNoteRead> {
    const { data } = await axios.patch<ReviewNoteRead>(
      `${API_BASE}/application-notes/${noteId}`,
      patch,
    )
    const list = notesByRecord.value[recordId] || []
    const idx = list.findIndex((n) => n.id === noteId)
    if (idx >= 0) {
      list[idx] = data
      notesByRecord.value[recordId] = [...list]
    }
    return data
  }

  return {
    records,
    loading,
    error,
    filters,
    notesByRecord,
    notesLoadingByRecord,
    notesErrorByRecord,
    fetchRecords,
    createRecord,
    updateRecord,
    deleteRecord,
    fetchNotes,
    createNote,
    updateNote,
  }
})

// setup store 的 action 结构发生变化时，让 Vite HMR 替换旧 Pinia 实例。
// 否则已打开的开发页面会保留修改前的 store，出现“action is not a function”。
if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useApplicationRecordStore, import.meta.hot))
}
