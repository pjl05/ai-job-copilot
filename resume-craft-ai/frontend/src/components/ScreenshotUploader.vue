<script setup lang="ts">
/**
 * ScreenshotUploader — 岗位网申界面截图多图上传
 *
 * 用于方式A（from-screenshots）首版生成。流程：
 *   1. 用户选择 1~N 张网申界面截图（PNG/JPG/JPEG/WebP，单张 ≤10MB）
 *   2. 点击「上传并识别」→ 串行调 jobStore.requestStsCredential + putObjectToOss
 *   3. 上传完成后 emit('uploaded', ossKeys)，父组件据此调 store.startFromScreenshotsPack
 *
 * 与 JobMatchingUploadPanel 的上传逻辑同构，但 upload_dir 用 'appack-screenshots'
 * 与 job-postings 隔离存储；不区分公司/岗位区，所有图视为同一岗位网申表单。
 */
import { computed, ref } from 'vue'
import { useJobMatchingStore } from '@/stores/jobMatching'

const emit = defineEmits<{
  /** 全部上传完成（携带 OSS keys，按选择顺序）。 */
  uploaded: [keys: string[]]
  /** 用户取消（未上传 / 上传失败）。 */
  cancel: []
}>()

const jobStore = useJobMatchingStore()

interface PendingItem {
  file: File
  previewUrl: string
  /** 已上传的 OSS key；null 表示未上传 */
  uploadedKey: string | null
  /** 单张上传状态 */
  status: 'pending' | 'uploading' | 'done' | 'failed'
  error: string
}

const items = ref<PendingItem[]>([])
const fileInputRef = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const uploadError = ref('')
const progress = ref(0)

const hasItems = computed(() => items.value.length > 0)

function pickFiles() {
  fileInputRef.value?.click()
}

function onFileChange(e: Event) {
  const target = e.target as HTMLInputElement
  if (!target.files) return
  const files = Array.from(target.files)
  for (const f of files) {
    const err = validateImage(f)
    if (err) {
      uploadError.value = err
      continue
    }
    items.value.push({
      file: f,
      previewUrl: URL.createObjectURL(f),
      uploadedKey: null,
      status: 'pending',
      error: '',
    })
  }
  // 清空 input value 允许选同名文件
  target.value = ''
}

function validateImage(file: File): string | null {
  if (!file.type.startsWith('image/')) {
    return '请上传图片格式（PNG / JPG / JPEG / WebP）'
  }
  if (file.size > 10 * 1024 * 1024) {
    return '单张图片不能超过 10MB'
  }
  return null
}

function removeItem(idx: number) {
  if (uploading.value) return
  const item = items.value[idx]
  if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
  items.value.splice(idx, 1)
}

async function uploadOne(idx: number): Promise<string> {
  const item = items.value[idx]
  item.status = 'uploading'
  item.error = ''
  const suffix = item.file.name.split('.').pop() || 'png'
  const cred = await jobStore.requestStsCredential(suffix, 'appack-screenshots')
  await jobStore.putObjectToOss(cred, item.file)
  item.uploadedKey = cred.key_prefix
  item.status = 'done'
  return cred.key_prefix
}

async function startUpload() {
  if (!items.value.length) {
    uploadError.value = '请先选择至少一张网申界面截图'
    return
  }
  uploadError.value = ''
  uploading.value = true
  progress.value = 0
  const keys: string[] = []
  try {
    for (let i = 0; i < items.value.length; i++) {
      const item = items.value[i]
      // 已上传过（用户重新触发上传时跳过已成功的）
      if (item.uploadedKey) {
        keys.push(item.uploadedKey)
      } else {
        const key = await uploadOne(i)
        keys.push(key)
      }
      progress.value = Math.round(((i + 1) / items.value.length) * 100)
    }
    emit('uploaded', keys)
  } catch (e: unknown) {
    const msg = extractMessage(e, '上传失败')
    uploadError.value = msg
    // 标记当前上传中的项为 failed
    for (const item of items.value) {
      if (item.status === 'uploading') {
        item.status = 'failed'
        item.error = msg
      }
    }
  } finally {
    uploading.value = false
  }
}

function cancel() {
  if (uploading.value) return
  for (const item of items.value) {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
  }
  items.value = []
  uploadError.value = ''
  emit('cancel')
}

function extractMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const r = (e as { response?: { data?: { detail?: string; message?: string } } }).response
    if (r?.data?.detail) return r.data.detail
    if (r?.data?.message) return r.data.message
  }
  if (e instanceof Error) return e.message
  return fallback
}
</script>

<template>
  <div class="ssu">
    <div class="ssu-head">
      <span class="ssu-title">上传岗位网申界面截图</span>
      <span class="ssu-sub">支持多张，按顺序识别填写字段</span>
    </div>

    <!-- 选择区 -->
    <div v-if="!hasItems" class="ssu-pick" @click="pickFiles">
      <div class="ssu-pick-icon">＋</div>
      <p class="ssu-pick-text">点击选择网申界面截图</p>
      <p class="ssu-pick-hint">PNG / JPG / JPEG / WebP，单张 ≤ 10MB</p>
    </div>

    <!-- 预览列表 -->
    <div v-else class="ssu-list">
      <div
        v-for="(item, idx) in items"
        :key="idx"
        class="ssu-item"
        :class="{
          'ssu-item--uploading': item.status === 'uploading',
          'ssu-item--done': item.status === 'done',
          'ssu-item--failed': item.status === 'failed',
        }"
      >
        <img :src="item.previewUrl" class="ssu-item-img" alt="截图预览" />
        <div class="ssu-item-meta">
          <span class="ssu-item-name">{{ item.file.name }}</span>
          <span class="ssu-item-state">
            <span v-if="item.status === 'pending'">待上传</span>
            <span v-else-if="item.status === 'uploading'">上传中…</span>
            <span v-else-if="item.status === 'done'">已上传 ✓</span>
            <span v-else-if="item.status === 'failed'">失败：{{ item.error }}</span>
          </span>
        </div>
        <button
          v-if="!uploading"
          class="ssu-item-rm"
          @click="removeItem(idx)"
          aria-label="移除"
        >×</button>
      </div>

      <!-- 追加更多 -->
      <button
        v-if="!uploading"
        class="ssu-add"
        type="button"
        @click="pickFiles"
      >＋ 追加截图</button>
    </div>

    <!-- 进度条 -->
    <div v-if="uploading" class="ssu-progress">
      <div class="ssu-progress-bar" :style="{ width: `${progress}%` }" />
      <span class="ssu-progress-text">{{ progress }}%</span>
    </div>

    <!-- 错误提示 -->
    <p v-if="uploadError" class="ssu-error">{{ uploadError }}</p>

    <!-- 操作按钮 -->
    <div class="ssu-actions">
      <button
        class="ssu-btn ssu-btn-primary"
        :disabled="!hasItems || uploading"
        @click="startUpload"
      >
        {{ uploading ? '上传中…' : '上传并识别' }}
      </button>
      <button
        class="ssu-btn ssu-btn-ghost"
        :disabled="uploading"
        @click="cancel"
      >取消</button>
    </div>

    <input
      ref="fileInputRef"
      type="file"
      accept="image/png,image/jpeg,image/jpg,image/webp"
      multiple
      class="ssu-file-input"
      @change="onFileChange"
    />
  </div>
</template>

<style scoped>
.ssu {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  background: var(--paper);
}
.ssu-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.ssu-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}
.ssu-sub {
  font-size: 11px;
  color: var(--ink-light);
}

.ssu-pick {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 24px 16px;
  border: 1.5px dashed var(--gray-faint);
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.18s ease;
}
.ssu-pick:hover {
  border-color: var(--accent);
  background: rgba(var(--accent-rgb, 64 121 140), 0.03);
}
.ssu-pick-icon {
  font-size: 28px;
  color: var(--ink-light);
}
.ssu-pick-text {
  font-size: 13px;
  color: var(--ink);
  margin: 0;
}
.ssu-pick-hint {
  font-size: 11px;
  color: var(--ink-light);
  margin: 0;
}

.ssu-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ssu-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px;
  border: 1px solid var(--gray-faint);
  border-radius: 8px;
  background: var(--paper);
}
.ssu-item--uploading {
  border-color: var(--accent);
  background: rgba(var(--accent-rgb, 64 121 140), 0.04);
}
.ssu-item--done {
  border-color: #0e7c66;
  background: rgba(14, 124, 102, 0.03);
}
.ssu-item--failed {
  border-color: #c0392b;
  background: rgba(192, 57, 43, 0.03);
}
.ssu-item-img {
  width: 56px;
  height: 56px;
  object-fit: cover;
  border-radius: 6px;
  flex-shrink: 0;
}
.ssu-item-meta {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.ssu-item-name {
  font-size: 12px;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ssu-item-state {
  font-size: 11px;
  color: var(--ink-light);
}
.ssu-item-rm {
  width: 24px;
  height: 24px;
  border: none;
  background: transparent;
  color: var(--ink-light);
  cursor: pointer;
  font-size: 16px;
  border-radius: 4px;
}
.ssu-item-rm:hover {
  background: rgba(0, 0, 0, 0.06);
  color: #c0392b;
}
.ssu-add {
  align-self: flex-start;
  padding: 6px 10px;
  border: 1px dashed var(--gray-faint);
  border-radius: 6px;
  background: transparent;
  color: var(--ink-light);
  font-size: 12px;
  cursor: pointer;
}
.ssu-add:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.ssu-progress {
  position: relative;
  width: 100%;
  height: 18px;
  background: rgba(0, 0, 0, 0.04);
  border-radius: 4px;
  overflow: hidden;
}
.ssu-progress-bar {
  height: 100%;
  background: var(--accent);
  transition: width 0.2s ease;
}
.ssu-progress-text {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  font-size: 10px;
  color: var(--ink);
}

.ssu-error {
  font-size: 12px;
  color: #c0392b;
  margin: 0;
}

.ssu-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
.ssu-btn {
  padding: 6px 14px;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
  font-family: inherit;
  transition: all 0.18s ease;
}
.ssu-btn-primary {
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #fff;
}
.ssu-btn-primary:hover:not(:disabled) {
  opacity: 0.9;
}
.ssu-btn-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ssu-btn-ghost {
  border: 1px solid var(--gray-faint);
  background: transparent;
  color: var(--ink-light);
}
.ssu-btn-ghost:hover:not(:disabled) {
  border-color: var(--ink-light);
}
.ssu-btn-ghost:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.ssu-file-input {
  display: none;
}
</style>
