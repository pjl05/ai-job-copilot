<script setup lang="ts">
/**
 * UploadPage — v3 简历上传页（支持 Word .docx 与 PDF）
 *
 * - docx：直接上传 → 后端 python-docx 抽文本 → LLM 解析 → 工作台
 * - pdf：上传 PDF + 可选证件照 → 后端 PyMuPDF 抽文本 → LLM 解析 →
 *       docx_builder 重建一份模板化 .docx → 工作台
 *   PDF 上传时会提示"由于后面的分析与岗位匹配会将你的 PDF 转换成 Word，
 *   样式会变化，但内容不会变化，请你提供需要放在简历中的证件照"。
 *
 * 流程：拖拽/选择 → OSS 直传 → POST /resumes（后端提取+解析+重建）→ 跳转工作区
 */
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useResumeStore } from '@/stores/resume'

const router = useRouter()
const resumeStore = useResumeStore()

// —— 文件 & 上传状态 ——
const selectedFile = ref<File | null>(null)
const isPdf = ref(false)
const isDragging = ref(false)
const stage = ref<
  'idle' | 'uploading' | 'parsing' | 'pdf-rebuilding' | 'done' | 'error'
>('idle')
const uploadProgress = ref(0)
const errorMsg = ref('')

// —— 证件照（仅 PDF 模式）——
const photoFile = ref<File | null>(null)
const photoUploading = ref(false)
const photoProgress = ref(0)
const photoUrl = ref<string | null>(null)

const MAX_SIZE = 10 * 1024 * 1024 // 10MB
const PHOTO_MAX_SIZE = 5 * 1024 * 1024 // 5MB

const isBusy = computed(
  () =>
    stage.value === 'uploading' ||
    stage.value === 'parsing' ||
    stage.value === 'pdf-rebuilding' ||
    photoUploading.value,
)

// —— 文件选择 & 校验 ——
// 2026-09-01: PDF 上传需要二次确认 —— 系统会先把 PDF 转 Word，版式可能失真，
// 用户确认后才会真正走 PDF 路径。docx 无需确认。
const pdfConfirmVisible = ref(false)
const pendingPdfFile = ref<File | null>(null)

function pickFile(file: File) {
  errorMsg.value = ''
  const name = file.name.toLowerCase()
  if (!name.endsWith('.docx') && !name.endsWith('.pdf')) {
    errorMsg.value = '仅支持 .docx (Word) 或 .pdf 格式，请转换后上传'
    return
  }
  if (file.type === 'application/msword') {
    errorMsg.value = '不支持 .doc 旧格式，请另存为 .docx 后上传'
    return
  }
  if (file.size > MAX_SIZE) {
    errorMsg.value = '文件超过 10MB 限制，请精简后上传'
    return
  }
  // PDF 需要二次确认：暂存文件并弹窗，让用户在「继续 PDF」与「返回上传 Word」之间选择
  if (name.endsWith('.pdf')) {
    pendingPdfFile.value = file
    pdfConfirmVisible.value = true
    return
  }
  acceptDocx(file)
}

function acceptDocx(file: File) {
  selectedFile.value = file
  isPdf.value = false
  photoFile.value = null
  photoUrl.value = null
}

function confirmPdfContinue() {
  if (!pendingPdfFile.value) return
  const file = pendingPdfFile.value
  pendingPdfFile.value = null
  pdfConfirmVisible.value = false
  selectedFile.value = file
  isPdf.value = true
  photoFile.value = null
  photoUrl.value = null
}

function confirmPdfCancel() {
  pendingPdfFile.value = null
  pdfConfirmVisible.value = false
  // selectedFile / isPdf 保持不变（用户已选 docx 或为空时不受影响）
}

function onFileInput(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files && input.files[0]) {
    pickFile(input.files[0])
  }
}

function onDrop(e: DragEvent) {
  isDragging.value = false
  if (e.dataTransfer?.files && e.dataTransfer.files[0]) {
    pickFile(e.dataTransfer.files[0])
  }
}

function onDragOver() {
  isDragging.value = true
}

function onDragLeave() {
  isDragging.value = false
}

// —— 证件照选择 & 上传 ——
function pickPhoto() {
  if (!isPdf.value) return
  const input = document.getElementById('photo-input') as HTMLInputElement | null
  input?.click()
}

function onPhotoInput(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (!file.type.startsWith('image/')) {
    errorMsg.value = '证件照请上传图片文件（JPG / PNG）'
    input.value = ''
    return
  }
  if (file.size > PHOTO_MAX_SIZE) {
    errorMsg.value = '证件照不能超过 5MB'
    input.value = ''
    return
  }
  photoFile.value = file
  errorMsg.value = ''
}

function skipPhoto() {
  photoFile.value = null
  photoUrl.value = null
}

async function uploadPhoto(): Promise<string | null> {
  if (!photoFile.value || photoUrl.value) return photoUrl.value
  photoUploading.value = true
  photoProgress.value = 0
  try {
    const suffix = photoFile.value.name.split('.').pop() || 'jpg'
    const cred = await resumeStore.requestStsCredential(suffix, 'avatars')
    await resumeStore.putObjectToOss(cred, photoFile.value, (p) => {
      photoProgress.value = p
    })
    photoUrl.value = `${cred.endpoint}/${cred.key_prefix}`
    return photoUrl.value
  } catch (e: unknown) {
    const msg = (e as { response?: { data?: { message?: string } } }).response?.data?.message
    throw new Error(msg || '证件照上传失败')
  } finally {
    photoUploading.value = false
  }
}

// —— 上传 & 解析主流程 ——
async function startUpload() {
  if (!selectedFile.value || isBusy.value) return
  stage.value = 'uploading'
  uploadProgress.value = 0
  errorMsg.value = ''

  try {
    // 1. PDF → 上传前先把证件照上传了（拿 photoUrl 一起进 create_resume）
    let photoUrlValue: string | null = null
    if (isPdf.value && photoFile.value) {
      try {
        photoUrlValue = await uploadPhoto()
      } catch (e: unknown) {
        stage.value = 'error'
        errorMsg.value = e instanceof Error ? e.message : '证件照上传失败'
        return
      }
    }

    // 2. 主文件 → 请求 OSS 上传凭证
    const suffix = isPdf.value ? 'pdf' : 'docx'
    const cred = await resumeStore.requestStsCredential(suffix)

    // 3. 直传 OSS
    await resumeStore.putObjectToOss(cred, selectedFile.value, (p) => {
      uploadProgress.value = p
    })

    // 4. 创建简历记录（PDF 路径额外带 photoKey + source）
    stage.value = 'parsing'
    const mimeType = isPdf.value
      ? 'application/pdf'
      : 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

    const photoKey = photoUrlValue
      ? photoUrlValue.replace(`${cred.endpoint}/`, '')
      : undefined

    await resumeStore.createResumeRecord(
      cred.key_prefix,
      mimeType,
      selectedFile.value.size,
      {
        source: isPdf.value ? 'pdf_upload' : 'upload',
        photoKey,
      },
    )

    // 5. PDF 会在后端同步完成 LibreOffice PDF→DOCX 转换（路线 A），
    //    此处只是给用户展示"PDF 转 Word 中"的状态文案，避免文案闪屏。
    if (isPdf.value) {
      stage.value = 'pdf-rebuilding'
      await new Promise((r) => setTimeout(r, 1500))
    }

    // 6. 解析/重建完成 → 跳转面板墙（系统主界面）
    stage.value = 'done'
    await resumeStore.fetchMyResumes()
    router.replace('/wall')
  } catch (e: unknown) {
    const err = e as {
      response?: { status?: number; data?: { code?: string; message?: string } }
    }
    const code = err.response?.data?.code
    // 2026-08-24: 体验模式额度超限（code=trial_quota_exceeded/trial_modify_blocked）
    // 由 axios 拦截器统一弹出全局 TrialQuotaModal（含「前往获取更多额度」按钮），
    // 此处不再覆盖 errorMsg 文本、保留 stage=error 让上传页显示错误占位区即可。
    if (
      code === 'trial_quota_exceeded' ||
      code === 'trial_modify_blocked'
    ) {
      stage.value = 'error'
      errorMsg.value = '体验额度已到，请点击上方弹窗前往获取更多额度'
      return
    }
    stage.value = 'error'
    if (code === 'resume_already_exists') {
      errorMsg.value = '你已经上传过简历，正在跳转面板墙…'
      setTimeout(() => router.replace('/wall'), 1500)
    } else if (err.response?.status === 422) {
      errorMsg.value =
        err.response?.data?.message || '文件格式校验失败，请上传 .docx 或 .pdf 格式'
    } else {
      errorMsg.value = err.response?.data?.message || '上传失败，请稍后重试'
    }
  }
}

function goBack() {
  router.push('/')
}
</script>

<template>
  <div class="upload-page">
    <div class="upload-wrap">
      <!-- 顶部返回 -->
      <button class="back-link" @click="goBack" v-if="!isBusy">
        <span class="arrow">←</span> 返回首页
      </button>

      <!-- 标题区 -->
      <header class="upload-head">
        <p class="mono-tag">§ 简历上传</p>
        <h1 class="upload-title">上传你的简历</h1>
        <p class="upload-sub">
          支持 Word (.docx) 与 PDF 格式 · 系统将自动解析并结构化
        </p>
      </header>

      <!-- 拖拽区 -->
      <div
        class="dropzone"
        :class="{ dragging: isDragging, hasFile: selectedFile, busy: isBusy }"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="onDragLeave"
        @drop.prevent="onDrop"
      >
        <template v-if="stage === 'uploading'">
          <div class="dz-progress">
            <div class="dz-icon">↑</div>
            <p class="dz-text">上传中… {{ uploadProgress }}%</p>
            <div class="progress-bar"><i :style="{ width: uploadProgress + '%' }"></i></div>
          </div>
        </template>

        <template v-else-if="stage === 'parsing'">
          <div class="dz-parsing">
            <div class="dz-spinner"></div>
            <p class="dz-text">{{ isPdf ? '正在解析 PDF…' : '正在解析简历…' }}</p>
            <p class="dz-hint">AI 正在结构化你的经历，约需 10-20 秒</p>
          </div>
        </template>

        <template v-else-if="stage === 'pdf-rebuilding'">
          <div class="dz-parsing">
            <div class="dz-spinner"></div>
            <p class="dz-text">PDF 转 Word 中…</p>
            <p class="dz-hint">保留原 PDF 的排版、字号和页面顺序，约需 3-8 秒</p>
          </div>
        </template>

        <template v-else-if="stage === 'done'">
          <div class="dz-done">
            <div class="dz-icon check">✓</div>
            <p class="dz-text">解析完成，正在进入工作区…</p>
          </div>
        </template>

        <template v-else>
          <div v-if="!selectedFile" class="dz-empty">
            <div class="dz-icon">📄</div>
            <p class="dz-text">拖拽 .docx 或 .pdf 文件到此处</p>
            <p class="dz-hint">或</p>
            <label class="dz-pick">
              选择文件
              <input type="file" accept=".docx,.pdf" @change="onFileInput" hidden />
            </label>
          </div>
          <div v-else class="dz-file">
            <div class="dz-icon doc">{{ isPdf ? 'P' : 'W' }}</div>
            <div class="dz-fileinfo">
              <p class="dz-filename">{{ selectedFile.name }}</p>
              <p class="dz-filesize">{{ (selectedFile.size / 1024).toFixed(1) }} KB</p>
            </div>
            <button v-if="!isBusy" class="dz-remove" @click="selectedFile = null">
              ✕
            </button>
          </div>
        </template>
      </div>

      <!-- 错误提示 -->
      <p v-if="errorMsg" class="upload-error">{{ errorMsg }}</p>

      <!-- PDF 证件照上传区（仅在 PDF 模式、文件已选、未上传时显示） -->
      <div
        v-if="
          selectedFile &&
          isPdf &&
          !isBusy &&
          stage !== 'done' &&
          !photoUrl
        "
        class="photo-block"
      >
        <p class="photo-hint">
          由于后面的分析与岗位匹配会将你的 PDF 转换成 Word，系统会按 1 页紧凑版式重排内容（字号与边距自动调整，**内容不会缺失**），请你提供需要放在简历中的证件照（可选，建议 JPG / PNG，不超过 5MB）。
        </p>
        <div class="photo-row">
          <label class="dz-pick photo-pick">
            {{ photoFile ? '更换证件照' : '选择证件照' }}
            <input
              id="photo-input"
              type="file"
              accept="image/*"
              @change="onPhotoInput"
              hidden
            />
          </label>
          <button v-if="!photoFile" class="dz-link" @click="skipPhoto">跳过</button>
          <span v-if="photoFile" class="photo-name">
            {{ photoFile.name }} ·
            {{ (photoFile.size / 1024).toFixed(1) }} KB
            <button class="dz-remove inline" @click="skipPhoto">✕</button>
          </span>
        </div>
        <p v-if="photoUploading" class="photo-progress">
          证件照上传中… {{ photoProgress }}%
        </p>
      </div>

      <!-- 上传按钮 -->
      <button
        v-if="selectedFile && !isBusy && stage !== 'done'"
        class="btn-primary upload-btn"
        @click="startUpload"
      >
        开始上传 <span class="arrow">→</span>
      </button>

      <!-- 格式说明 -->
      <footer class="upload-foot">
          <p>· 支持 .docx（Word 2007+）和 .pdf 两种格式；PDF 会自动转为 Word</p>
          <p>· 文件大小限制 10MB；证件照（可选）限制 5MB</p>
          <p>· 上传后系统自动解析，无需手动操作</p>
        </footer>
    </div>

    <!-- PDF 二次确认弹窗（2026-09-01 上线，提示版式失真风险） -->
    <Teleport to="body">
      <div v-if="pdfConfirmVisible" class="pdf-confirm-mask" @click.self="confirmPdfCancel">
        <div class="pdf-confirm-modal" role="dialog" aria-labelledby="pdf-confirm-title">
          <h3 id="pdf-confirm-title" class="pdf-confirm-title">PDF 上传提示</h3>
          <p class="pdf-confirm-body">
            由于后续的简历分析与岗位匹配生成简历需要保持原样式，<strong>对上传 PDF 形式下会进行 PDF 转成 Word</strong>，转成 Word 的效果不好，<strong>强烈建议上传 Word (.docx) 格式的简历</strong>。
          </p>
          <p class="pdf-confirm-body">PDF 上传方式会在后续迭代优化。</p>
          <div class="pdf-confirm-actions">
            <button class="btn btn-ghost" @click="confirmPdfCancel">返回上传 Word</button>
            <button class="btn btn-primary" @click="confirmPdfContinue">仍要上传 PDF</button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.upload-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg);
  padding: 40px 20px;
}

.upload-wrap {
  width: 100%;
  max-width: 560px;
  position: relative;
}

.back-link {
  position: absolute;
  top: -12px;
  left: 0;
  background: none;
  border: none;
  color: var(--muted);
  font-family: var(--font-body);
  font-size: 13px;
  cursor: pointer;
  padding: 4px 0;
  transition: color .2s;
}
.back-link:hover { color: var(--ink); }
.back-link .arrow { font-family: var(--font-display); }

.upload-head {
  text-align: center;
  margin-bottom: 36px;
}
.upload-head .mono-tag {
  color: var(--accent);
  margin-bottom: 12px;
}
.upload-title {
  font-family: var(--font-serif-cn);
  font-size: 32px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 8px;
  letter-spacing: 0.02em;
}
.upload-sub {
  font-family: var(--font-body);
  font-size: 14px;
  color: var(--muted);
  margin: 0;
}

/* —— 拖拽区 —— */
.dropzone {
  border: 2px dashed var(--line);
  border-radius: var(--r-lg);
  padding: 48px 32px;
  text-align: center;
  background: var(--paper);
  transition: border-color .25s, background .25s;
  min-height: 220px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dropzone.dragging {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.dropzone.hasFile {
  border-style: solid;
  border-color: var(--line);
}
.dropzone.busy {
  pointer-events: none;
}

.dz-empty,
.dz-file,
.dz-progress,
.dz-parsing,
.dz-done {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.dz-icon {
  font-size: 40px;
  line-height: 1;
  color: var(--muted);
}
.dz-icon.doc {
  width: 48px;
  height: 48px;
  border-radius: 8px;
  background: var(--ink);
  color: var(--bg);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 22px;
}
.dz-icon.check { color: var(--teal); font-size: 48px; }

.dz-text {
  font-family: var(--font-body);
  font-size: 15px;
  color: var(--ink);
  margin: 0;
}
.dz-hint {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--muted);
  margin: 0;
}

.dz-pick {
  display: inline-block;
  padding: 10px 24px;
  border: 1px solid var(--ink);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
  cursor: pointer;
  transition: all .25s;
  margin-top: 4px;
}
.dz-pick:hover {
  background: var(--ink);
  color: var(--bg);
}

.dz-file {
  flex-direction: row;
  gap: 16px;
  width: 100%;
  justify-content: flex-start;
  padding: 0 12px;
}
.dz-fileinfo { text-align: left; flex: 1; }
.dz-filename {
  font-family: var(--font-body);
  font-size: 15px;
  color: var(--ink);
  margin: 0;
  word-break: break-all;
}
.dz-filesize {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  margin: 2px 0 0;
}
.dz-remove {
  background: none;
  border: none;
  color: var(--muted);
  font-size: 18px;
  cursor: pointer;
  padding: 4px 8px;
}
.dz-remove:hover { color: var(--accent); }
.dz-remove.inline {
  font-size: 14px;
  padding: 0 0 0 8px;
  vertical-align: middle;
}

.dz-link {
  background: none;
  border: none;
  color: var(--muted);
  font-family: var(--font-body);
  font-size: 13px;
  cursor: pointer;
  text-decoration: underline;
  padding: 4px 8px;
}
.dz-link:hover { color: var(--ink); }

/* —— 证件照区 —— */
.photo-block {
  margin-top: 18px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  background: var(--paper);
}
.photo-hint {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--muted);
  line-height: 1.6;
  margin: 0 0 10px;
}
.photo-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.photo-pick {
  margin-top: 0;
  padding: 6px 18px;
  font-size: 12px;
}
.photo-name {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.photo-progress {
  margin: 8px 0 0;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--accent);
}

/* —— 进度条 —— */
.progress-bar {
  width: 240px;
  height: 4px;
  background: var(--gray-faint);
  border-radius: 2px;
  overflow: hidden;
}
.progress-bar > i {
  display: block;
  height: 100%;
  background: var(--accent);
  transition: width .3s ease;
}

/* —— 解析 spinner —— */
.dz-spinner {
  width: 36px;
  height: 36px;
  border: 3px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

/* —— 错误 & 按钮 —— */
.upload-error {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--accent);
  text-align: center;
  margin: 16px 0 0;
}

.upload-btn {
  display: flex;
  margin: 24px auto 0;
}
.upload-btn .arrow { font-family: var(--font-display); font-size: 18px; }

.upload-foot {
  margin-top: 32px;
  padding-top: 20px;
  border-top: 1px solid var(--gray-faint);
}
.upload-foot p {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  margin: 4px 0;
  letter-spacing: 0.05em;
}

/* —— PDF 二次确认弹窗（2026-09-01）—— */
.pdf-confirm-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 18, 24, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9999;
  backdrop-filter: blur(2px);
}

.pdf-confirm-modal {
  width: min(440px, 92vw);
  background: #ffffff;
  border-radius: 12px;
  padding: 28px 28px 22px;
  box-shadow: 0 12px 40px rgba(15, 18, 24, 0.18);
  font-family: var(--font-sans, system-ui, -apple-system, sans-serif);
  color: #1a1a1a;
  animation: pdf-confirm-pop 160ms ease-out;
}

@keyframes pdf-confirm-pop {
  from { transform: scale(0.96); opacity: 0; }
  to   { transform: scale(1); opacity: 1; }
}

.pdf-confirm-title {
  margin: 0 0 14px;
  font-size: 17px;
  font-weight: 600;
  color: #1a1a1a;
}

.pdf-confirm-body {
  margin: 0 0 10px;
  font-size: 14px;
  line-height: 1.6;
  color: #404040;
}

.pdf-confirm-body strong {
  color: #1a1a1a;
  font-weight: 600;
}

.pdf-confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 20px;
}

.btn {
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 9px 18px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  font-family: inherit;
  transition: all 120ms ease;
}

.btn-ghost {
  background: #ffffff;
  border-color: #d0d4dc;
  color: #1a1a1a;
}

.btn-ghost:hover {
  background: #f5f6f8;
  border-color: #b6bcc8;
  color: #000000;
}

.btn-primary {
  background: #1a1a1a;
  color: #ffffff;
  border-color: #1a1a1a;
}

.btn-primary:hover {
  background: #2c2c2c;
  border-color: #2c2c2c;
}
</style>
