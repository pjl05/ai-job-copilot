<script setup lang="ts">
/**
 * Step6Photo —— 证件照
 * --------------------------------------------------------------
 * 上传 + 预览，或选占位图（url=null）。
 * 复用 resume store 的 STS 直传 OSS 能力（upload_dir='avatars'）。
 * 存 state.photo = {url}。
 */
import { computed, ref } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'
import { useResumeStore } from '../../stores/resume'
import { useUserProfileSourceStore } from '../../stores/userProfileSource'

const guidedStore = useGuidedResumeStore()
const resumeStore = useResumeStore()
const profileStore = useUserProfileSourceStore()

const photoUrl = ref<string | null>(guidedStore.photo.url || profileStore.source.avatar_url)
const uploading = ref(false)
const uploadProgress = ref(0)
const errorMsg = ref('')
const fileInput = ref<HTMLInputElement | null>(null)

function pickFile() {
  fileInput.value?.click()
}

async function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  errorMsg.value = ''

  // 校验图片
  if (!file.type.startsWith('image/')) {
    errorMsg.value = '请上传图片文件（JPG / PNG）'
    input.value = ''
    return
  }
  if (file.size > 5 * 1024 * 1024) {
    errorMsg.value = '图片不能超过 5MB'
    input.value = ''
    return
  }

  uploading.value = true
  uploadProgress.value = 0
  try {
    const suffix = file.name.split('.').pop() || 'jpg'
    const cred = await resumeStore.requestStsCredential(suffix, 'avatars')
    await resumeStore.putObjectToOss(cred, file, (p) => {
      uploadProgress.value = p
    })
    const url = `${cred.endpoint}/${cred.key_prefix}`
    photoUrl.value = url
    await profileStore.patchAvatar(url)
    flushLocal()
  } catch (err: any) {
    errorMsg.value = err?.message || '上传失败，请重试'
  } finally {
    uploading.value = false
    input.value = ''
  }
}

async function removePhoto() {
  photoUrl.value = null
  errorMsg.value = ''
  await profileStore.patchAvatar(null)
  flushLocal()
}

function flushLocal() {
  const photoState = { url: photoUrl.value }
  if (guidedStore.session) {
    guidedStore.session.state_json = { ...guidedStore.state, photo: photoState }
  }
  guidedStore.scheduleSave({ photo: photoState })
}
</script>

<template>
  <div class="s6">
    <header class="s6-head">
      <h2 class="s6-title">证件照</h2>
      <p class="s6-desc">请上传一张清晰的证件照（必填）。</p>
    </header>

    <div class="s6-body">
      <!-- 预览区 -->
      <div class="s6-preview">
        <div v-if="photoUrl" class="s6-photo" :style="{ backgroundImage: `url(${photoUrl})` }" />
        <div v-else class="s6-placeholder">
          <span class="s6-placeholder-icon">👤</span>
          <span class="s6-placeholder-text">尚未上传</span>
        </div>
        <div v-if="uploading" class="s6-overlay">
          <div class="s6-progress-bar"><span :style="{ width: uploadProgress + '%' }" /></div>
          <span class="s6-progress-text">{{ uploadProgress }}%</span>
        </div>
      </div>

      <!-- 操作区 -->
      <div class="s6-actions">
        <input ref="fileInput" type="file" accept="image/*" hidden @change="onFileChange">
        <button class="s6-btn s6-upload" type="button" :disabled="uploading" @click="pickFile">
          {{ uploading ? '上传中…' : (photoUrl ? '更换照片' : '上传照片') }}
        </button>
        <button v-if="photoUrl" class="s6-btn s6-skip" type="button" :disabled="uploading" @click="removePhoto">
          移除照片
        </button>
        <p class="s6-tip">支持 JPG / PNG，建议尺寸 295×413（标准证件照），不超过 5MB。本步骤必须上传证件照后才能继续。</p>
        <p v-if="errorMsg" class="s6-err">{{ errorMsg }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.s6-head { margin-bottom: 24px; }
.s6-title { font-family: var(--font-serif-cn); font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s6-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s6-body { display: flex; gap: 28px; align-items: flex-start; }
.s6-preview {
  position: relative;
  width: 160px; height: 210px;
  border: 1px solid var(--line); border-radius: var(--r-md);
  overflow: hidden; flex-shrink: 0; background: var(--paper);
}
.s6-photo {
  width: 100%; height: 100%; background-size: cover; background-position: center;
}
.s6-placeholder {
  width: 100%; height: 100%; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 8px; color: var(--gray-light);
}
.s6-placeholder-icon { font-size: 48px; opacity: 0.5; }
.s6-placeholder-text { font-size: 12px; font-family: var(--font-mono); }
.s6-overlay {
  position: absolute; inset: 0; background: rgba(15, 20, 31, 0.6);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px;
}
.s6-progress-bar { width: 70%; height: 4px; background: rgba(255,255,255,0.2); border-radius: 2px; overflow: hidden; }
.s6-progress-bar > span { display: block; height: 100%; background: var(--accent); transition: width 0.2s ease; }
.s6-progress-text { color: #fff; font-size: 12px; font-family: var(--font-mono); }

.s6-actions { display: flex; flex-direction: column; gap: 10px; flex: 1; }
.s6-btn {
  padding: 12px 22px; border-radius: 999px; font-family: var(--font-body); font-size: 14px;
  cursor: pointer; transition: all 0.2s ease; border: 1px solid var(--ink);
}
.s6-upload { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.s6-upload:hover:not(:disabled) { background: var(--accent); border-color: var(--accent); }
.s6-upload:disabled { opacity: 0.5; cursor: not-allowed; }
.s6-skip { background: transparent; color: var(--muted); border-color: var(--line); }
.s6-skip:hover { border-color: var(--ink); color: var(--ink); }
.s6-tip { font-size: 12px; color: var(--gray-light); line-height: 1.6; margin: 4px 0 0; }
.s6-err { color: var(--accent); font-size: 13px; margin: 0; }

@media (max-width: 600px) {
  .s6-body { flex-direction: column; align-items: center; }
}
</style>
