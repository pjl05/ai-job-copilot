<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'
import { useApplicationRecordStore } from '@/stores/applicationRecord'
import { useResumeStore, type ResumeRecord } from '@/stores/resume'
import { useResumeThumbnail } from '@/composables/useResumeThumbnail'
import type { DocumentData } from '@/types/document'
import { toast } from '@/utils/toast'
import ResumeThumbnail from './ResumeThumbnail.vue'
import {
  RECORD_STATUS_VALUES,
  type ApplicationRecordListItem,
  type RecordStatus,
  type ReviewNoteRead,
} from '@/types/applicationRecord'

const store = useApplicationRecordStore()
const resumeStore = useResumeStore()
const searchKeyword = ref('')
const statusFilter = ref<RecordStatus | ''>('')
const recordModalOpen = ref(false)
const editingRecord = ref<ApplicationRecordListItem | null>(null)
const savingRecord = ref(false)
const recordError = ref('')
const resumePickerOpen = ref(false)
const { ensureThumbnail } = useResumeThumbnail()

interface ResumePreviewState {
  resume: ResumeRecord
  urls: string[]
  loading: boolean
  error: string
}
const resumePreview = ref<ResumePreviewState | null>(null)

interface RecordForm {
  company_name: string
  position_title: string
  resume_id: string
  applied_at: string
  status: RecordStatus
  url: string
}

const emptyForm = (): RecordForm => ({
  company_name: '',
  position_title: '',
  resume_id: resumeStore.resumes[0]?.id || '',
  applied_at: toLocalInput(new Date()),
  status: '已投递',
  url: '',
})
const recordForm = ref<RecordForm>(emptyForm())

const noteModalRecord = ref<ApplicationRecordListItem | null>(null)
const note = ref<ReviewNoteRead | null>(null)
const noteDraft = ref('')
const noteEditing = ref(false)
const noteLoading = ref(false)
const noteSaving = ref(false)

const visibleRecords = computed(() => {
  const keyword = searchKeyword.value.trim().toLowerCase()
  return [...store.records]
    .filter((record) => {
      const matchesKeyword = !keyword
        || record.company_name.toLowerCase().includes(keyword)
        || record.position_title.toLowerCase().includes(keyword)
      const matchesStatus = !statusFilter.value
        || normalizeStatus(record.status) === statusFilter.value
      return matchesKeyword && matchesStatus
    })
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
})

const resumesById = computed(() => new Map(
  resumeStore.resumes.map((resume) => [resume.id, resume]),
))
const selectedResume = computed(() => resumesById.value.get(recordForm.value.resume_id) || null)

onMounted(async () => {
  store.filters.status = null
  store.filters.result = null
  await Promise.allSettled([store.fetchRecords(), resumeStore.fetchMyResumes()])
})

function normalizeStatus(status: string): RecordStatus {
  if (status === '笔试中') return '待笔试'
  if (status === '面试中') return '待面试'
  return RECORD_STATUS_VALUES.includes(status as RecordStatus) ? status as RecordStatus : '已投递'
}

function resumeLabel(resume: ResumeRecord): string {
  const generatedName = resume.parsed_json?.version_name
  if (typeof generatedName === 'string' && generatedName.trim()) return generatedName.trim()
  const raw = resume.file_key?.split('/').pop() || `简历 ${resume.id.slice(-6)}`
  try { return decodeURIComponent(raw) } catch { return raw }
}

function recordResumeName(record: ApplicationRecordListItem): string {
  if (!record.resume_id) return '原简历已删除'
  const resume = resumesById.value.get(record.resume_id)
  return resume ? resumeLabel(resume) : '原简历已删除'
}

function recordResume(record: ApplicationRecordListItem): ResumeRecord | null {
  return record.resume_id ? resumesById.value.get(record.resume_id) || null : null
}

function previewRecordResume(record: ApplicationRecordListItem) {
  const resume = recordResume(record)
  if (resume) openResumePreview(resume)
}

function resumeSourceLabel(resume: ResumeRecord): string {
  const source = resume.source_kind || resume.source
  if (source === 'match_generated') return '岗位匹配生成'
  if (source === 'guided') return '引导生成'
  if (source === 'pdf_upload') return 'PDF 上传'
  return '手动上传'
}

function resumeMeta(resume: ResumeRecord): string {
  return `${resumeSourceLabel(resume)} · ${formatShortDate(resume.created_at)} · ${resume.id.slice(-6)}`
}

function formatShortDate(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(date).replace(/\//g, '-')
}

function toLocalInput(date: Date): string {
  const offset = date.getTimezoneOffset() * 60_000
  return new Date(date.getTime() - offset).toISOString().slice(0, 16)
}

function formatDateTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(date).replace(/\//g, '-')
}

function openCreateModal() {
  editingRecord.value = null
  recordForm.value = emptyForm()
  recordError.value = ''
  resumePickerOpen.value = false
  recordModalOpen.value = true
}

function openEditModal(record: ApplicationRecordListItem) {
  editingRecord.value = record
  recordForm.value = {
    company_name: record.company_name,
    position_title: record.position_title,
    resume_id: record.resume_id || '',
    applied_at: toLocalInput(new Date(record.created_at)),
    status: normalizeStatus(record.status),
    url: record.url,
  }
  recordError.value = ''
  resumePickerOpen.value = false
  recordModalOpen.value = true
}

function closeRecordModal() {
  if (!savingRecord.value) {
    recordModalOpen.value = false
    resumePickerOpen.value = false
  }
}

function selectResume(resume: ResumeRecord) {
  recordForm.value.resume_id = resume.id
  resumePickerOpen.value = false
}

async function openResumePreview(resume: ResumeRecord) {
  resumePreview.value = { resume, urls: [], loading: true, error: '' }
  try {
    await ensureThumbnail(resume.id)
    const data = await waitForDocumentPreview(resume.id)
    if (resumePreview.value?.resume.id !== resume.id) return
    resumePreview.value.urls = data.preview_urls || []
    if (!resumePreview.value.urls.length) resumePreview.value.error = '这份简历暂时没有可用预览'
  } catch (error: any) {
    if (resumePreview.value?.resume.id !== resume.id) return
    const detail = error?.response?.data?.detail
    resumePreview.value.error = typeof detail === 'string'
      ? detail
      : detail?.message || error?.message || '简历预览加载失败'
  } finally {
    if (resumePreview.value?.resume.id === resume.id) resumePreview.value.loading = false
  }
}

async function waitForDocumentPreview(resumeId: string): Promise<DocumentData> {
  let lastError: any = null
  for (let attempt = 0; attempt < 30; attempt += 1) {
    try {
      const { data } = await axios.get<DocumentData>(`/api/v1/documents/${resumeId}`)
      if (data.status === 'READY' && data.preview_urls?.length) return data
      if (data.status === 'FAILED') throw new Error(data.error_message || '简历预览生成失败')
    } catch (error: any) {
      lastError = error
      if (error?.response?.status !== 404) throw error
    }
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  throw lastError || new Error('简历预览生成超时，请稍后重试')
}

function closeResumePreview() {
  resumePreview.value = null
}

async function saveRecord() {
  const form = recordForm.value
  if (!form.company_name.trim() || !form.position_title.trim() || !form.resume_id || !form.applied_at || !form.url.trim()) {
    recordError.value = '请完整填写所有字段'
    return
  }
  let url = form.url.trim()
  if (!/^https?:\/\//i.test(url)) url = `https://${url}`
  const appliedAt = new Date(form.applied_at)
  if (Number.isNaN(appliedAt.getTime())) {
    recordError.value = '请选择有效的投递时间'
    return
  }
  savingRecord.value = true
  recordError.value = ''
  const payload = {
    company_name: form.company_name.trim(),
    position_title: form.position_title.trim(),
    resume_id: form.resume_id,
    applied_at: appliedAt.toISOString(),
    status: form.status,
    url,
  }
  try {
    if (editingRecord.value) {
      await store.updateRecord(editingRecord.value.id, payload)
      toast.success('投递记录已更新')
    } else {
      await store.createRecord(payload)
      toast.success('投递记录已添加')
    }
    recordModalOpen.value = false
  } catch (error: any) {
    recordError.value = error?.response?.data?.message || error?.message || '保存失败，请稍后重试'
  } finally {
    savingRecord.value = false
  }
}

async function changeStatus(record: ApplicationRecordListItem, event: Event) {
  const status = (event.target as HTMLSelectElement).value as RecordStatus
  try {
    await store.updateRecord(record.id, { status })
    toast.success('投递阶段已更新')
  } catch (error: any) {
    toast.error(error?.message || '阶段更新失败')
  }
}

async function removeRecord(record: ApplicationRecordListItem) {
  if (!confirm(`确认删除「${record.company_name} · ${record.position_title}」的投递记录？`)) return
  try {
    await store.deleteRecord(record.id)
    toast.success('投递记录已删除')
  } catch (error: any) {
    toast.error(error?.message || '删除失败')
  }
}

async function openNoteModal(record: ApplicationRecordListItem) {
  noteModalRecord.value = record
  noteLoading.value = true
  noteEditing.value = false
  try {
    await store.fetchNotes(record.id)
    note.value = store.notesByRecord[record.id]?.[0] || null
    noteDraft.value = note.value?.content || ''
    noteEditing.value = !note.value
  } finally {
    noteLoading.value = false
  }
}

function closeNoteModal() {
  if (noteSaving.value) return
  noteModalRecord.value = null
  note.value = null
  noteDraft.value = ''
  noteEditing.value = false
}

function cancelNoteEdit() {
  if (!note.value) {
    closeNoteModal()
    return
  }
  noteDraft.value = note.value.content
  noteEditing.value = false
}

async function saveNote() {
  const record = noteModalRecord.value
  const content = noteDraft.value.trim()
  if (!record || !content) return
  noteSaving.value = true
  try {
    if (note.value) {
      note.value = await store.updateNote(record.id, note.value.id, { content })
    } else {
      note.value = await store.createNote(record.id, { content })
    }
    noteDraft.value = note.value.content
    noteEditing.value = false
    toast.success('个人记录已保存')
  } catch (error: any) {
    toast.error(error?.response?.data?.message || error?.message || '保存失败')
  } finally {
    noteSaving.value = false
  }
}
</script>

<template>
  <section class="ledger">
    <div class="ledger-toolbar">
      <label class="search-box"><span>⌕</span><input v-model="searchKeyword" type="search" placeholder="搜索公司或岗位" /></label>
      <div class="toolbar-actions">
        <div class="summary">共 {{ store.records.length }} 条记录</div>
        <button class="primary-button" :disabled="resumeStore.loading" @click="openCreateModal">＋ 添加投递记录</button>
      </div>
    </div>

    <div v-if="store.loading" class="state-card">正在加载投递记录…</div>
    <div v-else-if="store.error" class="state-card error-state">{{ store.error }}</div>
    <div v-else-if="store.records.length > 0" class="table-shell">
      <table>
        <thead><tr>
          <th>投递公司</th><th>投递岗位</th><th>投递简历</th><th>投递时间 <span class="sort-hint">↓</span></th>
          <th><select v-model="statusFilter" class="header-filter" aria-label="筛选投递阶段"><option value="">全部阶段</option><option v-for="status in RECORD_STATUS_VALUES" :key="status" :value="status">{{ status }}</option></select></th>
          <th>官网</th><th>个人记录</th><th>操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="record in visibleRecords" :key="record.id">
            <td class="company-cell">{{ record.company_name }}</td>
            <td>{{ record.position_title }}</td>
            <td>
              <button v-if="recordResume(record)" class="table-resume" type="button" title="点击放大预览" @click="previewRecordResume(record)">
                <ResumeThumbnail :key="record.resume_id!" :resume-id="record.resume_id!" :alt="`${recordResumeName(record)} 缩略图`" />
                <span class="table-resume-copy">
                  <strong>{{ recordResumeName(record) }}</strong>
                  <small>{{ resumeMeta(recordResume(record)!) }}</small>
                </span>
              </button>
              <span v-else class="missing-resume">原简历已删除</span>
            </td>
            <td class="date-cell">{{ formatDateTime(record.created_at) }}</td>
            <td><select class="stage-select" :class="`stage-${normalizeStatus(record.status)}`" :value="normalizeStatus(record.status)" @change="changeStatus(record, $event)"><option v-for="status in RECORD_STATUS_VALUES" :key="status" :value="status">{{ status }}</option></select></td>
            <td><a class="official-link" :href="record.url" target="_blank" rel="noopener noreferrer">直达官网 ↗</a></td>
            <td><button class="text-button note-button" @click="openNoteModal(record)">{{ record.notes_count ? '查看记录' : '添加记录' }}<span v-if="record.notes_count" class="note-dot"></span></button></td>
            <td><div class="row-actions"><button class="icon-button" @click="openEditModal(record)">编辑</button><button class="icon-button danger" @click="removeRecord(record)">删除</button></div></td>
          </tr>
          <tr v-if="visibleRecords.length === 0"><td colspan="8" class="no-result">没有符合当前条件的记录</td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="recordModalOpen" class="modal-mask" @click.self="closeRecordModal">
      <form class="modal record-modal" @submit.prevent="saveRecord">
        <div class="modal-header"><div><span class="modal-kicker">APPLICATION</span><h3>{{ editingRecord ? '编辑投递记录' : '添加投递记录' }}</h3></div><button type="button" class="close-button" aria-label="关闭" @click="closeRecordModal">×</button></div>
        <div class="form-grid">
          <label><span>投递公司名</span><input v-model="recordForm.company_name" required maxlength="255" placeholder="例如：字节跳动" /></label>
          <label><span>投递岗位名</span><input v-model="recordForm.position_title" required maxlength="255" placeholder="例如：前端开发工程师" /></label>
          <div class="full-field resume-picker-field">
            <span class="field-label">投递简历</span>
            <button type="button" class="resume-picker-trigger" :disabled="!resumeStore.resumes.length" @click="resumePickerOpen = !resumePickerOpen">
              <template v-if="selectedResume">
                <ResumeThumbnail :key="selectedResume.id" :resume-id="selectedResume.id" :alt="`${resumeLabel(selectedResume)} 缩略图`" />
                <span class="picker-trigger-copy"><strong>{{ resumeLabel(selectedResume) }}</strong><small>{{ resumeMeta(selectedResume) }}</small></span>
                <span class="picker-change">更换简历⌄</span>
              </template>
              <span v-else>{{ resumeStore.resumes.length ? '选择一份投递简历' : '暂无可用简历，请先创建简历' }}</span>
            </button>
            <div v-if="resumePickerOpen" class="resume-picker-panel">
              <div class="resume-picker-head"><strong>选择投递使用的简历</strong><span>点击卡片选择，点击预览可放大查看</span></div>
              <div class="resume-picker-grid">
                <article v-for="resume in resumeStore.resumes" :key="resume.id" class="resume-option" :class="{ selected: recordForm.resume_id === resume.id }" @click="selectResume(resume)">
                  <ResumeThumbnail :resume-id="resume.id" :alt="`${resumeLabel(resume)} 缩略图`" size="picker" />
                  <div class="resume-option-copy"><strong :title="resumeLabel(resume)">{{ resumeLabel(resume) }}</strong><span>{{ resumeSourceLabel(resume) }}</span><span>{{ formatShortDate(resume.created_at) }} · ID {{ resume.id.slice(-6) }}</span></div>
                  <button type="button" class="preview-button" @click.stop="openResumePreview(resume)">放大预览</button>
                  <span v-if="recordForm.resume_id === resume.id" class="selected-mark">✓</span>
                </article>
              </div>
            </div>
          </div>
          <label><span>投递时间</span><input v-model="recordForm.applied_at" type="datetime-local" required /></label>
          <label><span>投递阶段</span><select v-model="recordForm.status"><option v-for="status in RECORD_STATUS_VALUES" :key="status" :value="status">{{ status }}</option></select></label>
          <label class="full-field"><span>官网投递链接</span><input v-model="recordForm.url" required placeholder="https://company.com/careers/..." /></label>
        </div>
        <p v-if="recordError" class="form-error">{{ recordError }}</p>
        <div class="modal-actions"><button type="button" class="secondary-button" @click="closeRecordModal">取消</button><button class="primary-button" :disabled="savingRecord || !resumeStore.resumes.length">{{ savingRecord ? '保存中…' : '保存记录' }}</button></div>
      </form>
    </div>

    <div v-if="noteModalRecord" class="modal-mask" @click.self="closeNoteModal">
      <div class="modal note-modal">
        <div class="modal-header"><div><span class="modal-kicker">PRIVATE NOTE</span><h3>个人记录</h3><p>{{ noteModalRecord.company_name }} · {{ noteModalRecord.position_title }}</p></div><button class="close-button" aria-label="关闭" @click="closeNoteModal">×</button></div>
        <div v-if="noteLoading" class="note-state">正在加载…</div>
        <template v-else>
          <textarea v-if="noteEditing" v-model="noteDraft" class="note-editor" autofocus maxlength="10000" placeholder="记录岗位信息、联系人、面试安排，或任何你想记住的内容…"></textarea>
          <div v-else class="note-content">{{ note?.content }}</div>
          <div class="modal-actions"><template v-if="noteEditing"><button type="button" class="secondary-button" @click="cancelNoteEdit">取消</button><button class="primary-button" :disabled="noteSaving || !noteDraft.trim()" @click="saveNote">{{ noteSaving ? '保存中…' : '保存' }}</button></template><button v-else class="primary-button" @click="noteEditing = true">编辑记录</button></div>
        </template>
      </div>
    </div>

    <div v-if="resumePreview" class="modal-mask preview-mask" @click.self="closeResumePreview">
      <div class="modal resume-preview-modal">
        <div class="modal-header preview-header">
          <div><span class="modal-kicker">RESUME PREVIEW</span><h3>{{ resumeLabel(resumePreview.resume) }}</h3><p>{{ resumeMeta(resumePreview.resume) }}</p></div>
          <button class="close-button" aria-label="关闭" @click="closeResumePreview">×</button>
        </div>
        <div v-if="resumePreview.loading" class="preview-state"><span class="preview-spinner"></span><p>正在生成或加载简历预览…</p></div>
        <div v-else-if="resumePreview.error" class="preview-state"><p>{{ resumePreview.error }}</p><a v-if="resumePreview.resume.file_url" :href="resumePreview.resume.file_url" target="_blank" rel="noopener noreferrer" class="official-link">打开原文件 ↗</a></div>
        <div v-else class="preview-pages"><img v-for="(url, index) in resumePreview.urls" :key="url" :src="url" :alt="`简历第 ${index + 1} 页`" /></div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.ledger { width: 100%; max-width: 1380px; margin: 0 auto; color: var(--ink); }
.modal-kicker { margin: 0 0 8px; color: var(--accent); font: 600 10px/1 var(--font-mono); letter-spacing: .2em; }
.primary-button, .secondary-button { min-height: 38px; padding: 0 17px; border-radius: var(--r-sm); border: 1px solid var(--accent); font: 500 13px var(--font-body); cursor: pointer; }
.primary-button { color: #fff; background: var(--accent); }
.primary-button:hover:not(:disabled) { filter: brightness(.94); }
.primary-button:disabled { opacity: .5; cursor: not-allowed; }
.secondary-button { color: var(--ink-soft); background: var(--paper); border-color: var(--line); }
.ledger-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin: 8px 0 12px; }
.search-box { width: min(360px, 100%); min-width: 0; display: flex; align-items: center; gap: 9px; padding: 9px 12px; border: 1px solid var(--line); border-radius: var(--r-sm); background: var(--paper); color: var(--muted); }
.search-box:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.search-box input { width: 100%; border: 0; outline: 0; background: transparent; color: var(--ink); font: 13px var(--font-body); }
.summary { color: var(--muted); font: 11px var(--font-mono); }
.toolbar-actions { display: flex; align-items: center; gap: 14px; flex: 0 0 auto; }
.state-card { padding: 56px 24px; text-align: center; border: 1px solid var(--line-soft); border-radius: var(--r-md); background: var(--paper); color: var(--muted); }
.error-state, .form-error { color: var(--accent); }
.table-shell { overflow-x: auto; border: 1px solid var(--line-soft); border-radius: var(--r-md); background: var(--paper); }
table { width: 100%; min-width: 1120px; border-collapse: collapse; table-layout: fixed; }
th { padding: 12px 14px; text-align: left; background: var(--bg-deep); color: var(--muted); border-bottom: 1px solid var(--line-soft); font: 600 10px var(--font-mono); letter-spacing: .08em; }
th:nth-child(1) { width: 14%; } th:nth-child(2) { width: 15%; } th:nth-child(3) { width: 16%; } th:nth-child(4) { width: 14%; } th:nth-child(5) { width: 12%; } th:nth-child(6) { width: 11%; } th:nth-child(7) { width: 10%; } th:nth-child(8) { width: 9%; }
td { padding: 14px; border-bottom: 1px solid var(--line-soft); color: var(--ink-soft); font-size: 12px; vertical-align: middle; }
tbody tr:last-child td { border-bottom: 0; } tbody tr:hover { background: var(--bg); }
.company-cell { color: var(--ink); font-weight: 600; }
.table-resume { width: 100%; display: flex; align-items: center; gap: 9px; padding: 0; border: 0; background: transparent; color: inherit; text-align: left; cursor: zoom-in; }
.table-resume:hover strong { color: var(--accent); }
.table-resume-copy { min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.table-resume-copy strong { overflow: hidden; color: var(--ink-soft); font-size: 11px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; transition: color .15s; }
.table-resume-copy small { overflow: hidden; color: var(--muted); font: 9px var(--font-mono); text-overflow: ellipsis; white-space: nowrap; }
.missing-resume { color: var(--muted); font-size: 11px; }
.date-cell { color: var(--muted); font-family: var(--font-mono); white-space: nowrap; }
.sort-hint { color: var(--accent); }
.header-filter, .stage-select { width: 100%; border: 0; outline: 0; cursor: pointer; font: inherit; }
.header-filter { background: transparent; color: var(--muted); letter-spacing: .08em; }
.stage-select { max-width: 92px; padding: 6px 8px; border-radius: 999px; appearance: auto; font: 500 11px var(--font-body); }
.stage-已投递 { color: var(--muted); background: var(--gray-faint); }
.stage-待笔试 { color: var(--teal); background: rgba(14, 124, 102, .12); }
.stage-待面试 { color: var(--accent); background: var(--accent-soft); }
.official-link { color: var(--accent); font-weight: 500; text-decoration: none; white-space: nowrap; }
.official-link:hover { text-decoration: underline; }
.text-button, .icon-button, .close-button { border: 0; background: transparent; cursor: pointer; }
.text-button { padding: 4px 0; color: var(--ink-soft); font: 12px var(--font-body); }
.note-button { display: inline-flex; align-items: center; gap: 6px; }
.note-button:hover { color: var(--accent); }
.note-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--accent); }
.row-actions { display: flex; align-items: center; gap: 8px; }
.icon-button { padding: 4px 0; color: var(--muted); font-size: 11px; }
.icon-button:hover { color: var(--ink); } .icon-button.danger:hover { color: var(--accent); }
.no-result { padding: 42px; text-align: center; color: var(--muted); }
.modal-mask { position: fixed; inset: 0; z-index: 200; display: grid; place-items: center; padding: 24px; background: rgba(10, 14, 26, .46); backdrop-filter: blur(2px); }
.modal { width: min(660px, 100%); max-height: calc(100vh - 48px); overflow-y: auto; padding: 24px; border: 1px solid var(--line); border-radius: var(--r-md); background: var(--paper); box-shadow: 0 24px 70px rgba(10, 14, 26, .2); }
.record-modal { width: min(720px, 100%); }
.modal-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 22px; }
.modal-header h3 { margin: 0; font: 600 22px var(--font-display); }
.modal-header p { margin: 6px 0 0; color: var(--muted); font-size: 12px; }
.close-button { padding: 0 4px; color: var(--muted); font-size: 26px; line-height: 1; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 17px; }
.form-grid label { display: flex; flex-direction: column; gap: 7px; color: var(--ink-soft); font-size: 12px; }
.form-grid label > span { font-weight: 500; }
.form-grid input, .form-grid select { width: 100%; min-height: 42px; padding: 9px 11px; box-sizing: border-box; border: 1px solid var(--line); border-radius: var(--r-sm); outline: 0; background: var(--bg); color: var(--ink); font: 13px var(--font-body); }
.form-grid input:focus, .form-grid select:focus, .note-editor:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.full-field { grid-column: 1 / -1; }
.resume-picker-field { position: relative; display: flex; flex-direction: column; gap: 7px; }
.field-label { color: var(--ink-soft); font-size: 12px; font-weight: 500; }
.resume-picker-trigger { width: 100%; min-height: 64px; display: flex; align-items: center; gap: 12px; padding: 8px 11px; border: 1px solid var(--line); border-radius: var(--r-sm); background: var(--bg); color: var(--ink-soft); text-align: left; cursor: pointer; }
.resume-picker-trigger:hover:not(:disabled) { border-color: var(--accent); }
.resume-picker-trigger:disabled { cursor: not-allowed; opacity: .6; }
.picker-trigger-copy { min-width: 0; display: flex; flex: 1; flex-direction: column; gap: 5px; }
.picker-trigger-copy strong { overflow: hidden; color: var(--ink); font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }
.picker-trigger-copy small { color: var(--muted); font: 10px var(--font-mono); }
.picker-change { margin-left: auto; color: var(--accent); font-size: 11px; white-space: nowrap; }
.resume-picker-panel { position: absolute; top: calc(100% + 6px); left: 0; right: 0; z-index: 30; padding: 14px; border: 1px solid var(--line); border-radius: var(--r-sm); background: var(--paper); box-shadow: 0 14px 35px rgba(10, 14, 26, .16); }
.resume-picker-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 11px; }
.resume-picker-head strong { color: var(--ink); font-size: 13px; }
.resume-picker-head span { color: var(--muted); font-size: 10px; }
.resume-picker-grid { max-height: 330px; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; overflow-y: auto; }
.resume-option { position: relative; display: grid; grid-template-columns: 76px minmax(0, 1fr); grid-template-rows: 1fr auto; gap: 8px 11px; padding: 10px; border: 1px solid var(--line-soft); border-radius: var(--r-sm); background: var(--bg); cursor: pointer; transition: border-color .15s, background .15s; }
.resume-option:hover, .resume-option.selected { border-color: var(--accent); background: var(--accent-soft); }
.resume-option > :first-child { grid-row: 1 / 3; }
.resume-option-copy { min-width: 0; display: flex; flex-direction: column; gap: 6px; padding-top: 2px; }
.resume-option-copy strong { overflow: hidden; color: var(--ink); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
.resume-option-copy span { color: var(--muted); font: 9px var(--font-mono); }
.preview-button { justify-self: start; padding: 3px 8px; border: 1px solid var(--line); border-radius: 999px; background: var(--paper); color: var(--accent); font-size: 10px; cursor: zoom-in; }
.selected-mark { position: absolute; top: 6px; right: 7px; width: 18px; height: 18px; display: grid; place-items: center; border-radius: 50%; background: var(--accent); color: #fff; font-size: 10px; }
.form-error { margin: 14px 0 0; font-size: 12px; }
.modal-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 22px; }
.note-state { padding: 48px; text-align: center; color: var(--muted); }
.note-editor { width: 100%; min-height: 260px; padding: 15px; box-sizing: border-box; resize: vertical; border: 1px solid var(--line); border-radius: var(--r-sm); outline: 0; background: var(--bg); color: var(--ink); font: 14px/1.8 var(--font-body); }
.note-content { min-height: 220px; padding: 16px; border: 1px solid var(--line-soft); border-radius: var(--r-sm); background: var(--bg); color: var(--ink-soft); font-size: 14px; line-height: 1.8; white-space: pre-wrap; word-break: break-word; }
.preview-mask { z-index: 280; }
.resume-preview-modal { width: min(900px, 100%); height: calc(100vh - 48px); display: flex; flex-direction: column; overflow: hidden; }
.preview-header { flex: 0 0 auto; }
.preview-state { min-height: 300px; display: grid; place-items: center; align-content: center; gap: 12px; color: var(--muted); text-align: center; }
.preview-state p { margin: 0; }
.preview-spinner { width: 28px; height: 28px; border: 3px solid var(--line); border-top-color: var(--accent); border-radius: 50%; animation: preview-spin .8s linear infinite; }
.preview-pages { flex: 1; overflow: auto; display: flex; flex-direction: column; align-items: center; gap: 18px; padding: 18px; border-radius: var(--r-sm); background: var(--bg-deep); }
.preview-pages img { width: min(720px, 100%); height: auto; display: block; background: #fff; box-shadow: 0 5px 22px rgba(10, 14, 26, .16); }
@keyframes preview-spin { to { transform: rotate(360deg); } }
@media (max-width: 720px) {
  .ledger-toolbar { gap: 10px; }
  .toolbar-actions { gap: 8px; }
  .primary-button { padding: 0 12px; white-space: nowrap; }
  .form-grid { grid-template-columns: 1fr; }
  .full-field { grid-column: auto; }
  .resume-picker-grid { grid-template-columns: 1fr; }
  .resume-picker-head { align-items: flex-start; flex-direction: column; }
  .modal-mask { padding: 12px; }
  .modal { padding: 19px; }
}
</style>
