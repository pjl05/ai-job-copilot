<script setup lang="ts">
/**
 * MatchedStackOverlay — 点堆叠后的「规则排列」选择浮层
 *
 * - Teleport 到 body，半透明遮罩；无论堆叠在画板何处都不被裁切。
 * - 卡牌规则网格排列（flex wrap 居中），无随机旋转，整齐易选。
 * - 每张卡牌展示版本首页 PNG 缩略图（useVersionThumbnail 懒加载）。
 * - 每张卡牌底部含操作按钮：预览 / 面试指南 / DOCX / PDF 下载。
 * - click 卡片主体 → emit select(version) → 父进入匹配模式。
 * - click 预览 → 弹出完整简历预览弹窗（多页 PNG，可翻页）。
 * - click 遮罩 / Esc → emit close。
 */
import { computed, onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { type MatchedResumeVersionItem, useMatchedResumeLibrary } from '@/composables/useMatchedResumeLibrary'
import { useVersionThumbnail } from '@/composables/useVersionThumbnail'
import { useResumeVersions, type VersionPreviewData } from '@/composables/useResumeVersions'

const props = defineProps<{
  versions: MatchedResumeVersionItem[]
  company: string
  position: string
}>()

const emit = defineEmits<{
  (e: 'select', version: MatchedResumeVersionItem): void
  (e: 'close'): void
}>()

const router = useRouter()
const { downloadVersion } = useMatchedResumeLibrary()
const { getThumbEntry, ensureThumbnail } = useVersionThumbnail()
const { fetchVersionPreview } = useResumeVersions()

const title = computed(() => {
  const c = props.company || '未知公司'
  const p = props.position || '岗位'
  return `${c} · ${p}`
})

function formatDate(s: string): string {
  try {
    return new Date(s).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
  } catch {
    return ''
  }
}

// —— 下载状态（每张卡片独立）——
const downloadingMap = reactive<Record<string, 'docx' | 'pdf' | null>>({})

async function onDownload(v: MatchedResumeVersionItem, format: 'docx' | 'pdf') {
  if (downloadingMap[v.version_id]) return
  downloadingMap[v.version_id] = format
  try {
    await downloadVersion(v.version_id, format)
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string } }; message?: string }
    alert(err?.response?.data?.message || err?.message || '下载失败，请稍后重试')
  } finally {
    downloadingMap[v.version_id] = null
  }
}

// —— 面试指南跳转 ——
function onViewGuide(v: MatchedResumeVersionItem) {
  if (!v.interview_guide_id) return
  router.push({
    path: `/interview-guide/${v.interview_guide_id}`,
    query: { back: '/workspace/resume' },
  })
}

// —— 网申包跳转 —— 跳投递专区 tab=appack，带 packId 优先，jobMatchingId 兜底
function onViewAppPack(v: MatchedResumeVersionItem) {
  const params: Record<string, string> = { tab: 'appack' }
  if (v.application_pack_id) {
    params.packId = v.application_pack_id
  } else if (v.job_matching_id) {
    params.jobMatchingId = v.job_matching_id
  } else {
    return
  }
  router.push({
    path: '/workspace/delivery',
    query: params,
  })
}

// —— 预览弹窗 ——
const previewVersion = ref<MatchedResumeVersionItem | null>(null)
const previewData = ref<VersionPreviewData | null>(null)
const previewLoading = ref(false)
const previewError = ref('')
const previewPage = ref(0)

async function onPreview(v: MatchedResumeVersionItem) {
  previewVersion.value = v
  previewLoading.value = true
  previewError.value = ''
  previewData.value = null
  previewPage.value = 0
  try {
    previewData.value = await fetchVersionPreview(v.version_id)
  } catch {
    previewError.value = '预览加载失败，请稍后重试'
  } finally {
    previewLoading.value = false
  }
}
function closePreview() {
  previewVersion.value = null
  previewData.value = null
  previewError.value = ''
  previewPage.value = 0
}
function prevPreviewPage() {
  if (previewPage.value > 0) previewPage.value -= 1
}
function nextPreviewPage() {
  const total = previewData.value?.preview_urls.length ?? 0
  if (previewPage.value < total - 1) previewPage.value += 1
}

function onSelect(v: MatchedResumeVersionItem) {
  emit('select', v)
}
function onBackdrop() {
  emit('close')
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    // 预览弹窗打开时优先关预览
    if (previewVersion.value) closePreview()
    else emit('close')
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  // 浮层打开时直接加载所有版本缩略图（数量通常 1-5，无性能压力）
  for (const v of props.versions) {
    ensureThumbnail(v.version_id).catch(() => {})
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <Teleport to="body">
    <div class="mso-backdrop" @click.self="onBackdrop">
      <div class="mso-overlay">
        <div class="mso-head">
          <span class="mso-title">{{ title }}</span>
          <span class="mso-sub">{{ versions.length }} 个版本 · 点击卡片进入匹配</span>
          <button class="mso-close" title="关闭" @click="onBackdrop">×</button>
        </div>

        <div class="mso-grid">
          <div
            v-for="v in versions"
            :key="v.version_id"
            class="mso-card"
            @click="onSelect(v)"
          >
            <!-- 缩略图区（3:4） -->
            <div class="mso-thumb">
              <img
                v-if="getThumbEntry(v.version_id).status === 'ready' && getThumbEntry(v.version_id).url"
                :src="getThumbEntry(v.version_id).url!"
                alt="简历版本预览"
                class="mso-thumb-img"
                draggable="false"
              />
              <div v-else class="mso-thumb-ph">
                <span v-if="getThumbEntry(v.version_id).status === 'loading'" class="mso-spin"></span>
                <span v-else-if="getThumbEntry(v.version_id).status === 'failed'" class="mso-thumb-err">加载失败</span>
                <span v-else class="mso-thumb-idle">简历版本</span>
              </div>
              <!-- 匹配分角标 -->
              <span class="mso-score">{{ v.match_score != null ? Math.round(v.match_score) + '%' : '—' }}</span>
              <!-- hover 缩略图提示 -->
              <span class="mso-thumb-tip">点击进入该匹配历史</span>
            </div>

            <!-- 信息条 -->
            <div class="mso-info">
              <span class="mso-vname">{{ v.version_name || '版本' }}</span>
              <span class="mso-vdate">{{ formatDate(v.created_at) }}</span>
            </div>

            <!-- 操作按钮（阻止冒泡，避免触发进入匹配） -->
            <div class="mso-actions" @click.stop>
              <!-- 预览按钮（主操作，独占一行） -->
              <button
                type="button"
                class="mso-btn mso-btn-preview"
                @click="onPreview(v)"
              >预览</button>
              <!-- 面试指南 / 网申包（一行两个，页面跳转类） -->
              <button
                type="button"
                class="mso-btn mso-btn-guide"
                :disabled="!v.interview_guide_id"
                @click="onViewGuide(v)"
              >{{ v.interview_guide_id ? '面试指南' : '指南未生成' }}</button>
              <button
                type="button"
                class="mso-btn mso-btn-apppack"
                :disabled="!v.application_pack_id && !v.job_matching_id"
                @click="onViewAppPack(v)"
              >{{ v.application_pack_id ? '网申包' : '未生成' }}</button>
              <!-- DOCX / PDF（一行两个，下载类） -->
              <button
                type="button"
                class="mso-btn"
                :disabled="!!downloadingMap[v.version_id]"
                @click="onDownload(v, 'docx')"
              >{{ downloadingMap[v.version_id] === 'docx' ? '…' : 'DOCX' }}</button>
              <button
                type="button"
                class="mso-btn"
                :disabled="!!downloadingMap[v.version_id]"
                @click="onDownload(v, 'pdf')"
              >{{ downloadingMap[v.version_id] === 'pdf' ? '…' : 'PDF' }}</button>
            </div>
          </div>
        </div>

        <div class="mso-hint">点击卡片进入匹配 · Esc 关闭</div>
      </div>
    </div>

    <!-- 预览弹窗（z-index 高于 overlay） -->
    <div v-if="previewVersion" class="mso-preview" @click.self="closePreview">
      <div class="mso-preview-box">
        <header class="mso-preview-head">
          <span class="mso-preview-title">
            版本预览 · {{ previewVersion.version_name || '简历' }}
          </span>
          <button class="mso-preview-close" title="关闭" @click="closePreview">×</button>
        </header>
        <div class="mso-preview-body">
          <div v-if="previewLoading" class="mso-preview-state">
            <span class="mso-spin mso-spin-lg"></span>
            <p>加载预览中…</p>
          </div>
          <div v-else-if="previewError" class="mso-preview-state">
            <p>{{ previewError }}</p>
          </div>
          <template v-else-if="previewData">
            <img
              v-if="previewData.preview_urls[previewPage]"
              :src="previewData.preview_urls[previewPage]"
              class="mso-preview-img"
              alt="简历版本预览"
            />
            <div v-if="previewData.preview_urls.length > 1" class="mso-preview-nav">
              <button
                class="mso-nav-btn"
                :disabled="previewPage === 0"
                @click="prevPreviewPage"
              >‹</button>
              <span class="mso-nav-info">
                {{ previewPage + 1 }} / {{ previewData.preview_urls.length }}
              </span>
              <button
                class="mso-nav-btn"
                :disabled="previewPage >= previewData.preview_urls.length - 1"
                @click="nextPreviewPage"
              >›</button>
            </div>
          </template>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.mso-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: rgba(40, 38, 33, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  animation: mso-fade 0.18s ease;
}
@keyframes mso-fade { from { opacity: 0; } to { opacity: 1; } }

.mso-overlay {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 18px;
  width: 94%;
  max-width: 920px;
  max-height: 88vh;
}
.mso-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  color: #fff;
  text-shadow: 0 1px 4px rgba(0, 0, 0, 0.4);
  position: relative;
}
.mso-title {
  font-family: var(--font-serif-cn);
  font-size: 17px;
  font-weight: 700;
}
.mso-sub {
  font-size: 13px;
  font-weight: 600;
  color: rgba(255, 248, 235, 1);
  opacity: 1;
  text-shadow: 0 2px 6px rgba(0, 0, 0, 0.5);
  letter-spacing: 0.04em;
}
.mso-close {
  position: absolute;
  right: -36px;
  top: -6px;
  background: rgba(255, 255, 255, 0.12);
  border: none;
  color: #fff;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  transition: background 0.18s;
}
.mso-close:hover { background: rgba(255, 255, 255, 0.25); }

/* —— 规则网格排列 —— */
.mso-grid {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 20px;
  width: 100%;
  padding: 4px;
  overflow-y: auto;
  overflow-x: hidden;
}

.mso-card {
  width: 190px;
  background: var(--paper);
  border: 2px solid #d97706;
  border-radius: 10px;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}
.mso-card:hover {
  transform: translateY(-4px);
  box-shadow: 0 10px 28px rgba(217, 119, 6, 0.35);
  border-color: #c2410c;
}

/* —— 缩略图区 —— */
.mso-thumb {
  width: 100%;
  aspect-ratio: 3 / 4;
  background: #f7f7f8;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  position: relative;
}
.mso-thumb-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: top center;
  background: #fff;
  pointer-events: none;
}
.mso-thumb-ph {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #aaa;
  font-size: 14px;
}
.mso-thumb-idle { opacity: 0.6; font-family: var(--font-body); }
.mso-thumb-err { color: #dc2626; font-size: 13px; }
.mso-spin {
  width: 24px; height: 24px;
  border: 2px solid #fde6c4;
  border-top-color: #d97706;
  border-radius: 50%;
  animation: mso-spin 0.8s linear infinite;
  display: inline-block;
}
.mso-spin-lg {
  width: 32px; height: 32px;
  border-width: 3px;
}
@keyframes mso-spin { to { transform: rotate(360deg); } }

.mso-score {
  position: absolute;
  top: 7px;
  right: 7px;
  background: rgba(217, 119, 6, 0.92);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 5px;
  font-family: var(--font-mono);
}
/* 缩略图 hover 气泡提示：显示在缩略图下方/上方自适应 */
.mso-thumb-tip {
  position: absolute;
  bottom: calc(100% + 8px);
  left: 50%;
  transform: translateX(-50%) translateY(4px);
  width: 180px;
  padding: 8px 10px;
  background: rgba(42, 40, 37, 0.96);
  color: rgba(250, 246, 236, 1);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  line-height: 1.5;
  text-align: center;
  border-radius: 8px;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.28);
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  transition: all 0.2s ease;
  z-index: 10;
  white-space: nowrap;
}
.mso-thumb-tip::after {
  content: '';
  position: absolute;
  top: 100%;
  left: 50%;
  transform: translateX(-50%);
  border: 5px solid transparent;
  border-top-color: rgba(42, 40, 37, 0.96);
}
.mso-thumb:hover .mso-thumb-tip {
  opacity: 1;
  visibility: visible;
  transform: translateX(-50%) translateY(0);
}

/* —— 信息条 —— */
.mso-info {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  gap: 6px;
  border-bottom: 1px solid #fde6c4;
}
.mso-vname {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.mso-vdate {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  flex-shrink: 0;
}

/* —— 操作按钮 —— */
.mso-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 12px;
}
.mso-btn {
  padding: 5px 8px;
  font-size: 12px;
  font-weight: 600;
  border: 1px solid #e8e8ea;
  border-radius: 6px;
  background: #fff;
  color: var(--ink);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s, opacity 0.15s;
  text-align: center;
}
.mso-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
/* 预览按钮：独占一行，深色突出 */
.mso-btn-preview {
  width: 100%;
  background: var(--ink);
  border-color: var(--ink);
  color: #fff;
  margin-bottom: 2px;
}
.mso-btn-preview:hover {
  background: #333;
  border-color: #333;
  color: #fff;
}
/* 面试指南 / 网申包 / DOCX / PDF：非预览按钮 flex 平分，允许自动换行 */
.mso-btn-guide,
.mso-btn-apppack,
.mso-btn:not(.mso-btn-preview) {
  flex: 1 1 calc(50% - 3px);
  min-width: 0;
}
.mso-btn:hover:not(:disabled):not(.mso-btn-preview):not(.mso-btn-guide):not(.mso-btn-apppack) {
  border-color: #d97706;
  color: #d97706;
}
.mso-btn-guide {
  background: #d97706;
  border-color: #d97706;
  color: #fff;
}
.mso-btn-guide:hover:not(:disabled) {
  background: #c2410c;
  border-color: #c2410c;
  color: #fff;
}
/* 网申包按钮：中性灰，低调与纸张暖背景协调 */
.mso-btn-apppack {
  background: #7b7877;
  border-color: #7b7877;
  color: #fff;
}
.mso-btn-apppack:hover:not(:disabled) {
  background: #5c5a59;
  border-color: #5c5a59;
  color: #fff;
}

.mso-hint {
  color: #fff;
  font-size: 11px;
  opacity: 0.7;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.4);
}

/* —— 预览弹窗 —— */
.mso-preview {
  position: fixed;
  inset: 0;
  z-index: 1100;
  background: rgba(0, 0, 0, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  animation: mso-fade 0.18s ease;
}
.mso-preview-box {
  background: var(--paper, #fff);
  border-radius: 10px;
  max-width: 900px;
  width: 100%;
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  box-shadow: 0 20px 60px rgba(0, 0,0,0.4);
}
.mso-preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #eee;
}
.mso-preview-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}
.mso-preview-close {
  background: none;
  border: none;
  font-size: 24px;
  line-height: 1;
  cursor: pointer;
  color: var(--muted, #888);
  padding: 0 4px;
}
.mso-preview-close:hover { color: var(--ink); }
.mso-preview-body {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 16px;
  gap: 12px;
}
.mso-preview-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 48px 0;
  color: var(--muted, #888);
}
.mso-preview-img {
  max-width: 100%;
  height: auto;
  border: 1px solid #eee;
  border-radius: 4px;
}
.mso-preview-nav {
  display: flex;
  align-items: center;
  gap: 12px;
}
.mso-nav-btn {
  width: 34px;
  height: 34px;
  border: 1px solid #e8e8ea;
  border-radius: 6px;
  background: #fff;
  cursor: pointer;
  font-size: 20px;
  color: var(--ink);
}
.mso-nav-btn:hover:not(:disabled) {
  border-color: #d97706;
  color: #d97706;
}
.mso-nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.mso-nav-info {
  font-size: 13px;
  color: var(--muted);
  font-family: var(--font-mono);
}
</style>
