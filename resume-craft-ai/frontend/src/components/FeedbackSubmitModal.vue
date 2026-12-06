<script setup lang="ts">
/**
 * FeedbackSubmitModal — 提供反馈弹窗（2026-09-08）
 *
 * 功能：
 *   - 必填：文本（1-4000 字符）
 *   - 选填：最多 9 张图片（jpg/png/webp/gif，单张 ≤ 5MB）
 *   - 图片上传走 /api/v1/feedbacks/upload-image（multipart），
 *     拿回 OSS URL 后随表单一起 POST /api/v1/feedbacks
 *
 * 两种使用方式：
 *   1) embedded=true：在父弹窗里嵌入使用（如 WallUserMenu 的「反馈与联系」二级页）。
 *      此时不渲染自己的 mask / close 按钮，由父级统一管理。事件：submitted / back。
 *   2) embedded=false（默认）：独立全屏弹窗使用，渲染自己的 mask + close。事件：close。
 */
import { ref, computed } from 'vue'
import axios from 'axios'
import { toast } from '@/utils/toast'

interface Props {
  embedded?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  embedded: false,
})

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'submitted'): void
  (e: 'back'): void
}>()

// === 状态 ===
const content = ref('')
const uploading = ref(false)
const submitting = ref(false)
const images = ref<string[]>([])
const error = ref('')

const MAX_IMAGES = 9
const MAX_IMAGE_BYTES = 5 * 1024 * 1024
const ALLOWED_TYPES = ['image/jpeg', 'image/jpg', 'image/png', 'image/webp', 'image/gif']
const ACCEPT = ALLOWED_TYPES.join(',')

const contentCount = computed(() => content.value.length)
const canSubmit = computed(
  () => content.value.trim().length > 0 && !submitting.value && !uploading.value,
)

// === 图片处理 ===
async function handleFiles(files: FileList | File[] | null) {
  if (!files || (files as FileList).length === 0) return
  error.value = ''

  const list = Array.from(files as ArrayLike<File>)
  for (const file of list) {
    if (images.value.length >= MAX_IMAGES) {
      error.value = `最多上传 ${MAX_IMAGES} 张图片`
      break
    }
    if (!ALLOWED_TYPES.includes(file.type)) {
      error.value = `不支持的图片类型：${file.type || '未知'}`
      continue
    }
    if (file.size > MAX_IMAGE_BYTES) {
      error.value = `单张图片不能超过 5MB（当前 ${(file.size / 1024 / 1024).toFixed(1)}MB）`
      continue
    }
    await uploadOne(file)
  }
}

async function uploadOne(file: File) {
  uploading.value = true
  try {
    const fd = new FormData()
    fd.append('file', file)
    const res = await axios.post('/api/v1/feedbacks/upload-image', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    if (res.data?.url) {
      images.value.push(res.data.url)
    } else {
      throw new Error('上传返回为空')
    }
  } catch (e: any) {
    error.value = e?.response?.data?.message || '图片上传失败，请重试'
  } finally {
    uploading.value = false
  }
}

function removeImage(idx: number) {
  images.value.splice(idx, 1)
}

// === 拖拽上传 ===
const dragOver = ref(false)
function onDragOver(e: DragEvent) {
  e.preventDefault()
  dragOver.value = true
}
function onDragLeave() {
  dragOver.value = false
}
function onDrop(e: DragEvent) {
  e.preventDefault()
  dragOver.value = false
  handleFiles(e.dataTransfer?.files || null)
}

// === file input ===
const fileInput = ref<HTMLInputElement | null>(null)
function triggerFilePicker() {
  if (uploading.value) return
  fileInput.value?.click()
}
function onFileInputChange(e: Event) {
  const target = e.target as HTMLInputElement
  handleFiles(target.files)
  // 重置 input.value 允许上传同名文件
  target.value = ''
}

// === 提交 ===
async function submit() {
  error.value = ''
  if (content.value.trim().length === 0) {
    error.value = '请填写反馈内容'
    return
  }
  if (content.value.length > 4000) {
    error.value = '反馈内容最多 4000 字'
    return
  }
  submitting.value = true
  try {
    await axios.post('/api/v1/feedbacks', {
      content: content.value.trim(),
      images: images.value,
    })
    toast.success('反馈提交成功，感谢你的支持！')
    emit('submitted')
    // 清理
    content.value = ''
    images.value = []
  } catch (e: any) {
    error.value = e?.response?.data?.message || '提交失败，请稍后再试'
  } finally {
    submitting.value = false
  }
}

function handleClose() {
  emit('close')
}

function handleBack() {
  emit('back')
}
</script>

<template>
  <div class="fsm-root" :class="{ 'fsm-embedded': props.embedded }">
    <!-- 文本输入 -->
    <div class="form-group">
      <label class="form-label">反馈内容</label>
      <textarea
        v-model="content"
        class="fsm-textarea"
        rows="6"
        placeholder="请详细描述你遇到的问题或建议（建议附上操作场景、期望结果与实际结果）"
        maxlength="4000"
        :disabled="submitting"
      ></textarea>
      <div class="fsm-counter">{{ contentCount }} / 4000</div>
    </div>

    <!-- 图片上传 -->
    <div class="form-group">
      <label class="form-label">图片附件（可选，最多 9 张）</label>
      <div
        class="fsm-upload"
        :class="{ 'fsm-upload-dragover': dragOver, 'fsm-upload-disabled': uploading }"
        @dragover="onDragOver"
        @dragleave="onDragLeave"
        @drop="onDrop"
        @click="triggerFilePicker"
      >
        <input
          ref="fileInput"
          type="file"
          :accept="ACCEPT"
          multiple
          style="display:none"
          @change="onFileInputChange"
        />
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="3" width="18" height="18" rx="2" />
          <circle cx="8.5" cy="8.5" r="1.5" />
          <polyline points="21 15 16 10 5 21" />
        </svg>
        <span class="fsm-upload-text">
          <template v-if="uploading">上传中…</template>
          <template v-else-if="images.length >= MAX_IMAGES">已达上限</template>
          <template v-else>点击或拖拽图片到此处上传</template>
        </span>
        <span class="fsm-upload-sub">jpg / png / webp / gif，单张 ≤ 5MB</span>
      </div>

      <!-- 缩略图预览 -->
      <div v-if="images.length" class="fsm-thumbs">
        <div v-for="(url, idx) in images" :key="url + idx" class="fsm-thumb">
          <img :src="url" :alt="'图片' + (idx + 1)" />
          <button
            type="button"
            class="fsm-thumb-remove"
            :title="'移除图片'"
            :disabled="submitting"
            @click.stop="removeImage(idx)"
          >×</button>
        </div>
      </div>
    </div>

    <!-- 错误提示 -->
    <p v-if="error" class="fsm-error">{{ error }}</p>

    <!-- 操作按钮 -->
    <div class="fsm-actions">
      <button
        v-if="props.embedded"
        type="button"
        class="fsm-btn fsm-btn-ghost"
        :disabled="submitting"
        @click="handleBack"
      >返回</button>
      <button
        v-else
        type="button"
        class="fsm-btn fsm-btn-ghost"
        :disabled="submitting"
        @click="handleClose"
      >取消</button>
      <button
        type="button"
        class="fsm-btn fsm-btn-primary"
        :disabled="!canSubmit"
        @click="submit"
      >
        {{ submitting ? '提交中…' : '提交反馈' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.fsm-root {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.form-label {
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted, #aaa);
  font-weight: 700;
}

.fsm-textarea {
  width: 100%;
  min-height: 140px;
  padding: 12px 14px;
  border: 1px solid var(--line, #e8e8ea);
  border-radius: 6px;
  background: var(--bg, #faf9f6);
  color: var(--ink, #1a1a1a);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 14px;
  line-height: 1.7;
  resize: vertical;
  outline: none;
  transition: border-color 0.18s, background 0.18s;
  box-sizing: border-box;
}
.fsm-textarea:focus {
  border-color: var(--accent, #0891b2);
  background: #fffaf2;
}
.fsm-textarea::placeholder {
  color: var(--muted, #aaa);
}
.fsm-textarea:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.fsm-counter {
  align-self: flex-end;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  color: var(--muted, #aaa);
  font-variant-numeric: tabular-nums;
}

.fsm-upload {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 20px;
  border: 2px dashed var(--line, #e8e8ea);
  border-radius: 8px;
  background: rgba(252, 249, 242, 0.5);
  color: var(--muted, #999);
  cursor: pointer;
  transition: border-color 0.18s, background 0.18s, color 0.18s;
}
.fsm-upload svg {
  width: 26px;
  height: 26px;
  opacity: 0.6;
}
.fsm-upload-text {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 500;
}
.fsm-upload-sub {
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  opacity: 0.7;
}
.fsm-upload:hover {
  border-color: var(--accent, #0891b2);
  color: var(--accent, #0891b2);
  background: rgba(8, 145, 178, 0.04);
}
.fsm-upload-dragover {
  border-color: var(--accent, #0891b2);
  background: rgba(8, 145, 178, 0.06);
  color: var(--accent, #0891b2);
}
.fsm-upload-disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.fsm-thumbs {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(80px, 1fr));
  gap: 8px;
  margin-top: 10px;
}
.fsm-thumb {
  position: relative;
  aspect-ratio: 1 / 1;
  border-radius: 6px;
  overflow: hidden;
  border: 1px solid var(--line, #e8e8ea);
  background: #f0f0f0;
}
.fsm-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.fsm-thumb-remove {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 50%;
  background: rgba(10, 14, 26, 0.7);
  color: #fff;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s;
}
.fsm-thumb-remove:hover {
  background: rgba(220, 38, 38, 0.9);
}
.fsm-thumb-remove:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.fsm-error {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  color: var(--accent, #dc2626);
  margin: 0;
}

.fsm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 4px;
}

.fsm-btn {
  height: 38px;
  padding: 0 18px;
  border-radius: 999px;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  cursor: pointer;
  transition: 0.18s;
  border: 1px solid var(--ink, #1a1a1a);
}
.fsm-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.fsm-btn-ghost {
  background: transparent;
  color: var(--ink, #1a1a1a);
}
.fsm-btn-ghost:hover:not(:disabled) {
  background: var(--line, #e8e8ea);
}
.fsm-btn-primary {
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
}
.fsm-btn-primary:hover:not(:disabled) {
  background: var(--accent, #0891b2);
  border-color: var(--accent, #0891b2);
}
</style>
