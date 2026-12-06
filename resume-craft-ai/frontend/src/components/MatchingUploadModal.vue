<script setup lang="ts">
/**
 * MatchingUploadModal — 岗位匹配新建模态（匹配区改造）
 *
 * 分步引导（全程 Modal，方式互斥）：
 *   Step1 method  选择上传方式（岗位截图 / JD 文本，二选一）
 *   Step2 upload  对应方式的上传区（图片多选+预览 / textarea）
 *   Step3 meta    输入公司名称 + 岗位名称（系统据此命名以便后续区别）→ 确认开始
 *
 * 提交时统一上传 OSS（不在 Step2 即时上传，取消可省一次 OSS 写入），
 * 复用 useJobMatchingStore 的 STS+OSS+createJobMatching 链路。
 *
 * 关闭时 resetAll 清理 previewUrl / 文本 / 表单，避免残留与 Blob 泄漏。
 * creating 中禁止关闭（点遮罩 / ✕ 无效），参考 RewriteCompareModal 的 applying 守卫。
 */
import { computed, ref, watch } from 'vue'
import { useJobMatchingStore } from '@/stores/jobMatching'

const props = defineProps<{
  open: boolean
  resumeId: string | null
  /** 可选：本次匹配基于的简历版本 id（MATCH_GENERATED）。
   *  从简历库点击匹配生成版进入匹配时传入，新建匹配声明基于该版本内容；
   *  null/undefined = 基于源简历内容。 */
  resumeVersionId?: string | null
}>()

const emit = defineEmits<{
  created: [id: string]
  close: []
}>()

const jmStore = useJobMatchingStore()

// === 状态机 ===
const step = ref<'method' | 'upload' | 'meta'>('method')
const mode = ref<'image' | 'text' | null>(null)

// === 图片方式 ===
interface UploadItem {
  file: File
  previewUrl: string
  uploadedKey: string | null
}
const imageItems = ref<UploadItem[]>([])
const imageInputRef = ref<HTMLInputElement | null>(null)

// === 文本方式 ===
const jdText = ref('')

// === 公司岗位（Step3）===
const companyName = ref('')
const positionTitle = ref('')
// 简历页数偏好（默认 one_page）：
// - one_page：1 页约束，RESUME_GENERATE 后走自适应压缩管线
//   （排版压缩 → 内容精简 → 降级到标准模板）
// - two_pages_ok：可接受 2 页，保留原模板与完整内容
const pagePreference = ref<'one_page' | 'two_pages_ok'>('one_page')

// === 提交状态 ===
const creating = ref(false)
const createError = ref('')

const hasImage = computed(() => imageItems.value.length > 0)
const hasText = computed(() => jdText.value.trim().length > 0)
// Step2 「开始岗位匹配」启用条件：当前方式下已有内容
const canStartMatch = computed(() => {
  if (mode.value === 'image') return hasImage.value
  if (mode.value === 'text') return hasText.value
  return false
})
// Step3 「确认开始」启用条件：公司岗位均填 + 有内容 + resumeId
const canSubmit = computed(
  () =>
    !!props.resumeId &&
    !creating.value &&
    companyName.value.trim().length > 0 &&
    positionTitle.value.trim().length > 0 &&
    (hasImage.value || hasText.value),
)

const stepTag = computed(() => {
  if (step.value === 'method') return '1/3 · 选择方式'
  if (step.value === 'upload') return '2/3 · 上传内容'
  return '3/3 · 命名匹配'
})

// === 互斥：mode 实际变化时清另一侧内容 ===
// 仅在用户点了另一张卡片（mode 值改变）时触发；
// Step2 → Step1 的「返回」不改 mode，不触发清理，让用户看到原选择。
watch(mode, (m, old) => {
  if (m === old) return
  if (m === 'image') jdText.value = ''
  if (m === 'text') clearImages()
})

function selectMethod(m: 'image' | 'text') {
  // 点同一张（已选方式）→ mode 不变，watch 不触发，直接进 Step2
  // 点另一张 → mode 变，watch 清另一侧
  mode.value = m
  step.value = 'upload'
  createError.value = ''
}

function backToMethod() {
  step.value = 'method'
  createError.value = ''
}

function backToUpload() {
  step.value = 'upload'
  createError.value = ''
}

function goToMeta() {
  if (!canStartMatch.value) return
  step.value = 'meta'
  createError.value = ''
}

// === 图片处理（沿用原 MatchingPanel 逻辑）===
function pickImages() {
  imageInputRef.value?.click()
}
function validateImage(file: File): string | null {
  if (!file.type.startsWith('image/')) return '请上传图片格式文件（PNG / JPG / WebP）'
  if (file.size > 10 * 1024 * 1024) return '图片大小不能超过 10MB'
  return null
}
function onImageChange(e: Event) {
  const input = e.target as HTMLInputElement
  const files = input.files ? Array.from(input.files) : []
  for (const file of files) {
    const err = validateImage(file)
    if (err) {
      createError.value = err
      continue
    }
    imageItems.value.push({
      file,
      previewUrl: URL.createObjectURL(file),
      uploadedKey: null,
    })
    createError.value = ''
  }
  input.value = ''
}
function removeImage(idx: number) {
  const item = imageItems.value[idx]
  if (item?.previewUrl) URL.revokeObjectURL(item.previewUrl)
  imageItems.value.splice(idx, 1)
}
function clearImages() {
  for (const item of imageItems.value) {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
  }
  imageItems.value = []
}

// === 提交：统一上传 OSS + createJobMatching ===
async function uploadOne(idx: number): Promise<string> {
  const item = imageItems.value[idx]
  const suffix = item.file.name.split('.').pop() || 'png'
  const cred = await jmStore.requestStsCredential(suffix)
  await jmStore.putObjectToOss(cred, item.file)
  item.uploadedKey = cred.key_prefix
  return cred.key_prefix
}

async function submitCreate() {
  if (!canSubmit.value || !props.resumeId) return
  creating.value = true
  createError.value = ''
  try {
    let keys: string[] = []
    if (hasImage.value) {
      keys = []
      // 跳过已成功上传的项（重试时不重传）
      for (let i = 0; i < imageItems.value.length; i++) {
        const already = imageItems.value[i].uploadedKey
        keys.push(already ?? (await uploadOne(i)))
      }
    }
    const jm = await jmStore.createJobMatching(props.resumeId, keys[0] ?? null, {
      jobImageKeys: keys.length ? keys : undefined,
      jdText: hasText.value ? jdText.value : undefined,
      companyName: companyName.value,
      positionTitle: positionTitle.value,
      pagePreference: pagePreference.value,
      resumeVersionId: props.resumeVersionId,
    })
    // 通知父组件：created 时弹出"生成等待"提示弹窗（弹窗放在父级，避免本组件
    // 被 v-if 销毁时一并消失）。
    emit('created', jm.id)
  } catch (e: unknown) {
    createError.value = extractMsg(e, '创建匹配失败，请重试')
  } finally {
    creating.value = false
  }
}

// === 关闭与重置 ===
// 注意：waitingDialogOpen 不能在这里重置 —— 父组件 created 后会关掉 props.open
// 触发此函数，弹窗就会被立即抹掉。等待弹窗由用户主动「我知道了」关闭，
// 或由父组件真正销毁组件时由 onBeforeUnmount 兜底重置。
function resetAll() {
  step.value = 'method'
  mode.value = null
  clearImages()
  jdText.value = ''
  companyName.value = ''
  positionTitle.value = ''
  pagePreference.value = 'one_page'
  createError.value = ''
  creating.value = false
}

// open 关闭时重置（父组件 v-model 关 open → 触发 resetAll）
watch(
  () => props.open,
  (o) => {
    if (!o) resetAll()
  },
)

function onBackdropClick() {
  if (creating.value) return
  emit('close')
}
function onClose() {
  if (creating.value) return
  emit('close')
}

function extractMsg(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { detail?: string; message?: string } } }
    return err.response?.data?.detail || err.response?.data?.message || fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}
</script>

<template>
  <Teleport to="body">
    <Transition name="mum">
      <div
        v-if="open"
        class="mum-mask"
        role="dialog"
        aria-modal="true"
        aria-labelledby="mum-title"
        @click.self="onBackdropClick"
      >
        <section class="mum" :class="{ 'mum-creating': creating }">
          <!-- 头部 -->
          <header class="mum-head">
            <div class="mum-head-l">
              <h2 id="mum-title" class="mum-title">岗位匹配 · 新建</h2>
              <p class="mum-sub">选择上传方式，AI 将基于岗位 JD 与整份简历做匹配分析</p>
            </div>
            <span class="mum-step-tag">{{ stepTag }}</span>
            <button
              type="button"
              class="mum-close"
              aria-label="关闭"
              :disabled="creating"
              @click="onClose"
            >✕</button>
          </header>

          <!-- body -->
          <div class="mum-body">
            <!-- ===== Step1: 选择方式 ===== -->
            <template v-if="step === 'method'">
              <p class="mum-step-hint">请选择岗位 JD 的上传方式（两者互斥，只能选一种）</p>
              <div class="mum-method-grid">
                <button
                  type="button"
                  class="mum-method-card"
                  :class="{ active: mode === 'image' }"
                  @click="selectMethod('image')"
                >
                  <div class="mum-method-icon">图</div>
                  <p class="mum-method-title">上传岗位截图</p>
                  <p class="mum-method-desc">支持多张拼接 · 单张 ≤ 10MB · 走 OCR 识别</p>
                </button>
                <button
                  type="button"
                  class="mum-method-card"
                  :class="{ active: mode === 'text' }"
                  @click="selectMethod('text')"
                >
                  <div class="mum-method-icon">文</div>
                  <p class="mum-method-title">粘贴 JD 文本</p>
                  <p class="mum-method-desc">直接粘贴岗位描述 · 跳过 OCR · 分析更快</p>
                </button>
              </div>
            </template>

            <!-- ===== Step2: 上传内容 ===== -->
            <template v-else-if="step === 'upload'">
              <!-- 图片方式 -->
              <template v-if="mode === 'image'">
                <div class="mum-dropzone" @click="pickImages">
                  <input
                    ref="imageInputRef"
                    type="file"
                    accept="image/*"
                    multiple
                    class="mum-hidden"
                    @change="onImageChange"
                  />
                  <div class="mum-dropzone-icon">+</div>
                  <p class="mum-dropzone-title">点击选择岗位截图</p>
                  <p class="mum-dropzone-sub">多张可拼接 · 单张 ≤ 10MB</p>
                </div>
                <ul v-if="imageItems.length" class="mum-img-list">
                  <li v-for="(item, idx) in imageItems" :key="idx" class="mum-img-item">
                    <img :src="item.previewUrl" alt="JD 截图预览" class="mum-img-thumb" />
                    <div class="mum-img-info">
                      <p class="mum-img-name">{{ item.file.name }}</p>
                      <p class="mum-img-meta">{{ (item.file.size / 1024).toFixed(1) }} KB</p>
                    </div>
                    <button
                      class="mum-img-del"
                      :disabled="creating"
                      @click="removeImage(idx)"
                    >×</button>
                  </li>
                </ul>
              </template>
              <!-- 文本方式 -->
              <template v-else-if="mode === 'text'">
                <textarea
                  v-model="jdText"
                  class="mum-textarea"
                  rows="10"
                  :disabled="creating"
                  placeholder="粘贴岗位 JD 全文：职责、要求、薪资等…"
                ></textarea>
                <p class="mum-field-hint">提供文本时将跳过 OCR，分析更快。</p>
              </template>

              <div v-if="createError" class="mum-error">{{ createError }}</div>
            </template>

            <!-- ===== Step3: 命名匹配 ===== -->
            <template v-else>
              <p class="mum-step-hint">
                请输入本次投递的公司与岗位名称，系统据此命名此次匹配以便后续区别。
              </p>
              <div class="mum-meta-grid">
                <label class="mum-meta-field">
                  <span class="mum-meta-label">公司名称 <span class="mum-req">*</span></span>
                  <input
                    v-model="companyName"
                    type="text"
                    :disabled="creating"
                    maxlength="100"
                    placeholder="如：阿里巴巴"
                    class="mum-meta-input"
                  />
                </label>
                <label class="mum-meta-field">
                  <span class="mum-meta-label">岗位名称 <span class="mum-req">*</span></span>
                  <input
                    v-model="positionTitle"
                    type="text"
                    :disabled="creating"
                    maxlength="100"
                    placeholder="如：高级前端工程师"
                    class="mum-meta-input"
                  />
                </label>
              </div>
              <div class="mum-page-pref-group">
                <span class="mum-page-pref-label">简历页数偏好</span>
                <div class="mum-page-pref-options">
                  <label
                    class="mum-page-pref-option"
                    :class="{ active: pagePreference === 'one_page' }"
                  >
                    <input
                      v-model="pagePreference"
                      type="radio"
                      value="one_page"
                      :disabled="creating"
                      class="mum-page-pref-radio"
                    />
                    <span class="mum-page-pref-title">1 页简历（推荐）</span>
                    <span class="mum-page-pref-sub">
                      自动压缩到 1 页；排版压缩 → 内容精简 → 降级到标准模板
                    </span>
                  </label>
                  <label
                    class="mum-page-pref-option"
                    :class="{ active: pagePreference === 'two_pages_ok' }"
                  >
                    <input
                      v-model="pagePreference"
                      type="radio"
                      value="two_pages_ok"
                      :disabled="creating"
                      class="mum-page-pref-radio"
                    />
                    <span class="mum-page-pref-title">可接受 2 页</span>
                    <span class="mum-page-pref-sub">保留原模板与完整内容</span>
                  </label>
                </div>
              </div>
              <div v-if="createError" class="mum-error">{{ createError }}</div>
            </template>
          </div>

          <!-- foot -->
          <footer class="mum-foot">
            <button
              v-if="step !== 'method'"
              type="button"
              class="mum-btn mum-btn-ghost"
              :disabled="creating"
              @click="step === 'meta' ? backToUpload() : backToMethod()"
            >
              {{ step === 'meta' ? '返回上传' : '返回方式选择' }}
            </button>
            <button
              v-if="step === 'upload'"
              type="button"
              class="mum-btn mum-btn-primary"
              :disabled="!canStartMatch"
              @click="goToMeta"
            >开始岗位匹配</button>
            <button
              v-if="step === 'meta'"
              type="button"
              class="mum-btn mum-btn-primary"
              :disabled="!canSubmit"
              @click="submitCreate"
            >{{ creating ? '分析中…（约 3-8 秒）' : '确认开始' }}</button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
/* —— 遮罩 + 容器（参考 RewriteCompareModal）—— */
.mum-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 17, 22, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2000;
  padding: 24px;
  backdrop-filter: blur(2px);
}
.mum {
  width: min(720px, 96vw);
  max-height: min(82vh, 720px);
  display: flex;
  flex-direction: column;
  background: var(--paper, #faf5ee);
  border-radius: 12px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.22);
  overflow: hidden;
}
.mum-creating {
  opacity: 0.96;
}

/* —— 头部 —— */
.mum-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 24px 14px;
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--paper, #faf5ee);
  flex-shrink: 0;
}
.mum-head-l {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.mum-title {
  font-family: var(--font-serif-cn, "Source Han Serif SC", serif);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  margin: 0;
  letter-spacing: 0.04em;
}
.mum-sub {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  line-height: 1.6;
  color: var(--muted, #6e6557);
  margin: 0;
}
.mum-step-tag {
  flex-shrink: 0;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--muted, #6e6557);
  background: var(--bg, #f7f3ec);
  padding: 3px 8px;
  border-radius: 3px;
  border: 1px solid var(--gray-faint, #e5e0d8);
}
.mum-close {
  flex-shrink: 0;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted, #6e6557);
  font-size: 14px;
  cursor: pointer;
  transition: all 0.15s;
}
.mum-close:hover:not(:disabled) {
  border-color: var(--gray-faint, #e5e0d8);
  color: var(--ink, #1b2230);
}
.mum-close:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

/* —— body —— */
.mum-body {
  flex: 1;
  overflow-y: auto;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}
.mum-step-hint {
  margin: 0;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  color: var(--ink-soft, #2a3142);
  line-height: 1.6;
}
.mum-field-hint {
  margin: 0;
  font-size: 11px;
  color: var(--muted, #6e6557);
}

/* —— Step1: 方式卡片 —— */
.mum-method-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
@media (max-width: 600px) {
  .mum-method-grid {
    grid-template-columns: 1fr;
  }
}
.mum-method-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 28px 18px;
  background: var(--bg, #f7f3ec);
  border: 2px solid var(--gray-faint, #e5e0d8);
  border-radius: 10px;
  cursor: pointer;
  transition: all 0.18s;
  text-align: center;
}
.mum-method-card:hover {
  border-color: var(--accent, #d9461f);
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
}
.mum-method-card.active {
  border-color: var(--accent, #d9461f);
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
}
.mum-method-icon {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: var(--ink, #1b2230);
  color: var(--paper, #faf5ee);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-serif-cn, "Source Han Serif SC", serif);
  font-size: 18px;
  font-weight: 700;
  margin-bottom: 4px;
}
.mum-method-title {
  margin: 0;
  font-family: var(--font-serif-cn, "Source Han Serif SC", serif);
  font-size: 15px;
  font-weight: 600;
  color: var(--ink, #1b2230);
}
.mum-method-desc {
  margin: 0;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 11px;
  line-height: 1.6;
  color: var(--muted, #6e6557);
}

/* —— Step2: 图片 dropzone（沿用原 mp-dropzone 视觉）—— */
.mum-dropzone {
  border: 2px dashed var(--gray-faint, #e5e0d8);
  border-radius: 8px;
  padding: 32px 16px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
  background: var(--paper, #faf5ee);
}
.mum-dropzone:hover {
  border-color: var(--accent, #d9461f);
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
}
.mum-dropzone-icon {
  width: 34px;
  height: 34px;
  margin: 0 auto 8px;
  border: 1px solid var(--ink, #1b2230);
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  color: var(--accent, #d9461f);
}
.mum-dropzone-title {
  margin: 0 0 4px;
  font-size: 13px;
  font-weight: 500;
  color: var(--ink, #1b2230);
}
.mum-dropzone-sub {
  margin: 0;
  font-size: 11px;
  color: var(--muted, #6e6557);
}
.mum-img-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.mum-img-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  background: var(--paper, #faf5ee);
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 6px;
}
.mum-img-thumb {
  width: 44px;
  height: 44px;
  object-fit: cover;
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 4px;
  flex-shrink: 0;
}
.mum-img-info {
  flex: 1;
  min-width: 0;
}
.mum-img-name {
  margin: 0;
  font-size: 12px;
  color: var(--ink, #1b2230);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mum-img-meta {
  margin: 0;
  font-size: 10px;
  color: var(--muted, #6e6557);
}
.mum-img-del {
  width: 24px;
  height: 24px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  background: transparent;
  border-radius: 50%;
  cursor: pointer;
  font-size: 14px;
  color: var(--muted, #6e6557);
  transition: all 0.15s;
}
.mum-img-del:hover:not(:disabled) {
  border-color: #c0392b;
  color: #c0392b;
}
.mum-img-del:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

/* —— Step2: 文本 textarea —— */
.mum-textarea {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  color: var(--ink, #1b2230);
  background: var(--paper, #faf5ee);
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 8px;
  padding: 12px;
  resize: vertical;
  outline: none;
  transition: border-color 0.15s;
  line-height: 1.7;
  min-height: 200px;
}
.mum-textarea:focus {
  border-color: var(--accent, #d9461f);
}
.mum-textarea:disabled {
  opacity: 0.5;
}

/* —— Step3: 公司岗位 grid —— */
.mum-meta-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
@media (max-width: 600px) {
  .mum-meta-grid {
    grid-template-columns: 1fr;
  }
}
.mum-meta-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.mum-meta-label {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 11px;
  letter-spacing: 0.06em;
  color: var(--muted, #6e6557);
}
.mum-req {
  color: var(--accent, #d9461f);
}
.mum-meta-input {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  color: var(--ink, #1b2230);
  background: var(--paper, #faf5ee);
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 6px;
  padding: 10px 12px;
  outline: none;
  transition: border-color 0.15s;
}
.mum-meta-input:focus {
  border-color: var(--accent, #d9461f);
}
.mum-meta-input:disabled {
  opacity: 0.5;
}

/* —— 简历页数偏好选择器（Step3）—— */
.mum-page-pref-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 18px;
}
.mum-page-pref-label {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 11px;
  letter-spacing: 0.06em;
  color: var(--muted, #6e6557);
}
.mum-page-pref-options {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
@media (max-width: 600px) {
  .mum-page-pref-options {
    grid-template-columns: 1fr;
  }
}
.mum-page-pref-option {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 8px;
  background: var(--paper, #faf5ee);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
}
.mum-page-pref-option:hover {
  border-color: var(--accent-soft, #f1b79c);
  background: rgba(217, 70, 31, 0.04);
}
.mum-page-pref-option.active {
  border-color: var(--accent, #d9461f);
  background: rgba(217, 70, 31, 0.06);
  box-shadow: 0 0 0 1px var(--accent, #d9461f) inset;
}
.mum-page-pref-radio {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.mum-page-pref-title {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1b2230);
}
.mum-page-pref-option.active .mum-page-pref-title {
  color: var(--accent, #d9461f);
}
.mum-page-pref-sub {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 11px;
  color: var(--muted, #6e6557);
  line-height: 1.4;
}

/* —— 错误 —— */
.mum-error {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  color: #c0392b;
  background: rgba(192, 57, 43, 0.06);
  border-left: 3px solid #c0392b;
  padding: 8px 12px;
  border-radius: 0 4px 4px 0;
}

/* —— foot —— */
.mum-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 14px 24px;
  border-top: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--paper, #faf5ee);
  flex-shrink: 0;
}
.mum-btn {
  padding: 9px 18px;
  border-radius: 8px;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s;
}
.mum-btn-ghost {
  background: transparent;
  color: var(--muted, #6e6557);
  border: 1px solid var(--gray-faint, #e5e0d8);
}
.mum-btn-ghost:hover:not(:disabled) {
  background: var(--bg, #f7f3ec);
  color: var(--ink, #1b2230);
}
.mum-btn-primary {
  background: var(--accent, #d9461f);
  color: #fff;
  border: 1px solid var(--accent, #d9461f);
}
.mum-btn-primary:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
}
.mum-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.mum-hidden {
  display: none !important;
}

/* —— Transition —— */
.mum-enter-active,
.mum-leave-active {
  transition: opacity 0.2s ease;
}
.mum-enter-active .mum,
.mum-leave-active .mum {
  transition: transform 0.22s ease, opacity 0.2s ease;
}
.mum-enter-from,
.mum-leave-to {
  opacity: 0;
}
.mum-enter-from .mum,
.mum-leave-to .mum {
  transform: translateY(8px) scale(0.98);
  opacity: 0;
}

/* —— 等待提示弹窗样式已迁出到 MatchingPanel.vue —— */
</style>
