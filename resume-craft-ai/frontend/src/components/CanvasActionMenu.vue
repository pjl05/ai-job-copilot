<script setup lang="ts">
/**
 * CanvasActionMenu — 简历画板选中态浮动操作面板（Phase 1.6 + Phase 1.7）
 *
 * 简历库三态隔离的核心入口组件。点选任一节点（上传简历卡 / 匹配版本卡）
 * 后，画板中央弹出本面板，提供：
 *   - 「进入分析 / 进入匹配」两个互斥动作
 *   - 「预览 / 下载」辅助动作（docx / pdf 两种格式）
 *
 * 设计要点：
 *   - 三态隔离：进入任一动作后父组件切到对应视图，本面板自动关闭
 *   - 节点信息透明：顶部展示选中节点的标题（公司 · 岗位 / 上传简历名）
 *   - 可关闭：右上 × 或按 Esc 关闭选中态
 *   - 视觉：Mac dock 风，半透明深色背景 + 暖色强调
 *   - 居中：上下左右均居中显示（不再偏下）
 *
 * 下载端点：
 *   - 匹配版本（kind=version）：GET /resume-versions/{vid}/export?format=docx|pdf
 *   - 上传简历（kind=resume）：GET /documents/{resume_id}/export（仅 docx，
 *     因为后端没有 format 参数；且需要 Document 渲染记录，否则 404）
 *
 * 预览端点：
 *   - 匹配版本：GET /resume-versions/{vid}/preview（PNG urls + 段落）
 *   - 上传简历：复用 useDocumentPreview（Phase 1.7 暂仅占位，后续接入）
 */
import { onMounted, onBeforeUnmount, computed, reactive, ref } from 'vue'
import axios from 'axios'
import { useMatchedResumeLibrary } from '@/composables/useMatchedResumeLibrary'
import { fetchVersionPreview, type VersionPreviewData } from '@/composables/useResumeVersions'

export interface CanvasActionTarget {
  /** 节点类型：'resume' = 上传简历；'version' = 匹配生成版 */
  kind: 'resume' | 'version'
  /** 标题：上传简历用 file_key 末段；匹配版本用 公司 · 岗位 */
  title: string
  /** 副标题：节点 meta（上传日期 / 匹配分） */
  subtitle?: string
  /** resume id（kind=resume 时） */
  resumeId?: string
  /** version id（kind=version 时） */
  versionId?: string
  /** 当前 job_matching_id（kind=version 时可能有） */
  jobMatchingId?: string | null
  /** 源 resume id（kind=version 时） */
  parentResumeId?: string
  /** 2026-09-13 统一简历模型：简历来源（'upload' | 'match_generated'）。
   *  匹配生成简历现在也是 kind='resume'，菜单与入口逻辑按此区分。 */
  sourceKind?: string
}

const props = defineProps<{
  target: CanvasActionTarget
}>()

const emit = defineEmits<{
  (e: 'enter-analysis'): void
  (e: 'enter-matching'): void
  (e: 'close'): void
}>()

const subtitleText = computed(() => props.target.subtitle ?? '')

// —— 操作状态 ——
const downloading = reactive<{ docx: boolean; pdf: boolean }>({ docx: false, pdf: false })
const previewing = ref(false)
const previewData = ref<VersionPreviewData | null>(null)
const previewPage = ref(0)
const previewError = ref('')

// —— 下载 ——
async function onDownload(format: 'docx' | 'pdf') {
  if (downloading[format]) return
  downloading[format] = true
  try {
    const t = props.target
    const isMatched = t.sourceKind === 'match_generated'
    if ((t.kind === 'version' && t.versionId) || (isMatched && t.resumeId)) {
      // 匹配生成简历：走 /resume-versions/{vid}/export（支持 docx + pdf）。
      // 统一简历模型下 version_id == resume.id，kind='version' 分支为旧数据兼容。
      const vid = t.kind === 'version' ? t.versionId : t.resumeId
      if (!vid) return
      const { downloadVersion } = useMatchedResumeLibrary()
      await downloadVersion(vid, format)
    } else if (t.kind === 'resume' && t.resumeId) {
      // 上传简历：调 /documents/{resume_id}/export（仅支持 docx）
      if (format === 'pdf') {
        alert('上传简历暂不支持 PDF 导出，请先生成匹配版本再下载 PDF')
        return
      }
      const { data } = await axios.get<{ url: string; filename: string }>(
        `/api/v1/documents/${t.resumeId}/export`,
      )
      triggerBrowserDownload(data.url, data.filename)
    }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string } }; message?: string }
    alert(err?.response?.data?.message || err?.message || '下载失败，请稍后重试')
  } finally {
    downloading[format] = false
  }
}

function triggerBrowserDownload(url: string, filename: string) {
  const a = document.createElement('a')
  a.href = url
  a.download = filename || 'resume.docx'
  a.style.display = 'none'
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  window.setTimeout(() => document.body.removeChild(a), 100)
}

// —— 预览 ——
// 2026-09-13 里程碑 6：上传简历和匹配生成简历统一走 /resume-versions/{rid}/preview
// （后端已切换为读 documents，versionId 实际就是 resume.id）。
async function onPreview() {
  const t = props.target
  previewing.value = true
  previewError.value = ''
  previewData.value = null
  previewPage.value = 0
  try {
    // versionId / resumeId 现在都对应一份 resume，统一调同一个预览端点
    const rid = t.kind === 'version' ? t.versionId : t.resumeId
    if (!rid) {
      previewError.value = '预览加载失败：缺少简历 id'
      return
    }
    previewData.value = await fetchVersionPreview(rid)
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string } }; message?: string }
    previewError.value =
      err?.response?.data?.message || err?.message || '预览加载失败，请稍后重试'
  }
}
function closePreview() {
  previewing.value = false
  previewData.value = null
  previewError.value = ''
  previewPage.value = 0
}
function prevPage() {
  if (previewPage.value > 0) previewPage.value -= 1
}
function nextPage() {
  const total = previewData.value?.preview_urls.length ?? 0
  if (previewPage.value < total - 1) previewPage.value += 1
}

// 上传简历不支持 PDF 下载（匹配生成简历支持）
const pdfDisabled = computed(
  () => props.target.kind === 'resume' && props.target.sourceKind !== 'match_generated',
)

function onAnalysis() { emit('enter-analysis') }
function onMatching() { emit('enter-matching') }
function onClose() { emit('close') }
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') onClose()
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <div class="cam-backdrop" @click.self="onClose">
      <div class="cam-menu" role="dialog" aria-modal="true">
        <button class="cam-close" title="关闭 (Esc)" @click="onClose">×</button>
        <!-- 节点信息头 -->
        <header class="cam-head">
          <span class="cam-tag" :class="`is-${target.kind}`">
            {{ target.kind === 'resume' ? '上传简历' : '匹配生成版' }}
          </span>
          <h3 class="cam-title">{{ target.title }}</h3>
          <p v-if="subtitleText" class="cam-sub">{{ subtitleText }}</p>
        </header>
        <!-- 两个互斥动作 -->
        <div class="cam-actions">
          <button class="cam-btn cam-btn--analysis" @click="onAnalysis">
            <span class="cam-btn-label">进入分析</span>
            <span class="cam-btn-hint">区域对话 · 不改版本</span>
          </button>
          <button class="cam-btn cam-btn--matching" @click="onMatching">
            <span class="cam-btn-label">进入匹配</span>
            <span class="cam-btn-hint">跑流水线 · 生成新版本</span>
          </button>
        </div>
        <!-- 辅助动作：预览 / 下载 -->
        <div class="cam-extras">
          <span class="cam-extras-label">辅助操作</span>
          <div class="cam-extras-row">
            <button class="cam-extra cam-extra--preview" @click="onPreview">
              <span class="cam-extra-text">预览</span>
            </button>
            <button
              class="cam-extra cam-extra--download"
              :disabled="downloading.docx"
              @click="onDownload('docx')"
            >
              <span class="cam-extra-text">{{ downloading.docx ? '下载中…' : '下载 DOCX' }}</span>
            </button>
            <button
              class="cam-extra cam-extra--download"
              :disabled="pdfDisabled || downloading.pdf"
              :title="pdfDisabled ? '上传简历暂不支持 PDF 导出' : ''"
              @click="onDownload('pdf')"
            >
              <span class="cam-extra-text">{{ downloading.pdf ? '下载中…' : '下载 PDF' }}</span>
            </button>
          </div>
        </div>
        <p class="cam-tip">分析 / 匹配是两种独立的工作模式，选择后会自动切换。</p>
      </div>

      <!-- 预览浮层（菜单右侧/下方展开） -->
      <Transition name="cam-preview">
        <div v-if="previewing" class="cam-preview-mask" @click.self="closePreview">
          <div class="cam-preview">
            <header class="cam-preview-head">
              <span class="cam-preview-title">预览 · {{ target.title }}</span>
              <button class="cam-preview-close" @click="closePreview">×</button>
            </header>
            <div class="cam-preview-body">
              <div v-if="!previewData && !previewError" class="cam-preview-state">
                <span class="cam-spin"></span>
                <p>加载预览中…</p>
              </div>
              <div v-else-if="previewError" class="cam-preview-state">
                <p class="cam-preview-err">{{ previewError }}</p>
              </div>
              <template v-else-if="previewData">
                <img
                  v-if="previewData.preview_urls[previewPage]"
                  :src="previewData.preview_urls[previewPage]"
                  class="cam-preview-img"
                  alt="简历预览"
                />
                <div v-if="previewData.preview_urls.length > 1" class="cam-preview-nav">
                  <button class="cam-nav-btn" :disabled="previewPage === 0" @click="prevPage">‹</button>
                  <span class="cam-nav-info">
                    {{ previewPage + 1 }} / {{ previewData.preview_urls.length }}
                  </span>
                  <button
                    class="cam-nav-btn"
                    :disabled="previewPage >= previewData.preview_urls.length - 1"
                    @click="nextPage"
                  >›</button>
                </div>
              </template>
            </div>
          </div>
        </div>
      </Transition>
    </div>
  </Teleport>
</template>

<style scoped>
.cam-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1050;
  background: rgba(20, 20, 20, 0.35);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  display: flex;
  align-items: center;     /* Phase 1.7 修复：居中而非偏下 */
  justify-content: center;
  padding: 24px;
  animation: cam-fade 0.18s ease;
}
@keyframes cam-fade { from { opacity: 0; } to { opacity: 1; } }

.cam-menu {
  position: relative;
  width: 480px;
  max-width: 100%;
  background: rgba(252, 249, 242, 0.98);
  border: 1px solid rgba(42, 40, 37, 0.18);
  border-radius: 16px;
  padding: 22px 24px 18px;
  box-shadow:
    0 24px 60px rgba(0, 0, 0, 0.28),
    0 0 0 6px rgba(252, 249, 242, 0.4);
  animation: cam-rise 0.22s cubic-bezier(0.34, 1.4, 0.64, 1);
}
@keyframes cam-rise {
  from { transform: translateY(12px) scale(0.97); opacity: 0; }
  to { transform: translateY(0) scale(1); opacity: 1; }
}

.cam-close {
  position: absolute;
  top: 12px;
  right: 14px;
  background: transparent;
  border: none;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  color: rgba(42, 40, 37, 0.4);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.cam-close:hover {
  background: rgba(42, 40, 37, 0.08);
  color: rgba(42, 40, 37, 0.7);
}

.cam-head {
  text-align: center;
  margin-bottom: 16px;
}
.cam-tag {
  display: inline-block;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 4px;
  letter-spacing: 0.06em;
  margin-bottom: 8px;
  font-family: 'Noto Sans SC', sans-serif;
}
.cam-tag.is-resume {
  background: var(--ink);
  color: var(--paper);
}
.cam-tag.is-version {
  background: #d97706;
  color: #fff;
}
.cam-title {
  margin: 0 0 4px;
  font-family: 'Noto Serif SC', serif;
  font-size: 17px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.92);
  letter-spacing: 0.02em;
  word-break: break-all;
}
.cam-sub {
  margin: 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.55);
}

.cam-actions {
  display: flex;
  gap: 10px;
  margin-bottom: 14px;
}
.cam-btn {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 14px 10px 12px;
  background: rgba(255, 255, 255, 0.7);
  border: 1.5px solid rgba(42, 40, 37, 0.14);
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.18s ease;
  font-family: 'Noto Sans SC', sans-serif;
}
.cam-btn:hover {
  background: var(--paper);
  transform: translateY(-2px);
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.08);
}
.cam-btn--analysis:hover {
  border-color: var(--ink);
}
.cam-btn--matching:hover {
  border-color: #d97706;
}
.cam-btn-label {
  font-size: 14px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.88);
}
.cam-btn-hint {
  font-size: 10.5px;
  color: rgba(42, 40, 37, 0.55);
  letter-spacing: 0.02em;
}

/* —— 辅助操作：预览 / 下载 —— */
.cam-extras {
  border-top: 1px dashed rgba(42, 40, 37, 0.12);
  padding-top: 12px;
  margin-bottom: 8px;
}
.cam-extras-label {
  display: block;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: rgba(42, 40, 37, 0.5);
  margin-bottom: 8px;
}
.cam-extras-row {
  display: flex;
  gap: 8px;
}
.cam-extra {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 8px 6px;
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid rgba(42, 40, 37, 0.14);
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.15s ease;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.82);
}
.cam-extra:hover:not(:disabled) {
  background: var(--paper);
  border-color: var(--ink);
  transform: translateY(-1px);
}
.cam-extra:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.cam-extra-text {
  white-space: nowrap;
}

.cam-tip {
  margin: 8px 0 0;
  text-align: center;
  font-size: 11px;
  color: rgba(42, 40, 37, 0.45);
  font-family: 'Noto Sans SC', sans-serif;
}

/* —— 预览浮层 —— */
.cam-preview-mask {
  position: fixed;
  inset: 0;
  z-index: 1060; /* 高于菜单的 1050 */
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.cam-preview {
  width: 720px;
  max-width: 100%;
  max-height: calc(100vh - 48px);
  background: var(--paper, #fff);
  border-radius: 12px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.4);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.cam-preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid rgba(42, 40, 37, 0.1);
  font-family: 'Noto Sans SC', sans-serif;
}
.cam-preview-title {
  font-size: 14px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.85);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: calc(100% - 32px);
}
.cam-preview-close {
  background: none;
  border: none;
  width: 28px;
  height: 28px;
  font-size: 20px;
  line-height: 1;
  color: rgba(42, 40, 37, 0.4);
  cursor: pointer;
  padding: 0;
}
.cam-preview-close:hover {
  color: rgba(42, 40, 37, 0.7);
}
.cam-preview-body {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 18px;
  gap: 12px;
}
.cam-preview-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 60px 0;
  color: rgba(42, 40, 37, 0.5);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
}
.cam-preview-err {
  color: #dc2626;
  margin: 0;
}
.cam-spin {
  width: 24px;
  height: 24px;
  border: 2px solid rgba(217, 119, 6, 0.2);
  border-top-color: #d97706;
  border-radius: 50%;
  animation: cam-spin 0.8s linear infinite;
}
@keyframes cam-spin {
  to { transform: rotate(360deg); }
}
.cam-preview-img {
  max-width: 100%;
  height: auto;
  border: 1px solid rgba(42, 40, 37, 0.08);
  border-radius: 4px;
}
.cam-preview-nav {
  display: flex;
  align-items: center;
  gap: 12px;
}
.cam-nav-btn {
  width: 34px;
  height: 34px;
  border: 1px solid rgba(42, 40, 37, 0.18);
  border-radius: 6px;
  background: var(--paper);
  cursor: pointer;
  font-size: 18px;
  color: rgba(42, 40, 37, 0.7);
}
.cam-nav-btn:hover:not(:disabled) {
  border-color: #d97706;
  color: #d97706;
}
.cam-nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.cam-nav-info {
  font-family: var(--font-mono, monospace);
  font-size: 13px;
  color: rgba(42, 40, 37, 0.65);
}

.cam-preview-enter-active,
.cam-preview-leave-active {
  transition: opacity 0.18s ease;
}
.cam-preview-enter-active .cam-preview,
.cam-preview-leave-active .cam-preview {
  transition: transform 0.22s cubic-bezier(0.34, 1.4, 0.64, 1), opacity 0.18s ease;
}
.cam-preview-enter-from,
.cam-preview-leave-to {
  opacity: 0;
}
.cam-preview-enter-from .cam-preview,
.cam-preview-leave-to .cam-preview {
  opacity: 0;
  transform: translateY(8px) scale(0.98);
}
</style>