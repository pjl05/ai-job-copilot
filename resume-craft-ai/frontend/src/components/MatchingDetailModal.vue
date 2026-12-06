<script setup lang="ts">
/**
 * MatchingDetailModal — 匹配历史详情悬浮界面
 *
 * 三栏布局：
 *   左：原简历全貌（PNG 多页可翻页）
 *   中：匹配的岗位 JD 信息卡片（公司 / 岗位 / 匹配分 / JD 原文 / 关键要求 / 风险）
 *   右：适配 JD 的新简历（多版本可切换；选定版本后展示 PNG 全貌可翻页）
 *
 * 数据源（均通过模块级单例以外的 axios 直连，避免与 LeftPanel 状态冲突）：
 *   - 原简历预览：GET /api/v1/documents/{resumeId}
 *   - 版本列表：  GET /api/v1/resumes/{resumeId}/versions（按 job_matching_id 过滤 MATCH_GENERATED）
 *   - 版本预览：  GET /api/v1/resume-versions/{versionId}/preview
 *
 * 关闭：Esc / 点击遮罩 / 右上角 × 按钮。
 */
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import type { DocumentData } from '@/types/document'
import { useResumeVersions, type VersionPreviewData, type ResumeVersionRead } from '@/composables/useResumeVersions'
import type { JobMatching } from '@/stores/jobMatching'

const props = defineProps<{
  open: boolean
  jm: JobMatching | null
  resumeId: string | null
}>()

const emit = defineEmits<{
  (e: 'close'): void
}>()

const API_BASE = '/api/v1'
const { fetchVersionPreview } = useResumeVersions()

// ============================================================
// 左栏：原简历预览
// ============================================================
const originalDoc = ref<DocumentData | null>(null)
const originalLoading = ref(false)
const originalError = ref('')
const originalPage = ref(0)

async function loadOriginal(resumeId: string) {
  originalLoading.value = true
  originalError.value = ''
  originalDoc.value = null
  originalPage.value = 0
  try {
    const res = await axios.get<DocumentData>(`${API_BASE}/documents/${resumeId}`)
    if (res.data.status === 'READY') {
      originalDoc.value = res.data
    } else {
      // 非 READY（RENDERING / FAILED）→ 触发一次渲染
      const r = await axios.post<DocumentData>(`${API_BASE}/documents/${resumeId}/render`)
      originalDoc.value = r.data
    }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    originalError.value = err?.response?.data?.detail || err?.message || '原简历加载失败'
  } finally {
    originalLoading.value = false
  }
}

function originalPrev() {
  if (originalPage.value > 0) originalPage.value -= 1
}
function originalNext() {
  const total = originalDoc.value?.preview_urls.length ?? 0
  if (originalPage.value < total - 1) originalPage.value += 1
}

// ============================================================
// 中栏：JD 信息（直接读 jm props，无需额外请求）
// ============================================================
const company = computed(() => props.jm?.company_name?.trim() || '未命名公司')
const position = computed(() => props.jm?.position_title?.trim() || '未命名岗位')
const matchScore = computed(() => props.jm?.match_score)
const jdText = computed(() => props.jm?.job_content?.trim() || '')
const requirementSummary = computed(() => props.jm?.requirement_summary?.trim() || '')
const riskAnalysis = computed(() => props.jm?.risk_analysis?.trim() || '')
const strategy = computed(() => props.jm?.strategy?.trim() || '')
const jobImageUrl = computed(() => props.jm?.job_image_url || '')
const createdAt = computed(() => {
  const iso = props.jm?.created_at
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return ''
  }
})
const statusLabel = computed(() => {
  switch (props.jm?.status) {
    case 'PENDING': return '排队中'
    case 'EXTRACTING': return '识别中'
    case 'ANALYZING': return '分析中'
    case 'DONE': return '已完成'
    case 'FAILED': return '失败'
    default: return ''
  }
})

/** JD 文本超长时折叠展示，点击展开。 */
const jdExpanded = ref(false)
const JD_PREVIEW_LIMIT = 280
const jdPreview = computed(() => {
  const t = jdText.value
  if (!t) return ''
  if (t.length <= JD_PREVIEW_LIMIT) return t
  return jdExpanded.value ? t : t.slice(0, JD_PREVIEW_LIMIT) + '…'
})
const jdCanToggle = computed(() => jdText.value.length > JD_PREVIEW_LIMIT)

/** 通用长文本折叠：关键要求 / 风险分析 / 适配策略 各自独立展开状态。
 *  默认折叠（超 BLOCK_PREVIEW_LIMIT 字），避免中栏被任一长文本撑满导致下方内容看不到。 */
const BLOCK_PREVIEW_LIMIT = 200
const reqExpanded = ref(false)
const riskExpanded = ref(false)
const strategyExpanded = ref(false)

function blockPreview(text: string, expanded: boolean): string {
  if (!text) return ''
  if (text.length <= BLOCK_PREVIEW_LIMIT) return text
  return expanded ? text : text.slice(0, BLOCK_PREVIEW_LIMIT) + '…'
}
function canToggleBlock(text: string): boolean {
  return text.length > BLOCK_PREVIEW_LIMIT
}
const reqPreview = computed(() => blockPreview(requirementSummary.value, reqExpanded.value))
const reqCanToggle = computed(() => canToggleBlock(requirementSummary.value))
const riskPreview = computed(() => blockPreview(riskAnalysis.value, riskExpanded.value))
const riskCanToggle = computed(() => canToggleBlock(riskAnalysis.value))
const strategyPreview = computed(() => blockPreview(strategy.value, strategyExpanded.value))
const strategyCanToggle = computed(() => canToggleBlock(strategy.value))

// ============================================================
// 右栏：匹配生成的新简历版本（按 job_matching_id 过滤）
// ============================================================
const versions = ref<ResumeVersionRead[]>([])
const versionsLoading = ref(false)
const versionsError = ref('')
const currentVersionId = ref<string | null>(null)
const versionPreview = ref<VersionPreviewData | null>(null)
const versionPreviewLoading = ref(false)
const versionPreviewError = ref('')
const versionPage = ref(0)

const currentVersion = computed(
  () => versions.value.find((v) => v.id === currentVersionId.value) || null,
)

async function loadVersions(resumeId: string, jmId: string) {
  versionsLoading.value = true
  versionsError.value = ''
  versions.value = []
  currentVersionId.value = null
  versionPreview.value = null
  versionPage.value = 0
  try {
    const { data } = await axios.get<{ items: ResumeVersionRead[]; total: number }>(
      `${API_BASE}/resumes/${resumeId}/versions`,
    )
    // 仅保留：MATCH_GENERATED 且属于本次 job_matching
    const filtered = (data.items || []).filter(
      (v) =>
        v.source_type === 'MATCH_GENERATED' && v.job_matching_id === jmId,
    )
    versions.value = filtered
    if (filtered.length > 0) {
      currentVersionId.value = filtered[0].id
    }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string } }; message?: string }
    versionsError.value = err?.response?.data?.message || err?.message || '版本加载失败'
  } finally {
    versionsLoading.value = false
  }
}

async function loadVersionPreview(versionId: string) {
  versionPreviewLoading.value = true
  versionPreviewError.value = ''
  versionPreview.value = null
  versionPage.value = 0
  try {
    versionPreview.value = await fetchVersionPreview(versionId)
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string } }; message?: string }
    versionPreviewError.value = err?.response?.data?.message || err?.message || '版本预览加载失败'
  } finally {
    versionPreviewLoading.value = false
  }
}

function selectVersion(vid: string) {
  if (currentVersionId.value === vid) return
  currentVersionId.value = vid
}

function versionPrev() {
  if (versionPage.value > 0) versionPage.value -= 1
}
function versionNext() {
  const total = versionPreview.value?.preview_urls.length ?? 0
  if (versionPage.value < total - 1) versionPage.value += 1
}

function formatVersionDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    })
  } catch {
    return ''
  }
}

// ============================================================
// 弹窗生命周期：open=true 时按 jm + resumeId 并行加载三栏数据
// ============================================================
async function loadAll() {
  const jm = props.jm
  const rid = props.resumeId
  if (!jm || !rid) return
  // 左 + 右并行（中栏直接读 props.jm）
  await Promise.all([
    loadOriginal(rid),
    loadVersions(rid, jm.id),
  ])
}

watch(
  () => props.open,
  (open) => {
    if (open) loadAll()
  },
)

watch(currentVersionId, (vid) => {
  if (vid) loadVersionPreview(vid)
})

function onClose() {
  emit('close')
}

function onBackdrop(e: MouseEvent) {
  // 仅点击遮罩本体（非内部内容）才关闭
  if (e.target === e.currentTarget) emit('close')
}

function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape' && props.open) emit('close')
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  if (props.open) loadAll()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="mdm-backdrop" @click="onBackdrop">
      <div class="mdm-overlay" role="dialog" aria-modal="true">
        <!-- 头部 -->
        <header class="mdm-head">
          <div class="mdm-head-title">
            <span class="mdm-head-dot"></span>
            <span class="mdm-head-text">
              匹配详情 · {{ company }} · {{ position }}
            </span>
            <span v-if="statusLabel" class="mdm-head-status">{{ statusLabel }}</span>
            <span v-if="matchScore != null" class="mdm-head-score">
              SCORE {{ matchScore }}
            </span>
          </div>
          <button class="mdm-close" title="关闭" @click="onClose">×</button>
        </header>

        <!-- 三栏主体 -->
        <div class="mdm-body">
          <!-- ============ 左栏：原简历 ============ -->
          <section class="mdm-col mdm-col-left">
            <div class="mdm-col-head">
              <span class="mdm-col-label">原简历</span>
              <span v-if="originalDoc" class="mdm-col-meta">
                {{ originalDoc.preview_urls.length }} 页
              </span>
            </div>
            <div class="mdm-col-content">
              <div v-if="originalLoading" class="mdm-state">
                <span class="mdm-spin"></span>
                <p>加载原简历…</p>
              </div>
              <div v-else-if="originalError" class="mdm-state mdm-state-err">
                <p>{{ originalError }}</p>
              </div>
              <template v-else-if="originalDoc && originalDoc.preview_urls.length">
                <img
                  v-if="originalDoc.preview_urls[originalPage]"
                  :src="originalDoc.preview_urls[originalPage]"
                  class="mdm-page-img"
                  alt="原简历预览"
                />
                <div v-if="originalDoc.preview_urls.length > 1" class="mdm-page-nav">
                  <button
                    class="mdm-nav-btn"
                    :disabled="originalPage === 0"
                    @click="originalPrev"
                  >‹</button>
                  <span class="mdm-nav-info">
                    {{ originalPage + 1 }} / {{ originalDoc.preview_urls.length }}
                  </span>
                  <button
                    class="mdm-nav-btn"
                    :disabled="originalPage >= originalDoc.preview_urls.length - 1"
                    @click="originalNext"
                  >›</button>
                </div>
              </template>
              <div v-else class="mdm-state">
                <p>暂无原简历预览</p>
              </div>
            </div>
          </section>

          <!-- ============ 中栏：JD 信息卡片 ============ -->
          <section class="mdm-col mdm-col-mid">
            <div class="mdm-col-head">
              <span class="mdm-col-label">岗位 JD</span>
              <span v-if="createdAt" class="mdm-col-meta">{{ createdAt }}</span>
            </div>
            <div class="mdm-col-content mdm-jd-content">
              <!-- JD 原图（若有） -->
              <div v-if="jobImageUrl" class="mdm-jd-image">
                <img :src="jobImageUrl" alt="JD 原图" />
              </div>
              <!-- JD 文本 -->
              <div v-if="jdText" class="mdm-jd-block">
                <h4 class="mdm-jd-h">JD 原文</h4>
                <p class="mdm-jd-text">{{ jdPreview }}</p>
                <button
                  v-if="jdCanToggle"
                  class="mdm-jd-toggle"
                  @click="jdExpanded = !jdExpanded"
                >{{ jdExpanded ? '收起' : '展开全部' }}</button>
              </div>
              <!-- 关键要求摘要 -->
              <div v-if="requirementSummary" class="mdm-jd-block">
                <h4 class="mdm-jd-h">关键要求</h4>
                <p class="mdm-jd-text mdm-jd-text-pre">{{ reqPreview }}</p>
                <button
                  v-if="reqCanToggle"
                  class="mdm-jd-toggle"
                  @click="reqExpanded = !reqExpanded"
                >{{ reqExpanded ? '收起' : '展开全部' }}</button>
              </div>
              <!-- 风险分析 -->
              <div v-if="riskAnalysis" class="mdm-jd-block mdm-jd-risk">
                <h4 class="mdm-jd-h">风险分析</h4>
                <p class="mdm-jd-text mdm-jd-text-pre">{{ riskPreview }}</p>
                <button
                  v-if="riskCanToggle"
                  class="mdm-jd-toggle"
                  @click="riskExpanded = !riskExpanded"
                >{{ riskExpanded ? '收起' : '展开全部' }}</button>
              </div>
              <!-- 适配策略 -->
              <div v-if="strategy" class="mdm-jd-block mdm-jd-strategy">
                <h4 class="mdm-jd-h">适配策略</h4>
                <p class="mdm-jd-text mdm-jd-text-pre">{{ strategyPreview }}</p>
                <button
                  v-if="strategyCanToggle"
                  class="mdm-jd-toggle"
                  @click="strategyExpanded = !strategyExpanded"
                >{{ strategyExpanded ? '收起' : '展开全部' }}</button>
              </div>
              <!-- 空态 -->
              <div
                v-if="!jdText && !jobImageUrl && !requirementSummary && !riskAnalysis && !strategy"
                class="mdm-state"
              >
                <p>暂无 JD 信息</p>
              </div>
            </div>
          </section>

          <!-- ============ 右栏：适配 JD 的新简历（多版本可切换） ============ -->
          <section class="mdm-col mdm-col-right">
            <div class="mdm-col-head">
              <span class="mdm-col-label">适配简历</span>
              <span v-if="versions.length > 1" class="mdm-col-meta">
                {{ versions.length }} 个版本
              </span>
            </div>

            <!-- 版本切换器（多个版本时显示） -->
            <div v-if="versions.length > 1" class="mdm-ver-switch">
              <button
                v-for="v in versions"
                :key="v.id"
                class="mdm-ver-chip"
                :class="{ active: v.id === currentVersionId }"
                :title="v.version_name"
                @click="selectVersion(v.id)"
              >{{ v.version_name || '版本' }}</button>
            </div>

            <div class="mdm-col-content">
              <div v-if="versionsLoading" class="mdm-state">
                <span class="mdm-spin"></span>
                <p>加载版本列表…</p>
              </div>
              <div v-else-if="versionsError" class="mdm-state mdm-state-err">
                <p>{{ versionsError }}</p>
              </div>
              <div v-else-if="versions.length === 0" class="mdm-state">
                <p>本次匹配尚未生成新简历版本</p>
              </div>
              <template v-else>
                <!-- 当前版本信息条 -->
                <div v-if="currentVersion" class="mdm-ver-info">
                  <span class="mdm-ver-name">{{ currentVersion.version_name || '版本' }}</span>
                  <span class="mdm-ver-date">{{ formatVersionDate(currentVersion.created_at) }}</span>
                </div>
                <!-- 预览 -->
                <div v-if="versionPreviewLoading" class="mdm-state">
                  <span class="mdm-spin"></span>
                  <p>加载预览…</p>
                </div>
                <div v-else-if="versionPreviewError" class="mdm-state mdm-state-err">
                  <p>{{ versionPreviewError }}</p>
                </div>
                <template v-else-if="versionPreview && versionPreview.preview_urls.length">
                  <img
                    v-if="versionPreview.preview_urls[versionPage]"
                    :src="versionPreview.preview_urls[versionPage]"
                    class="mdm-page-img"
                    alt="适配简历预览"
                  />
                  <div v-if="versionPreview.preview_urls.length > 1" class="mdm-page-nav">
                    <button
                      class="mdm-nav-btn"
                      :disabled="versionPage === 0"
                      @click="versionPrev"
                    >‹</button>
                    <span class="mdm-nav-info">
                      {{ versionPage + 1 }} / {{ versionPreview.preview_urls.length }}
                    </span>
                    <button
                      class="mdm-nav-btn"
                      :disabled="versionPage >= versionPreview.preview_urls.length - 1"
                      @click="versionNext"
                    >›</button>
                  </div>
                </template>
                <div v-else class="mdm-state">
                  <p>该版本暂无预览</p>
                </div>
              </template>
            </div>
          </section>
        </div>

        <!-- 底部提示 -->
        <div class="mdm-foot">点击遮罩或按 Esc 关闭 · 左右两栏支持翻页</div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.mdm-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: rgba(40, 38, 33, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  animation: mdm-fade 0.18s ease;
}
@keyframes mdm-fade { from { opacity: 0; } to { opacity: 1; } }

.mdm-overlay {
  display: flex;
  flex-direction: column;
  width: 96%;
  max-width: 1480px;
  height: 92vh;
  background: var(--paper, #fff);
  border-radius: 12px;
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.4);
  overflow: hidden;
}

/* ============ 头部 ============ */
.mdm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  background: var(--paper, #fff);
  border-bottom: 1px solid var(--gray-faint, #eee);
  border-left: 3px solid var(--accent, #e64a1f);
  flex-shrink: 0;
}
.mdm-head-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.mdm-head-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--accent, #e64a1f);
  flex-shrink: 0;
}
.mdm-head-text {
  font-family: var(--font-serif-cn, serif);
  font-size: 15px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  letter-spacing: 0.04em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mdm-head-status {
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  letter-spacing: 0.06em;
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid var(--gray-faint, #eee);
  color: #0e7c66;
  background: rgba(14, 124, 102, 0.08);
  border-color: rgba(14, 124, 102, 0.35);
  flex-shrink: 0;
}
.mdm-head-score {
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  letter-spacing: 0.1em;
  color: var(--accent, #e64a1f);
  background: var(--accent-soft, #fff7ed);
  padding: 1px 6px;
  border-radius: 3px;
  flex-shrink: 0;
}
.mdm-close {
  background: none;
  border: none;
  font-size: 24px;
  line-height: 1;
  cursor: pointer;
  color: var(--muted, #888);
  padding: 0 4px;
  flex-shrink: 0;
}
.mdm-close:hover { color: var(--ink, #1b2230); }

/* ============ 三栏主体 ============ */
.mdm-body {
  flex: 1;
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  grid-template-rows: 1fr; /* 单行占满，防止内容撑高 grid 行 */
  gap: 0;
  min-height: 0;
  overflow: hidden; /* 兜底：grid 行溢出不外泄 */
}

.mdm-col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0; /* 关键：grid item 默认 min-height: auto 会按内容撑开，
                    导致 .mdm-col-content 的 overflow-y: auto 失效，
                    下方内容被推出视口看不到。置 0 后才能被压缩 → 触发滚动。 */
  overflow: hidden;
  border-right: 1px solid var(--gray-faint, #eee);
}
.mdm-col:last-child { border-right: none; }

.mdm-col-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  background: var(--bg, #f7f5f0);
  border-bottom: 1px solid var(--gray-faint, #eee);
  flex-shrink: 0;
}
.mdm-col-label {
  font-family: var(--font-serif-cn, serif);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  letter-spacing: 0.05em;
}
.mdm-col-meta {
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  color: var(--muted, #888);
  letter-spacing: 0.05em;
}

.mdm-col-content {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 14px;
  gap: 10px;
  min-height: 0;
}

.mdm-page-img {
  max-width: 100%;
  height: auto;
  max-height: calc(92vh - 180px);
  object-fit: contain;
  border: 1px solid var(--gray-faint, #eee);
  border-radius: 4px;
  background: #fff;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
  flex-shrink: 0;
}

.mdm-page-nav {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}
.mdm-nav-btn {
  width: 30px;
  height: 30px;
  border: 1px solid var(--gray-faint, #e8e8ea);
  border-radius: 6px;
  background: #fff;
  cursor: pointer;
  font-size: 18px;
  color: var(--ink, #1b2230);
  transition: all 0.15s;
}
.mdm-nav-btn:hover:not(:disabled) {
  border-color: var(--accent, #e64a1f);
  color: var(--accent, #e64a1f);
}
.mdm-nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.mdm-nav-info {
  font-family: var(--font-mono, monospace);
  font-size: 12px;
  color: var(--muted, #888);
  min-width: 56px;
  text-align: center;
}

/* ============ 中栏：JD 信息卡片 ============ */
.mdm-jd-content {
  align-items: stretch;
  text-align: left;
  padding: 14px 18px;
  gap: 14px;
}
/* JD 原图与各文本块均不收缩：内容超长时由父容器 .mdm-col-content 的
   overflow-y: auto 滚动展示，避免被 flex 压缩导致下方内容看不到。 */
.mdm-jd-image {
  width: 100%;
  border: 1px solid var(--gray-faint, #eee);
  border-radius: 6px;
  overflow: hidden;
  background: #f7f7f8;
  flex-shrink: 0;
}
.mdm-jd-image img {
  width: 100%;
  display: block;
  max-height: 280px;
  object-fit: contain;
  object-position: top center;
}
.mdm-jd-block {
  border-left: 3px solid var(--gray-faint, #eee);
  padding: 6px 0 6px 12px;
  flex-shrink: 0;
}
.mdm-jd-block.mdm-jd-risk {
  border-left-color: #c0392b;
}
.mdm-jd-block.mdm-jd-strategy {
  border-left-color: var(--accent, #e64a1f);
}
.mdm-jd-h {
  margin: 0 0 6px;
  font-family: var(--font-serif-cn, serif);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  letter-spacing: 0.04em;
}
.mdm-jd-text {
  margin: 0;
  font-family: var(--font-body, sans-serif);
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-soft, #2a3346);
  word-break: break-word;
}
.mdm-jd-text-pre {
  white-space: pre-wrap;
}
.mdm-jd-toggle {
  margin-top: 6px;
  background: transparent;
  border: none;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  color: var(--accent, #e64a1f);
  cursor: pointer;
  padding: 0;
}
.mdm-jd-toggle:hover {
  text-decoration: underline;
}

/* ============ 右栏：版本切换器 ============ */
.mdm-ver-switch {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 14px;
  background: var(--bg, #f7f5f0);
  border-bottom: 1px solid var(--gray-faint, #eee);
  flex-shrink: 0;
}
.mdm-ver-chip {
  padding: 4px 10px;
  border: 1px solid var(--gray-faint, #e8e8ea);
  border-radius: 14px;
  background: #fff;
  font-family: var(--font-body, sans-serif);
  font-size: 11px;
  color: var(--ink-soft, #2a3346);
  cursor: pointer;
  transition: all 0.15s;
  max-width: 140px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mdm-ver-chip:hover {
  border-color: var(--accent, #e64a1f);
  color: var(--accent, #e64a1f);
}
.mdm-ver-chip.active {
  background: var(--accent, #e64a1f);
  border-color: var(--accent, #e64a1f);
  color: #fff;
}
.mdm-ver-info {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 6px 10px;
  background: var(--accent-soft, #fff7ed);
  border: 1px solid rgba(230, 74, 31, 0.2);
  border-radius: 4px;
}
.mdm-ver-name {
  font-family: var(--font-serif-cn, serif);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mdm-ver-date {
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  color: var(--muted, #888);
  flex-shrink: 0;
}

/* ============ 通用状态 ============ */
.mdm-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 36px 12px;
  color: var(--muted, #888);
  font-size: 12px;
  text-align: center;
}
.mdm-state-err p { color: #c0392b; }
.mdm-spin {
  width: 24px;
  height: 24px;
  border: 2px solid var(--gray-faint, #fde6c4);
  border-top-color: var(--accent, #e64a1f);
  border-radius: 50%;
  animation: mdm-spin 0.8s linear infinite;
  display: inline-block;
}
@keyframes mdm-spin { to { transform: rotate(360deg); } }

/* ============ 底部 ============ */
.mdm-foot {
  padding: 8px 20px;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  color: var(--muted, #888);
  letter-spacing: 0.04em;
  text-align: center;
  background: var(--paper, #fff);
  border-top: 1px solid var(--gray-faint, #eee);
  flex-shrink: 0;
}

/* ============ 响应式：窄屏改为垂直堆叠 ============ */
@media (max-width: 980px) {
  .mdm-body {
    grid-template-columns: 1fr;
    grid-template-rows: 1fr 1fr 1fr;
  }
  .mdm-col {
    border-right: none;
    border-bottom: 1px solid var(--gray-faint, #eee);
  }
  .mdm-col:last-child { border-bottom: none; }
  .mdm-page-img {
    max-height: 50vh;
  }
}
</style>
