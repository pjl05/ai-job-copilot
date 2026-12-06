<script setup lang="ts">
/**
 * JobMatchingUploadPanel — v3 工作区右侧面板（设计文档 5.6）
 *
 * 由 v2 JobMatchingUploadPage 适配而来。适配原则（设计文档 5.6）：
 *   - 不重写业务逻辑，保留 resumeStore + jobMatchingStore + STS/OSS 上传
 *   - 保留多图分组（公司 / 岗位）、同公司同岗位确认、两段式删除、PDF 缩略图
 *   - 移除 v2 TopBar / Hero / Footer（由 PanelShell 头部 + WorkspaceTopBar 承担）
 *   - hero 的 3-stat grid 与「+ 新建匹配」CTA 收纳进 PanelShell header-actions
 *   - 移动端断点统一为 600px（与设计文档 5.6 一致）
 *
 * 路由更新（v2 → v3）：
 *   /job-matching/:id → /workspace/job-matching/:id
 *   /dashboard        → /workspace
 *   /                 → /upload
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useResumeStore } from '@/stores/resume'
import { useJobMatchingStore, type JobMatching } from '@/stores/jobMatching'
import PanelShell from './PanelShell.vue'

const router = useRouter()
const resumeStore = useResumeStore()
const jobStore = useJobMatchingStore()

// --- 当前简历展示 ---
const resumeMissing = ref(false)

onMounted(async () => {
  try {
    await resumeStore.fetchMyResumes()
    resumeMissing.value = !resumeStore.hasResume
  } catch {
    resumeMissing.value = !resumeStore.hasResume
  }
})

const currentResume = computed(() => resumeStore.latestResume)

// --- 分析历史列表 ---
const historyList = ref<JobMatching[]>([])
const historyLoading = ref(false)
const historyError = ref('')
const showNewForm = ref(false)

async function loadHistory() {
  historyLoading.value = true
  historyError.value = ''
  deleteConfirmId.value = null
  deletePendingId.value = null
  try {
    historyList.value = await jobStore.listJobMatchings()
  } catch (e: unknown) {
    historyError.value = extractErrorMessage(e, '加载历史记录失败')
  } finally {
    historyLoading.value = false
  }
}

onMounted(loadHistory)

function openHistoryItem(id: string) {
  // P7：跳简历专区 matching 模式（JobMatchingResultPanel 已删除）
  router.push({ path: '/workspace/resume', query: { jobMatchingId: id } })
}

// --- 删除历史记录（两段式确认） ---
const deleteConfirmId = ref<string | null>(null)
const deletePendingId = ref<string | null>(null)
const deleteError = ref<string>('')

function askDeleteHistory(id: string) {
  deleteError.value = ''
  deleteConfirmId.value = id
  deletePendingId.value = null
}

async function confirmDeleteHistory(id: string) {
  if (deletePendingId.value) return
  deletePendingId.value = id
  deleteError.value = ''
  try {
    await jobStore.deleteJobMatching(id)
    historyList.value = historyList.value.filter((j) => j.id !== id)
    deleteConfirmId.value = null
  } catch (e: unknown) {
    deleteError.value = extractErrorMessage(e, '删除失败')
    deleteConfirmId.value = null
  } finally {
    deletePendingId.value = null
  }
}

function startNewMatching() {
  showNewForm.value = true
  // 滚动到面板顶部（PanelShell body 自管理滚动）
  if (typeof document !== 'undefined') {
    const body = document.querySelector('.panel-shell__body')
    if (body) {
      body.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }
}

function cancelNewMatching() {
  showNewForm.value = false
  clearAll('company')
  clearAll('position')
  companyName.value = ''
  positionTitle.value = ''
  uploadError.value = ''
  confirmSameCompany.value = true
  confirmSamePosition.value = true
}

function statusLabel(jm: JobMatching): string {
  switch (jm.status) {
    case 'PENDING': return '排队中'
    case 'EXTRACTING': return '识别中'
    case 'ANALYZING': return '分析中'
    case 'DONE': return '已完成'
    case 'FAILED': return '失败'
    default: return jm.status
  }
}

function statusMeta(jm: JobMatching): { tone: 'ok' | 'warn' | 'live' | 'idle' } {
  switch (jm.status) {
    case 'DONE': return { tone: 'ok' }
    case 'FAILED': return { tone: 'warn' }
    case 'PENDING':
    case 'EXTRACTING':
    case 'ANALYZING':
      return { tone: 'live' }
    default: return { tone: 'idle' }
  }
}

function displayCompanyName(jm: JobMatching): string {
  return jm.company_name?.trim() || '未命名公司'
}

function displayPositionTitle(jm: JobMatching): string {
  return jm.position_title?.trim() || '未命名岗位'
}

function formatHistoryDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return ''
  }
}

// --- PDF 缩略图（PDF 首页转 dataURL） ---
function isPdf(fileType?: string, fileUrl?: string): boolean {
  const t = (fileType ?? '').toLowerCase()
  if (t === 'pdf' || t === 'application/pdf') return true
  const u = (fileUrl ?? '').toLowerCase().split('?')[0]
  return u.endsWith('.pdf')
}

const pdfThumbnailMap = reactive<Record<string, string>>({})
const pdfThumbnailLoadingMap = reactive<Record<string, boolean>>({})
const pdfThumbnailErrorMap = reactive<Record<string, string>>({})

async function loadPdfThumbnail(fileUrl: string): Promise<void> {
  if (pdfThumbnailMap[fileUrl] || pdfThumbnailLoadingMap[fileUrl]) return
  pdfThumbnailLoadingMap[fileUrl] = true
  pdfThumbnailErrorMap[fileUrl] = ''
  try {
    const pdfjs = await import('pdfjs-dist')
    const workerSrcModule: any = await import(
      'pdfjs-dist/build/pdf.worker.min.mjs?url'
    ).catch(() => null)
    const workerSrc =
      workerSrcModule?.default ??
      (pdfjs as any).GlobalWorkerOptions?.workerSrc
    if (workerSrc) {
      ;(pdfjs as any).GlobalWorkerOptions.workerSrc = workerSrc
    }
    const loadingTask = pdfjs.getDocument({ url: fileUrl })
    const pdf = await loadingTask.promise
    const page = await pdf.getPage(1)
    const viewport = page.getViewport({ scale: 1 })
    const targetHeight = 128
    const scale = targetHeight / viewport.height
    const scaledViewport = page.getViewport({ scale })
    const canvas = document.createElement('canvas')
    canvas.width = Math.ceil(scaledViewport.width)
    canvas.height = Math.ceil(scaledViewport.height)
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('Canvas 2D context unavailable')
    await page.render({ canvasContext: ctx, viewport: scaledViewport, canvas }).promise
    pdfThumbnailMap[fileUrl] = canvas.toDataURL('image/png')
    await page.cleanup()
  } catch (e: unknown) {
    const msg =
      e && typeof e === 'object' && 'message' in e
        ? String((e as { message?: unknown }).message ?? e)
        : 'PDF 缩略图生成失败'
    pdfThumbnailErrorMap[fileUrl] = msg
  } finally {
    pdfThumbnailLoadingMap[fileUrl] = false
  }
}

watch(
  () => currentResume.value?.file_url,
  (url) => {
    if (
      url &&
      currentResume.value &&
      isPdf(currentResume.value.file_type, url)
    ) {
      loadPdfThumbnail(url)
    }
  },
  { immediate: true },
)

// --- 上传分组 ---
interface UploadItem {
  file: File
  previewUrl: string
  uploadedKey: string | null
}

const groups = reactive({
  company: { items: [] as UploadItem[] },
  position: { items: [] as UploadItem[] },
})

const companyInputRef = ref<HTMLInputElement | null>(null)
const positionInputRef = ref<HTMLInputElement | null>(null)

const companyName = ref('')
const positionTitle = ref('')

const uploading = ref(false)
const uploadProgress = ref(0)
const uploadStage = ref<
  'idle' | 'requesting-sts' | 'uploading-oss' | 'binding-user' | 'done'
>('idle')
const uploadError = ref('')

const confirmSameCompany = ref(true)
const confirmSamePosition = ref(true)

function pickGroup(which: 'company' | 'position') {
  if (which === 'company') companyInputRef.value?.click()
  else positionInputRef.value?.click()
}

function validateImage(file: File): string | null {
  if (!file.type.startsWith('image/')) {
    return '请上传图片格式的文件（PNG / JPG / JPEG / WebP）'
  }
  if (file.size > 10 * 1024 * 1024) {
    return '图片大小不能超过 10MB'
  }
  return null
}

function handleGroupFiles(which: 'company' | 'position', e: Event) {
  const input = e.target as HTMLInputElement
  const files = input.files ? Array.from(input.files) : []
  for (const file of files) {
    const err = validateImage(file)
    if (err) {
      uploadError.value = err
      continue
    }
    groups[which].items.push({
      file,
      previewUrl: URL.createObjectURL(file),
      uploadedKey: null,
    })
    uploadError.value = ''
  }
  input.value = ''
}

function removeItem(which: 'company' | 'position', idx: number) {
  const item = groups[which].items[idx]
  if (item?.previewUrl) URL.revokeObjectURL(item.previewUrl)
  groups[which].items.splice(idx, 1)
}

function clearAll(which: 'company' | 'position') {
  for (const item of groups[which].items) {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
  }
  groups[which].items = []
}

function totalImageCount(): number {
  return groups.company.items.length + groups.position.items.length
}

function extractErrorMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as {
      response?: { status?: number; data?: { message?: string; detail?: unknown } }
    }
    const status = err.response?.status
    const data = err.response?.data
    const detail =
      data?.message ??
      (data?.detail
        ? typeof data.detail === 'string'
          ? data.detail
          : JSON.stringify(data.detail)
        : null) ??
      fallback
    return status ? `[${status}] ${detail}` : detail
  }
  if (e instanceof Error) return e.message
  return fallback
}

async function uploadOne(
  which: 'company' | 'position',
  idx: number,
): Promise<string> {
  const item = groups[which].items[idx]
  const suffix = item.file.name.split('.').pop() || 'png'
  const cred = await jobStore.requestStsCredential(suffix)
  await jobStore.putObjectToOss(cred, item.file)
  item.uploadedKey = cred.key_prefix
  return cred.key_prefix
}

async function submit() {
  uploadError.value = ''
  if (!resumeStore.hasResume || !currentResume.value) {
    uploadError.value = '请先上传简历，再做岗位匹配'
    return
  }
  if (totalImageCount() === 0) {
    uploadError.value = '请至少上传一张公司或岗位截图'
    return
  }
  if (groups.company.items.length > 1 && !confirmSameCompany.value) {
    uploadError.value = '公司区有多张截图，请确认它们都属于同一家公司'
    return
  }
  if (groups.position.items.length > 1 && !confirmSamePosition.value) {
    uploadError.value = '岗位区有多张截图，请确认它们都属于同一个岗位'
    return
  }
  const trimmedCompany = companyName.value.trim()
  const trimmedPosition = positionTitle.value.trim()
  if (!trimmedCompany) {
    uploadError.value = '请填写公司名称'
    return
  }
  if (!trimmedPosition) {
    uploadError.value = '请填写岗位名称'
    return
  }

  uploading.value = true
  uploadProgress.value = 0
  uploadStage.value = 'requesting-sts'
  try {
    const allItems: { which: 'company' | 'position'; idx: number }[] = [
      ...groups.company.items.map((_, idx) => ({ which: 'company' as const, idx })),
      ...groups.position.items.map((_, idx) => ({ which: 'position' as const, idx })),
    ]

    const keys: string[] = []
    for (let i = 0; i < allItems.length; i++) {
      const ref = allItems[i]
      const already = groups[ref.which].items[ref.idx].uploadedKey
      if (already) {
        keys.push(already)
      } else {
        uploadStage.value = 'uploading-oss'
        const key = await uploadOne(ref.which, ref.idx)
        keys.push(key)
      }
      uploadProgress.value = Math.round(((i + 1) / allItems.length) * 100)
    }

    uploadStage.value = 'binding-user'
    const primaryKey = keys[0]
    const jm = await jobStore.createJobMatching(currentResume.value.id, primaryKey, {
      jobImageKeys: keys,
      companyName: trimmedCompany,
      positionTitle: trimmedPosition,
    })

    uploadStage.value = 'done'
    // P7：上传完成跳简历专区 matching 模式继续流程（JobMatchingResultPanel 已删除）
    router.push({ path: '/workspace/resume', query: { jobMatchingId: jm.id } })
  } catch (e) {
    uploadError.value = extractErrorMessage(e, '上传失败，请重试')
  } finally {
    uploading.value = false
  }
}

function goUploadResume() {
  router.push('/upload')
}

// 清理本地预览 URL
onBeforeUnmount(() => {
  for (const item of groups.company.items) URL.revokeObjectURL(item.previewUrl)
  for (const item of groups.position.items) URL.revokeObjectURL(item.previewUrl)
})

// —— 给 header-actions 用的 mini stats ——
const heroStats = computed(() => {
  const done = historyList.value.filter((j) => j.status === 'DONE').length
  return {
    total: historyList.value.length,
    done,
    hasResume: !!currentResume.value,
    shots: totalImageCount(),
  }
})

const stageLabel = computed(() => {
  switch (uploadStage.value) {
    case 'requesting-sts': return '正在请求上传凭证…'
    case 'uploading-oss': return `正在上传到 OSS（${uploadProgress.value}%）`
    case 'binding-user': return '正在创建匹配记录…'
    case 'done': return '完成'
    default: return ''
  }
})
</script>

<template>
  <PanelShell
    title="岗位匹配"
    subtitle="Job Matching · 上传与历史"
    index-label="§ 02"
    back-to="/workspace"
    :body-fill="false"
  >
    <template #header-actions>
      <div class="jm-stats">
        <span class="jm-stat">
          <span class="mono-tag jm-stat-label">历史</span>
          <span class="jm-stat-val">{{ String(heroStats.total).padStart(2, '0') }}</span>
        </span>
        <span class="jm-stat">
          <span class="mono-tag jm-stat-label">已完成</span>
          <span class="jm-stat-val">{{ String(heroStats.done).padStart(2, '0') }}</span>
        </span>
        <button
          v-if="!resumeMissing && !showNewForm"
          class="btn btn-primary jm-new-btn"
          type="button"
          @click="startNewMatching"
        >
          + 新建匹配 <span class="arrow">→</span>
        </button>
      </div>
    </template>

    <!-- ===== 无简历：禁用整个匹配入口 ===== -->
    <section v-if="resumeMissing" class="state-card sticker-sm">
      <span class="mono-tag-accent mono-tag">§ Notice</span>
      <h2 class="state-title font-display">尚未上传 <em>简历</em></h2>
      <p class="state-desc">你还没有上传简历，无法进行岗位匹配。请先前往上传 PDF 简历。</p>
      <button class="btn btn-primary" @click="goUploadResume">
        去上传简历 <span class="arrow">↑</span>
      </button>
    </section>

    <!-- ===== 历史列表（有简历 + 未展开新建表单） ===== -->
    <section v-else-if="!showNewForm" class="jm-section">
      <header class="sec-head">
        <h2 class="sec-title font-display">匹配 <em>历史</em></h2>
        <span class="mono-tag sec-desc">{{ historyList.length }} 条 · {{ historyList.filter(j => j.status === 'DONE').length }} 已完成</span>
      </header>

      <div v-if="historyLoading" class="state-card sticker-sm">
        <span class="mono-tag-accent mono-tag">§ Loading</span>
        <p class="state-desc">
          <span class="loading-dot"></span>
          正在加载历史记录…
        </p>
      </div>

      <div v-else-if="historyError" class="banner banner-error">
        <span class="banner-dot"></span>
        <span class="banner-text">{{ historyError }}</span>
        <button class="btn btn-ghost banner-btn" @click="loadHistory">重试 <span class="arrow">↻</span></button>
      </div>

      <div v-else-if="historyList.length === 0" class="state-card sticker-sm">
        <span class="mono-tag-accent mono-tag">§ Empty</span>
        <h2 class="state-title font-display">暂无 <em>匹配记录</em></h2>
        <p class="state-desc">点右上角「+ 新建匹配」开始第一次分析。</p>
        <button class="btn btn-primary" @click="startNewMatching">
          + 新建匹配 <span class="arrow">→</span>
        </button>
      </div>

      <div v-else>
        <div v-if="deleteError" class="banner banner-error">
          <span class="banner-dot"></span>
          <span class="banner-text">{{ deleteError }}</span>
          <button class="banner-x" @click="deleteError = ''">×</button>
        </div>

        <ul class="history-list">
          <li
            v-for="jm in historyList"
            :key="jm.id"
            class="history-row"
            :class="{ 'is-confirm': deleteConfirmId === jm.id }"
            @click="openHistoryItem(jm.id)"
          >
            <!-- 缩略图 -->
            <div class="history-thumb">
              <img
                v-if="jm.job_image_url"
                :src="jm.job_image_url"
                :alt="`${displayCompanyName(jm)} ${displayPositionTitle(jm)}`"
              />
              <span v-else class="mono-tag">IMG</span>
            </div>

            <!-- 公司 · 岗位 -->
            <div class="history-info">
              <p class="history-title">
                <span class="history-company">{{ displayCompanyName(jm) }}</span>
                <span class="history-divider mono-tag">·</span>
                <span class="history-position">{{ displayPositionTitle(jm) }}</span>
              </p>
              <p class="history-meta mono-tag">
                § {{ String(jm.id).slice(0, 8) }} · {{ formatHistoryDate(jm.created_at) }}
              </p>
            </div>

            <!-- 状态徽章 -->
            <span :class="['history-status', `tone-${statusMeta(jm).tone}`]">
              <span class="history-status-dot"></span>
              <span class="mono-tag">{{ statusLabel(jm) }}</span>
            </span>

            <!-- 分数 -->
            <span v-if="jm.status === 'DONE' && jm.match_score != null" class="history-score">
              <span class="mono-tag">SCORE</span>
              <span class="history-score-num font-display">{{ jm.match_score }}</span>
            </span>
            <span v-else class="history-score is-empty mono-tag">— —</span>

            <!-- 删除按钮（两段式确认） -->
            <button
              v-if="deleteConfirmId !== jm.id"
              class="history-del"
              title="删除这条匹配记录"
              @click.stop="askDeleteHistory(jm.id)"
            >
              <span class="mono-tag">删除</span>
            </button>
            <button
              v-else
              class="history-del is-confirm"
              :disabled="deletePendingId === jm.id"
              @click.stop="confirmDeleteHistory(jm.id)"
            >
              <span class="mono-tag">{{ deletePendingId === jm.id ? '删除中…' : '再次点击确认删除' }}</span>
            </button>

            <span class="history-arrow">→</span>
          </li>
        </ul>
      </div>
    </section>

    <!-- ===== 新建表单 ===== -->
    <template v-else>
      <!-- 当前简历 -->
      <section v-if="currentResume" class="jm-section">
        <header class="sec-head">
          <span class="ix mono-tag-accent mono-tag">01</span>
          <h2 class="sec-title font-display">当前 <em>简历</em></h2>
          <span class="mono-tag sec-desc">Resume · Active</span>
        </header>

        <div class="resume-card sticker-sm">
          <div class="resume-thumb">
            <img
              v-if="
                currentResume.file_url &&
                (
                  !isPdf(currentResume.file_type, currentResume.file_url) ||
                  pdfThumbnailMap[currentResume.file_url]
                )
              "
              :src="
                isPdf(currentResume.file_type, currentResume.file_url)
                  ? pdfThumbnailMap[currentResume.file_url]
                  : currentResume.file_url
              "
              :alt="`简历 ${currentResume.id}`"
            />
            <span
              v-else-if="
                currentResume.file_url &&
                isPdf(currentResume.file_type, currentResume.file_url) &&
                pdfThumbnailLoadingMap[currentResume.file_url]
              "
              class="mono-tag"
            >渲染中…</span>
            <a
              v-else-if="currentResume.file_url"
              :href="currentResume.file_url"
              target="_blank"
              rel="noopener"
              class="resume-thumb-link mono-tag"
              :title="pdfThumbnailErrorMap[currentResume.file_url] || ''"
            >
              <span class="resume-thumb-pdf">PDF</span>
              <span>点击预览</span>
            </a>
            <span v-else class="mono-tag">PDF</span>
          </div>

          <div class="resume-info">
            <p class="resume-id font-display">简历 <em>#{{ currentResume.id.slice(-8) }}</em></p>
            <p class="resume-meta mono-tag">
              {{ currentResume.file_type.toUpperCase() }}
              · {{ (currentResume.file_size / 1024).toFixed(1) }} KB
              <a
                v-if="currentResume.file_url"
                :href="currentResume.file_url"
                target="_blank"
                rel="noopener"
                class="resume-link"
              >新标签打开 ↗</a>
            </p>
            <p v-if="currentResume.status" class="resume-status mono-tag">
              STATUS · {{ currentResume.status }}
            </p>
          </div>
        </div>
      </section>

      <!-- 上传分组：公司 + 岗位 -->
      <section class="jm-section">
        <header class="sec-head">
          <span class="ix mono-tag-accent mono-tag">02</span>
          <h2 class="sec-title font-display">上传 <em>截图</em></h2>
          <span class="mono-tag sec-desc">公司 + 岗位 · 多张支持</span>
          <button class="sec-head-btn" @click="cancelNewMatching">
            <span class="mono-tag">× CANCEL</span>
          </button>
        </header>

        <div class="upload-grid">
          <!-- 公司区 -->
          <div class="upload-zone sticker-sm">
            <header class="upload-zone-head">
              <span class="mono-tag-accent mono-tag">§ Company</span>
              <span class="upload-zone-title font-display">公司 <em>区</em></span>
              <span class="mono-tag">{{ groups.company.items.length }} 张</span>
            </header>

            <div class="dropzone" @click="pickGroup('company')">
              <input
                ref="companyInputRef"
                type="file"
                accept="image/*"
                multiple
                class="hidden"
                @change="(e) => handleGroupFiles('company', e)"
              />
              <div class="dropzone-icon">+</div>
              <p class="dropzone-title">点击选择公司截图</p>
              <p class="dropzone-sub mono-tag">公司名 · Logo · 官网 · 介绍页</p>
            </div>

            <label v-if="groups.company.items.length > 1" class="upload-confirm">
              <input v-model="confirmSameCompany" type="checkbox" />
              <span class="mono-tag">确认以上截图都属于同一家公司</span>
            </label>

            <ul v-if="groups.company.items.length" class="upload-list">
              <li v-for="(item, idx) in groups.company.items" :key="idx" class="upload-item">
                <img :src="item.previewUrl" alt="公司截图预览" class="upload-thumb" />
                <div class="upload-item-info">
                  <p class="upload-item-name">{{ item.file.name }}</p>
                  <p class="upload-item-meta mono-tag">{{ (item.file.size / 1024).toFixed(1) }} KB</p>
                </div>
                <button class="upload-item-del" :disabled="uploading" @click="removeItem('company', idx)">×</button>
              </li>
              <li v-if="!uploading">
                <button class="upload-clear mono-tag" @click="clearAll('company')">× 清空公司区</button>
              </li>
            </ul>
          </div>

          <!-- 岗位区 -->
          <div class="upload-zone sticker-sm">
            <header class="upload-zone-head">
              <span class="mono-tag-accent mono-tag">§ Position</span>
              <span class="upload-zone-title font-display">岗位 <em>区</em></span>
              <span class="mono-tag">{{ groups.position.items.length }} 张</span>
            </header>

            <div class="dropzone" @click="pickGroup('position')">
              <input
                ref="positionInputRef"
                type="file"
                accept="image/*"
                multiple
                class="hidden"
                @change="(e) => handleGroupFiles('position', e)"
              />
              <div class="dropzone-icon">+</div>
              <p class="dropzone-title">点击选择岗位截图</p>
              <p class="dropzone-sub mono-tag">JD 详情 · 职责 · 要求 · 薪资</p>
            </div>

            <label v-if="groups.position.items.length > 1" class="upload-confirm">
              <input v-model="confirmSamePosition" type="checkbox" />
              <span class="mono-tag">确认以上截图都属于同一个岗位</span>
            </label>

            <ul v-if="groups.position.items.length" class="upload-list">
              <li v-for="(item, idx) in groups.position.items" :key="idx" class="upload-item">
                <img :src="item.previewUrl" alt="岗位截图预览" class="upload-thumb" />
                <div class="upload-item-info">
                  <p class="upload-item-name">{{ item.file.name }}</p>
                  <p class="upload-item-meta mono-tag">{{ (item.file.size / 1024).toFixed(1) }} KB</p>
                </div>
                <button class="upload-item-del" :disabled="uploading" @click="removeItem('position', idx)">×</button>
              </li>
              <li v-if="!uploading">
                <button class="upload-clear mono-tag" @click="clearAll('position')">× 清空岗位区</button>
              </li>
            </ul>
          </div>
        </div>
      </section>

      <!-- 公司名 + 岗位名 -->
      <section class="jm-section">
        <header class="sec-head">
          <span class="ix mono-tag-accent mono-tag">03</span>
          <h2 class="sec-title font-display">标识 <em>信息</em></h2>
          <span class="mono-tag sec-desc">Company · Position · Required</span>
        </header>

        <div class="meta-grid">
          <label class="meta-field">
            <span class="meta-label mono-tag">公司名称 <span class="meta-req">*</span></span>
            <input
              v-model="companyName"
              type="text"
              placeholder="如：阿里巴巴"
              :disabled="uploading"
              maxlength="100"
              required
              class="meta-input"
            />
          </label>
          <label class="meta-field">
            <span class="meta-label mono-tag">岗位名称 <span class="meta-req">*</span></span>
            <input
              v-model="positionTitle"
              type="text"
              placeholder="如：高级前端工程师"
              :disabled="uploading"
              maxlength="100"
              required
              class="meta-input"
            />
          </label>
        </div>
      </section>

      <!-- 提交 + 进度 -->
      <section class="jm-section submit-section">
        <div class="submit-row">
          <div class="submit-meta">
            <span class="mono-tag-accent mono-tag">Submit</span>
            <p class="submit-summary">
              共 <em>{{ totalImageCount() }}</em> 张截图待上传
              <span v-if="totalImageCount() === 0" class="submit-warn">（请先选择截图）</span>
            </p>
          </div>
          <button
            :disabled="
              uploading ||
              totalImageCount() === 0 ||
              !companyName.trim() ||
              !positionTitle.trim()
            "
            class="btn btn-primary btn-lg"
            @click="submit"
          >
            <span v-if="uploading" class="btn-spin"></span>
            <span v-else>▶</span>
            <span>{{ uploading ? '上传中…' : '开始分析' }} <span class="arrow">→</span></span>
          </button>
        </div>

        <div v-if="uploading" class="submit-progress">
          <div class="progress-bar">
            <div class="progress-fill" :style="{ width: `${uploadProgress}%` }"></div>
          </div>
          <p class="progress-text mono-tag">{{ stageLabel }}</p>
        </div>

        <p v-if="uploadError" class="submit-error mono-tag">⚠ {{ uploadError }}</p>
      </section>
    </template>
  </PanelShell>
</template>

<style scoped>
/* ===== PanelShell header-actions 紧凑统计区 ===== */
.jm-stats {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.jm-stat {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper-warm);
}
.jm-stat-label {
  color: var(--gray-mid);
  font-size: 10px;
  letter-spacing: 0.15em;
}
.jm-stat-val {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
}
.jm-new-btn {
  padding: 6px 14px;
  font-size: 11px;
}
.jm-new-btn .arrow {
  font-family: var(--font-display);
}

/* ===== 主区段间距（PanelShell body 自管理 padding） ===== */
.jm-section {
  margin-bottom: 56px;
}
.jm-section:last-child {
  margin-bottom: 0;
}

/* —— section header —— */
.sec-head {
  display: flex;
  align-items: baseline;
  gap: 14px;
  margin-bottom: 22px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
  flex-wrap: wrap;
}
.sec-title {
  flex: 1;
  margin: 0;
  font-size: clamp(22px, 2.4vw, 30px);
  font-weight: 500;
  letter-spacing: -0.025em;
  color: var(--ink);
  line-height: 1;
}
.sec-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.sec-desc { color: var(--muted); }
.sec-head-btn {
  background: transparent;
  border: none;
  color: var(--muted);
  cursor: pointer;
  padding: 0;
  transition: color .2s ease;
}
.sec-head-btn:hover { color: var(--accent); }

/* —— state card —— */
.state-card {
  max-width: 520px;
  margin: 0 auto;
  padding: 36px 36px 32px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  gap: 14px;
  align-items: flex-start;
}
.state-title {
  font-size: 26px;
  font-weight: 600;
  letter-spacing: -0.025em;
  color: var(--ink);
  margin: 0;
  line-height: 1.15;
}
.state-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.state-desc {
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0;
}
.loading-dot {
  display: inline-block;
  width: 6px; height: 6px;
  border-radius: 50%;
  background: var(--accent);
  margin-right: 6px;
  vertical-align: middle;
  animation: pulse 1.2s ease-in-out infinite;
}

/* —— banner —— */
.banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 18px;
  border: 1px solid var(--line);
  border-left-width: 3px;
  border-radius: 4px;
  background: var(--bg);
  margin-bottom: 18px;
}
.banner-error { border-left-color: #c0392b; background: rgba(192, 57, 43, .04); }
.banner-dot {
  display: inline-block;
  width: 8px; height: 8px;
  border-radius: 50%;
  background: #c0392b;
  flex-shrink: 0;
}
.banner-text { flex: 1; font-size: 12px; color: var(--ink); }
.banner-btn { padding: 6px 12px; }
.banner-x {
  background: transparent;
  border: none;
  color: var(--muted);
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
  padding: 4px;
}
.banner-x:hover { color: var(--ink); }

/* —— history list —— */
.history-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.history-row {
  display: grid;
  grid-template-columns: 48px 1fr auto auto auto auto 16px;
  gap: 16px;
  align-items: center;
  padding: 14px 18px;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 4px;
  cursor: pointer;
  transition: border-color .2s ease, transform .2s ease, box-shadow .2s ease;
}
.history-row:hover {
  border-color: var(--ink);
  transform: translate(-1px, -1px);
  box-shadow: 4px 4px 0 var(--ink);
}
.history-row.is-confirm {
  border-color: #c0392b;
  background: rgba(192, 57, 43, .03);
}
.history-thumb {
  width: 48px; height: 48px;
  border: 1px solid var(--line);
  border-radius: 4px;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-deep);
  flex-shrink: 0;
}
.history-thumb img { width: 100%; height: 100%; object-fit: cover; }
.history-thumb .mono-tag { color: var(--muted); font-size: 9px; }

.history-info { min-width: 0; }
.history-title {
  margin: 0 0 2px;
  font-size: 14px;
  font-weight: 500;
  color: var(--ink);
  display: flex;
  align-items: baseline;
  gap: 8px;
  white-space: nowrap;
  overflow: hidden;
}
.history-company { font-weight: 600; }
.history-divider { color: var(--muted); }
.history-position { color: var(--ink-soft); }
.history-meta { font-size: 10px; color: var(--muted); margin: 0; }

.history-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
}
.history-status-dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  background: var(--muted);
}
.tone-ok {
  border-color: rgba(14, 124, 102, .35);
  background: rgba(14, 124, 102, .08);
  color: #0E7C66;
}
.tone-ok .history-status-dot { background: #0E7C66; }
.tone-warn {
  border-color: rgba(192, 57, 43, .35);
  background: rgba(192, 57, 43, .08);
  color: #c0392b;
}
.tone-warn .history-status-dot { background: #c0392b; }
.tone-live {
  border-color: rgba(230, 74, 31, .35);
  background: rgba(230, 74, 31, .08);
  color: var(--accent);
}
.tone-live .history-status-dot {
  background: var(--accent);
  animation: pulse 1.4s ease-in-out infinite;
}
.tone-idle { color: var(--muted); }

.history-score {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  min-width: 56px;
}
.history-score .mono-tag {
  font-size: 9px;
  color: var(--muted);
  letter-spacing: 0.2em;
}
.history-score-num {
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.03em;
  color: var(--accent);
  line-height: 1;
}
.history-score.is-empty {
  font-size: 14px;
  color: var(--muted);
  letter-spacing: 0.3em;
}

.history-del {
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 6px 10px;
  cursor: pointer;
  color: var(--muted);
  transition: all .2s ease;
}
.history-del:hover {
  border-color: #c0392b;
  color: #c0392b;
}
.history-del.is-confirm {
  background: #c0392b;
  border-color: #c0392b;
  color: #fff;
}
.history-del.is-confirm:hover {
  background: #a93226;
}
.history-del.is-confirm .mono-tag {
  color: #fff !important;
}

.history-arrow {
  font-size: 16px;
  color: var(--muted);
  text-align: right;
}
.history-row:hover .history-arrow {
  color: var(--accent);
}

/* 响应式：面板宽度较窄时历史行重排为多行（保留 v2 行为） */
@media (max-width: 880px) {
  .history-row {
    grid-template-columns: 48px 1fr auto;
    grid-template-areas:
      "thumb info status"
      "score score del"
      "arrow arrow arrow";
    row-gap: 10px;
  }
  .history-thumb { grid-area: thumb; }
  .history-info { grid-area: info; }
  .history-status { grid-area: status; justify-self: end; }
  .history-score { grid-area: score; align-items: flex-start; }
  .history-del { grid-area: del; }
  .history-arrow { grid-area: arrow; text-align: right; display: block; }
}

/* —— resume card —— */
.resume-card {
  display: flex;
  align-items: flex-start;
  gap: 24px;
  padding: 24px 28px;
  background: var(--bg);
  border: 1px solid var(--ink);
}
@media (max-width: 600px) {
  .resume-card { flex-direction: column; gap: 16px; padding: 18px 20px; }
}
.resume-thumb {
  width: 96px; height: 128px;
  border: 1px solid var(--line);
  border-radius: 4px;
  overflow: hidden;
  background: var(--bg-deep);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.resume-thumb img { width: 100%; height: 100%; object-fit: cover; }
.resume-thumb .mono-tag {
  font-size: 10px;
  color: var(--muted);
}
.resume-thumb-link {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  color: var(--muted);
  text-decoration: none;
}
.resume-thumb-link:hover { color: var(--accent); }
.resume-thumb-pdf {
  display: inline-block;
  padding: 4px 10px;
  border-radius: 4px;
  background: var(--accent);
  color: #fff;
  font-weight: 700;
}
.resume-info { flex: 1; min-width: 0; }
.resume-id {
  margin: 0 0 8px;
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.resume-id em {
  font-family: var(--font-display);
  font-style: italic;
  color: var(--accent);
  font-weight: 400;
}
.resume-meta {
  font-size: 11px;
  color: var(--muted);
  margin: 0 0 6px;
}
.resume-link {
  color: var(--accent);
  text-decoration: none;
  margin-left: 8px;
}
.resume-link:hover { text-decoration: underline; }
.resume-status {
  font-size: 10.5px;
  color: var(--accent);
  margin: 4px 0 0;
}

/* —— upload zones —— */
.upload-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 24px;
}
@media (max-width: 600px) {
  .upload-grid { grid-template-columns: 1fr; gap: 16px; }
}

.upload-zone {
  background: var(--bg);
  border: 1px solid var(--ink);
  padding: 22px 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
@media (max-width: 600px) {
  .upload-zone { padding: 18px 20px; }
}
.upload-zone-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.upload-zone-title {
  flex: 1;
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1;
}
.upload-zone-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.upload-zone-head .mono-tag { color: var(--muted); }

.dropzone {
  border: 2px dashed var(--line);
  border-radius: 4px;
  padding: 32px 20px;
  text-align: center;
  cursor: pointer;
  transition: border-color .2s ease, background .2s ease;
  background: var(--bg);
}
.dropzone:hover {
  border-color: var(--accent);
  background: rgba(230, 74, 31, .03);
}
.dropzone-icon {
  width: 36px; height: 36px;
  margin: 0 auto 8px;
  border: 1px solid var(--ink);
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 500;
  color: var(--accent);
  font-family: var(--font-display);
}
.dropzone-title {
  margin: 0 0 4px;
  font-size: 14px;
  font-weight: 500;
  color: var(--ink);
}
.dropzone-sub {
  font-size: 10.5px;
  color: var(--muted);
  margin: 0;
}

.upload-confirm {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: rgba(184, 144, 72, .06);
  border: 1px solid rgba(184, 144, 72, .25);
  border-radius: 4px;
  color: #B89048;
  cursor: pointer;
}
.upload-confirm .mono-tag {
  color: #B89048;
  font-size: 10.5px;
}
.upload-confirm input { accent-color: var(--accent); }

.upload-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.upload-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 12px;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 4px;
}
.upload-thumb {
  width: 56px; height: 56px;
  object-fit: cover;
  border: 1px solid var(--line);
  border-radius: 4px;
  flex-shrink: 0;
}
.upload-item-info { flex: 1; min-width: 0; }
.upload-item-name {
  margin: 0 0 2px;
  font-size: 12px;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.upload-item-meta {
  font-size: 10px;
  color: var(--muted);
  margin: 0;
}
.upload-item-del {
  width: 28px; height: 28px;
  border: 1px solid var(--line);
  background: transparent;
  border-radius: 50%;
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
  color: var(--muted);
  transition: all .2s ease;
}
.upload-item-del:hover:not(:disabled) {
  border-color: #c0392b;
  color: #c0392b;
}
.upload-item-del:disabled { opacity: .3; cursor: not-allowed; }
.upload-clear {
  background: transparent;
  border: none;
  padding: 6px 0;
  cursor: pointer;
  color: var(--muted);
  font-size: 10.5px;
  transition: color .2s ease;
}
.upload-clear:hover { color: var(--accent); }

/* —— meta fields —— */
.meta-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
@media (max-width: 600px) {
  .meta-grid { grid-template-columns: 1fr; }
}
.meta-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.meta-label {
  font-size: 10.5px;
  color: var(--muted);
}
.meta-req { color: var(--accent); font-weight: 700; }
.meta-input {
  font-family: inherit;
  font-size: 13px;
  color: var(--ink);
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 10px 14px;
  outline: none;
  transition: border-color .2s ease;
}
.meta-input::placeholder { color: var(--muted); }
.meta-input:focus { border-color: var(--accent); }
.meta-input:disabled { opacity: .5; cursor: not-allowed; }

/* —— submit —— */
.submit-section {
  background: var(--bg);
  border: 1px solid var(--ink);
  padding: 24px 28px;
}
@media (max-width: 600px) {
  .submit-section { padding: 18px 20px; }
}
.submit-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.submit-meta { display: flex; flex-direction: column; gap: 6px; }
.submit-summary {
  margin: 0;
  font-size: 13px;
  color: var(--ink);
}
.submit-summary em {
  font-family: var(--font-display);
  font-style: italic;
  font-weight: 500;
  color: var(--accent);
}
.submit-warn { color: #B89048; margin-left: 8px; }

.btn-lg { padding: 14px 28px; font-size: 12px; }
.btn-spin {
  display: inline-block;
  width: 12px; height: 12px;
  border: 2px solid rgba(255, 255, 255, .35);
  border-top-color: #fff;
  border-radius: 50%;
  animation: spin .8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

.submit-progress { margin-top: 18px; }
.progress-bar {
  width: 100%;
  height: 4px;
  background: var(--line);
  border-radius: 2px;
  overflow: hidden;
}
.progress-fill {
  height: 100%;
  background: var(--accent);
  transition: width .2s ease;
}
.progress-text {
  margin: 8px 0 0;
  font-size: 10.5px;
  color: var(--muted);
}
.submit-error {
  margin: 12px 0 0;
  font-size: 12px;
  color: #c0392b;
}

/* utilities */
.hidden { display: none !important; }

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .6; transform: scale(.85); }
}
</style>
