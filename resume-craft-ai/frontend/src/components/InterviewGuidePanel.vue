<script setup lang="ts">
/**
 * InterviewGuidePanel — v3 工作区右侧面板（设计文档 5.6）
 *
 * 由 v2 InterviewGuidePage 适配而来。适配原则：
 *   - 不重写业务逻辑，保留 interviewGuide store + create/poll 流程 +
 *     markdown 渲染 + Word 导出
 *   - 移除 v2 TopBar、hero、site-footer、右侧浮动 TOC rail
 *     （与工作区 RightEdgeSidebar 冲突，参考 SectionsPanel 处理）
 *   - 包裹 PanelShell，hero 信息迁移到 title/subtitle/header-actions
 *   - bodyFill: false，指南正文自然滚动
 *
 * 三种模式（与 v2 一致）：
 *   - new:    独立公司名表单
 *   - loading: 轮询直到 DONE / FAILED
 *   - done:   渲染 markdown 正文 + Word 导出
 */
import {
  computed,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  useInterviewGuideStore,
  type InterviewGuideRead,
} from '@/stores/interviewGuide'
import { renderMarkdown } from '@/utils/markdown'
import { downloadGuideDocx } from '@/utils/exportGuide'
import PanelShell from './PanelShell.vue'

const route = useRoute()
const router = useRouter()
const store = useInterviewGuideStore()

// P7：来源感知返回 —— 跳转来时带 ?back=路径 则返回该路径，否则默认面试指南列表
const backTo = computed(() => {
  const b = route.query.back
  return typeof b === 'string' && b ? b : '/workspace/interview-guides'
})

// P3：fullscreen 模式 —— 独立全屏详情页（/interview-guide/:id）渲染时为 true。
// 区别于 WorkspaceLayout 内的常规面板：全屏模式下文章居中、补齐 docx/pdf 下载按钮。
const props = defineProps<{
  fullscreen?: boolean
}>()

// ----- mode detection -----
const stage = computed(() => (route.query.stage as string | undefined) ?? '')
const jmFromQuery = computed(() => (route.query.job_matching_id as string | undefined) ?? '')
const isNewMode = computed(
  () => route.name === 'workspace-interview-guide-new' || stage.value === 'new',
)
const isResultMode = computed(() => stage.value === 'result')

// ----- standalone form state -----
const companyName = ref<string>('')
const submitting = ref(false)
const formError = ref<string>('')

// ----- result state -----
const renderedHtml = ref<string>('')
const pollHint = ref<string>('')

const guide = computed<InterviewGuideRead | null>(() => store.result)

const isProcessing = computed(
  () => guide.value?.status === 'PENDING' || guide.value?.status === 'GENERATING',
)
const isDone = computed(() => guide.value?.status === 'DONE')
const isFailed = computed(() => guide.value?.status === 'FAILED')

watch(
  () => guide.value?.content_markdown,
  (md) => {
    renderedHtml.value = md ? renderMarkdown(md) : ''
  },
  { immediate: true },
)

onMounted(async () => {
  if (isResultMode.value && jmFromQuery.value) {
    await autoCreateAndPoll(jmFromQuery.value)
  } else if (!isNewMode.value && route.params.id) {
    await pollExisting(route.params.id as string)
  }
})

onBeforeUnmount(() => {
  store.stopPolling()
})

async function autoCreateAndPoll(jobMatchingId: string) {
  pollHint.value = '正在根据本次岗位匹配生成专属面试指南…'
  try {
    const created = await store.createGuide({ job_matching_id: jobMatchingId })
    pollHint.value = '生成已启动，正在等待 AI 整理…'
    await store.pollGuide(created.id)
    pollHint.value = ''
  } catch (e: unknown) {
    formError.value = extractMessage(e, '提交失败')
  }
}

async function pollExisting(id: string) {
  pollHint.value = '正在加载面试指南…'
  try {
    await store.pollGuide(id)
    pollHint.value = ''
  } catch (e: unknown) {
    formError.value = extractMessage(e, '加载失败')
  }
}

async function submitStandalone() {
  if (submitting.value) return
  submitting.value = true
  formError.value = ''
  try {
    const created = await store.createGuide({
      company_name: companyName.value.trim() || null,
    })
    pollHint.value = '生成已启动，正在等待 AI 整理…'
    await router.replace({
      path: `/workspace/interview-guides/${created.id}`,
      query: { stage: 'result' },
    })
    await store.pollGuide(created.id)
    pollHint.value = ''
  } catch (e: unknown) {
    formError.value = extractMessage(e, '提交失败')
  } finally {
    submitting.value = false
  }
}

function retry() {
  if (!guide.value) return
  formError.value = ''
  store.pollGuide(guide.value.id)
}

function extractMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    return err.response?.data?.message ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

// ----- Export -----
// P4：全屏模式补齐 docx + pdf 两个下载按钮。docx 走前端 buildGuideDocx（保留
// 品牌封面），pdf 走后端 /export?format=pdf（LibreOffice 转换）。
const exportingFormat = ref<'docx' | 'pdf' | null>(null)
const exportError = ref<string>('')

const canExport = computed(
  () => Boolean(isDone.value && guide.value?.content_markdown),
)

async function exportToWord() {
  if (!canExport.value || exportingFormat.value || !guide.value) return
  exportingFormat.value = 'docx'
  exportError.value = ''
  try {
    const company = guide.value.company_name?.trim() || null
    const position = guide.value.position_title?.trim() || null
    const title = [company, position].filter(Boolean).join(' · ') || '面试指南'
    await downloadGuideDocx({
      title,
      companyName: company,
      positionTitle: position,
      markdown: guide.value.content_markdown ?? '',
    })
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : '导出失败'
  } finally {
    exportingFormat.value = null
  }
}

async function exportToPdf() {
  if (!canExport.value || exportingFormat.value || !guide.value) return
  exportingFormat.value = 'pdf'
  exportError.value = ''
  try {
    await store.exportGuideFile(guide.value.id, 'pdf')
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : '导出失败'
  } finally {
    exportingFormat.value = null
  }
}

// ----- Navigation -----
function goBack() {
  router.push('/workspace/interview-guides')
}

// ----- Display helpers -----
function statusLabel(s: InterviewGuideRead['status']): string {
  switch (s) {
    case 'PENDING': return '排队中'
    case 'GENERATING': return '生成中'
    case 'DONE': return '已完成'
    case 'FAILED': return '生成失败'
    default: return s
  }
}

function statusTone(s: InterviewGuideRead['status']): 'ok' | 'warn' | 'live' | 'idle' {
  switch (s) {
    case 'DONE': return 'ok'
    case 'FAILED': return 'warn'
    case 'PENDING':
    case 'GENERATING':
      return 'live'
    default: return 'idle'
  }
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return ''
  }
}

// P3：命名规范「公司 · 岗位」（时间在 subtitle 展示），缺省时回退到通用文案
const displayTitle = computed(() => {
  const company = guide.value?.company_name?.trim()
  const position = guide.value?.position_title?.trim()
  if (company && position) return `${company} · ${position}`
  if (company) return company
  if (position) return position
  return '通用岗位面试指南'
})

// ----- PanelShell title / subtitle -----
const panelTitle = computed(() => {
  if (isNewMode.value) return '新建面试指南'
  if (guide.value) return displayTitle.value
  return '面试指南'
})

const panelSubtitle = computed(() => {
  if (isNewMode.value) return 'Standalone · 可选公司名'
  if (guide.value) {
    // P3：subtitle 展示时间，与 title 的「公司 · 岗位」共同构成
    // 「公司 · 岗位 · 时间」命名规范
    const date = formatDate(guide.value.created_at)
    const idShort = guide.value.id?.slice(0, 8) ?? '——'
    return `${date} · § ${idShort}`
  }
  return '加载中…'
})
</script>

<template>
  <PanelShell
    :title="panelTitle"
    :subtitle="panelSubtitle"
    index-label="§ 05"
    :back-to="backTo"
    :body-fill="false"
    :class="{ 'igd-fullscreen': props.fullscreen }"
  >
    <template #header-actions>
      <!-- Status badge (when guide exists) -->
      <span
        v-if="!isNewMode && guide"
        :class="['igd-status-pill', `tone-${statusTone(guide.status)}`]"
      >
        <span class="igd-status-dot"></span>
        <span class="mono-tag">{{ statusLabel(guide.status) }}</span>
      </span>

      <!-- P4：全屏模式补齐 docx + pdf 两个下载按钮；非全屏保留单个 Word 按钮 -->
      <template v-if="!isNewMode && guide && isDone">
        <button
          v-if="props.fullscreen"
          type="button"
          :disabled="!!exportingFormat || !canExport"
          class="btn btn-ghost igd-btn-sm igd-export-btn"
          @click="exportToPdf"
        >
          <span v-if="exportingFormat === 'pdf'" class="igd-btn-spin"></span>
          <span v-else>↓</span>
          <span>{{ exportingFormat === 'pdf' ? '导出中…' : '下载 PDF' }}</span>
        </button>
        <button
          type="button"
          :disabled="!!exportingFormat || !canExport"
          class="btn btn-primary igd-btn-sm igd-export-btn"
          @click="exportToWord"
        >
          <span v-if="exportingFormat === 'docx'" class="igd-btn-spin"></span>
          <span v-else>↓</span>
          <span>{{ exportingFormat === 'docx' ? '导出中…' : (props.fullscreen ? '下载 DOCX' : '导出 Word') }}</span>
        </button>
      </template>
    </template>

    <!-- ===== Standalone form (new mode) ===== -->
    <section v-if="isNewMode" class="igd-section reveal">
      <header class="igd-sec-head">
        <span class="ix mono-tag-accent mono-tag">§ 01</span>
        <h2 class="igd-sec-title font-display">新建 <em>面试指南</em></h2>
        <span class="mono-tag igd-sec-desc">Standalone · Optional Company</span>
      </header>

      <div class="igd-form-card sticker-sm">
        <p class="igd-form-intro">
          填写目标公司可以让 AI 生成更针对性的题目与业务准备建议。
          <span class="igd-form-intro-em">不填也能生成</span>，会按通用方向出题。
        </p>

        <label class="igd-form-field">
          <span class="igd-form-label mono-tag">目标公司 · 可选</span>
          <input
            v-model="companyName"
            type="text"
            placeholder="例如：字节跳动、腾讯、米哈游..."
            maxlength="255"
            :disabled="submitting"
            class="igd-form-input"
          />
        </label>

        <div v-if="formError" class="igd-banner igd-banner-error">
          <span class="igd-banner-dot"></span>
          <span class="igd-banner-text">{{ formError }}</span>
        </div>

        <div class="igd-form-actions">
          <button
            class="btn btn-primary igd-btn-lg"
            :disabled="submitting"
            @click="submitStandalone"
          >
            <span v-if="submitting" class="igd-btn-spin"></span>
            <span v-else>▶</span>
            <span>{{ submitting ? '提交中…' : '生成面试指南' }}</span>
          </button>
          <button class="btn btn-ghost" @click="goBack">取消</button>
        </div>
      </div>
    </section>

    <!-- ===== Result / polling ===== -->
    <template v-else-if="guide">
      <!-- Processing banner -->
      <div v-if="isProcessing" class="igd-banner igd-banner-live reveal">
        <span class="igd-banner-dot"></span>
        <div>
          <p class="igd-banner-text">{{ pollHint || '正在生成…' }}</p>
          <p class="igd-banner-sub mono-tag">通常需要 30-90 秒，请保持页面打开 · Live Polling</p>
        </div>
      </div>

      <!-- FAILED -->
      <div v-if="isFailed" class="igd-failed-block reveal">
        <header class="igd-failed-head">
          <span class="mono-tag-accent mono-tag">§ Failed</span>
          <h2 class="igd-failed-title font-display">生成 <em>失败</em></h2>
        </header>
        <p class="igd-failed-message">{{ guide.error_message || '未知错误' }}</p>
        <div class="igd-failed-actions">
          <button class="btn btn-primary" @click="retry">
            <span>↻</span>
            <span>重试</span>
          </button>
          <button class="btn btn-ghost" @click="goBack">返回列表</button>
        </div>
      </div>

      <!-- DONE -->
      <section v-else-if="isDone && renderedHtml" class="igd-section reveal">
        <header class="igd-sec-head">
          <span class="ix mono-tag-accent mono-tag">Result</span>
          <h2 class="igd-sec-title font-display">指南 <em>正文</em></h2>
          <span class="mono-tag igd-sec-desc">{{ displayTitle }}</span>
        </header>

        <div class="igd-done-banner">
          <span class="igd-done-mark">✓</span>
          <span class="igd-done-text mono-tag">面试指南已生成 · 可滚动阅读全部章节</span>
          <!-- P4：全屏模式下顶栏已有 docx/pdf 双按钮，此处不再重复；
               非全屏保留内嵌下载 Word 入口 -->
          <button
            v-if="!props.fullscreen"
            type="button"
            :disabled="!!exportingFormat || !canExport"
            class="btn btn-primary igd-btn-sm btn-export igd-done-export"
            @click="exportToWord"
          >
            <span class="btn-export-dot"></span>
            <span v-if="exportingFormat === 'docx'" class="igd-btn-spin"></span>
            <span v-else>↓</span>
            <span>{{ exportingFormat === 'docx' ? '导出中…' : '下载 Word' }}</span>
          </button>
        </div>

        <article
          data-guide-article
          class="igd-guide-article prose-chat"
          v-html="renderedHtml"
        />
      </section>
    </template>

    <!-- Error / fallback -->
    <section v-else-if="formError" class="igd-state-card sticker-sm reveal">
      <span class="mono-tag-accent mono-tag">§ Error</span>
      <h2 class="igd-state-title font-display">加载 <em>失败</em></h2>
      <p class="igd-state-desc">{{ formError }}</p>
      <button class="btn btn-primary" @click="goBack">
        返回列表 <span class="arrow">→</span>
      </button>
    </section>

    <section v-else class="igd-state-card sticker-sm reveal">
      <span class="mono-tag-accent mono-tag">§ Loading</span>
      <p class="igd-state-desc">
        <span class="igd-loading-dot"></span>
        加载中…
      </p>
    </section>

    <!-- Polling error (non-blocking) -->
    <div
      v-if="store.pollError && !isProcessing && guide"
      class="igd-banner igd-banner-warn reveal"
    >
      <span class="igd-banner-dot"></span>
      <span class="igd-banner-text">{{ store.pollError }}</span>
    </div>

    <!-- Export error (non-blocking) -->
    <div v-if="exportError" class="igd-banner igd-banner-error reveal">
      <span class="igd-banner-dot"></span>
      <span class="igd-banner-text">导出失败：{{ exportError }}</span>
      <button class="igd-banner-x" @click="exportError = ''">×</button>
    </div>
  </PanelShell>
</template>

<style scoped>
/* —— section head —— */
.igd-section {
  display: flex;
  flex-direction: column;
  gap: 22px;
}

.igd-sec-head {
  display: flex;
  align-items: baseline;
  gap: 14px;
  margin-bottom: 4px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
  flex-wrap: wrap;
}
.igd-sec-title {
  flex: 1;
  margin: 0;
  font-size: clamp(22px, 2.6vw, 32px);
  font-weight: 500;
  letter-spacing: -0.025em;
  color: var(--ink);
  line-height: 1;
}
.igd-sec-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.igd-sec-desc { color: var(--muted); }

/* —— form card (new mode) —— */
.igd-form-card {
  background: var(--bg);
  border: 1px solid var(--ink);
  padding: 26px 28px;
  max-width: 640px;
}
.igd-form-intro {
  margin: 0 0 18px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink-soft);
}
.igd-form-intro-em {
  font-family: var(--font-display);
  font-style: italic;
  color: var(--accent);
  font-weight: 500;
}
.igd-form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 18px;
}
.igd-form-label {
  font-size: 11px;
  color: var(--muted);
}
.igd-form-input {
  font-family: inherit;
  font-size: 14px;
  color: var(--ink);
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 12px 16px;
  outline: none;
  transition: border-color .2s ease;
}
.igd-form-input::placeholder { color: var(--muted); }
.igd-form-input:focus { border-color: var(--accent); }
.igd-form-input:disabled { opacity: .5; cursor: not-allowed; }

.igd-form-actions {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}

/* —— header-actions: status pill + export —— */
.igd-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
  white-space: nowrap;
}
.igd-status-dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  background: var(--muted);
  flex-shrink: 0;
}
.igd-status-pill.tone-ok {
  border-color: rgba(14, 124, 102, .35);
  background: rgba(14, 124, 102, .08);
  color: #0E7C66;
}
.igd-status-pill.tone-ok .igd-status-dot { background: #0E7C66; }
.igd-status-pill.tone-warn {
  border-color: rgba(192, 57, 43, .35);
  background: rgba(192, 57, 43, .08);
  color: #c0392b;
}
.igd-status-pill.tone-warn .igd-status-dot { background: #c0392b; }
.igd-status-pill.tone-live {
  border-color: rgba(230, 74, 31, .35);
  background: rgba(230, 74, 31, .08);
  color: var(--accent);
}
.igd-status-pill.tone-live .igd-status-dot {
  background: var(--accent);
  animation: igd-pulse 1.4s ease-in-out infinite;
}
.igd-status-pill.tone-idle { color: var(--muted); }

.igd-export-btn { white-space: nowrap; }

/* —— P3：全屏模式（独立详情页）—— 居中正文，限制可读宽度 */
.igd-fullscreen :deep(.panel-shell__body) {
  max-width: 920px;
  margin: 0 auto;
  width: 100%;
}
.igd-fullscreen :deep(.panel-shell__header) {
  max-width: 920px;
  margin: 0 auto;
  width: 100%;
}
@media (max-width: 600px) {
  .igd-fullscreen :deep(.panel-shell__body),
  .igd-fullscreen :deep(.panel-shell__header) {
    max-width: 100%;
  }
}

/* —— button sizing (scoped; btn / btn-primary are global) —— */
.igd-btn-sm { padding: 8px 16px; font-size: 12px; }
.igd-btn-lg { padding: 14px 28px; font-size: 14px; }
.igd-btn-spin {
  display: inline-block;
  width: 12px; height: 12px;
  border: 2px solid rgba(255, 255, 255, .35);
  border-top-color: #fff;
  border-radius: 50%;
  animation: igd-spin .8s linear infinite;
  vertical-align: middle;
  flex-shrink: 0;
}
@keyframes igd-spin { to { transform: rotate(360deg); } }

/* —— banner —— */
.igd-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 20px;
  border: 1px solid var(--line);
  border-left-width: 3px;
  border-radius: 4px;
  background: var(--bg);
  margin-bottom: 20px;
}
.igd-banner-live { border-left-color: var(--accent); background: rgba(230, 74, 31, .04); }
.igd-banner-error { border-left-color: #c0392b; background: rgba(192, 57, 43, .04); }
.igd-banner-warn { border-left-color: #B89048; background: rgba(184, 144, 72, .06); }
.igd-banner-dot {
  display: inline-block;
  width: 8px; height: 8px;
  border-radius: 50%;
  background: var(--accent);
  flex-shrink: 0;
  animation: igd-pulse 1.4s ease-in-out infinite;
}
.igd-banner-error .igd-banner-dot { background: #c0392b; animation: none; }
.igd-banner-warn .igd-banner-dot { background: #B89048; animation: none; }
.igd-banner-text { font-size: 13px; color: var(--ink); margin: 0; }
.igd-banner-sub { font-size: 10px; color: var(--muted); margin: 4px 0 0; }
.igd-banner-x {
  background: transparent;
  border: none;
  color: var(--muted);
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
  margin-left: auto;
  padding: 0;
}

/* —— state card —— */
.igd-state-card {
  max-width: 520px;
  margin: 24px auto;
  padding: 32px 32px 28px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  gap: 14px;
  align-items: flex-start;
}
.igd-state-title {
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.025em;
  color: var(--ink);
  margin: 0;
  line-height: 1.15;
}
.igd-state-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.igd-state-desc {
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0;
}
.igd-loading-dot {
  display: inline-block;
  width: 6px; height: 6px;
  border-radius: 50%;
  background: var(--accent);
  margin-right: 6px;
  vertical-align: middle;
  animation: igd-pulse 1.2s ease-in-out infinite;
}

/* —— failed block —— */
.igd-failed-block {
  background: var(--bg);
  border: 1px solid #c0392b;
  border-left-width: 3px;
  border-radius: 4px;
  padding: 26px 28px;
  margin-bottom: 20px;
}
.igd-failed-head {
  display: flex;
  align-items: baseline;
  gap: 14px;
  padding-bottom: 12px;
  margin-bottom: 14px;
  border-bottom: 1px solid rgba(192, 57, 43, .25);
}
.igd-failed-title {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  color: var(--ink);
}
.igd-failed-title em { font-style: italic; color: #c0392b; font-weight: 400; }
.igd-failed-message {
  font-size: 14px;
  color: var(--ink);
  line-height: 1.6;
  margin: 0 0 18px;
}
.igd-failed-actions { display: flex; gap: 10px; flex-wrap: wrap; }

/* —— done view —— */
.igd-done-banner {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 18px;
  background: rgba(14, 124, 102, .08);
  border: 1px solid rgba(14, 124, 102, .35);
  border-radius: 4px;
  margin-bottom: 20px;
}
.igd-done-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px; height: 22px;
  background: #0E7C66;
  color: #fff;
  border-radius: 50%;
  font-size: 12px;
  font-weight: 700;
  flex-shrink: 0;
}
.igd-done-text { flex: 1; color: #0E7C66; font-weight: 600; }
.igd-done-export { margin-left: auto; white-space: nowrap; }

.igd-guide-article {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 4px;
  padding: 32px 36px;
  font-size: 14px;
  line-height: 1.7;
  color: var(--ink);
}

/* —— responsive single-column fallback —— */
@media (max-width: 600px) {
  .igd-form-card { padding: 20px 18px; }
  .igd-form-actions { flex-direction: column; align-items: stretch; }
  .igd-form-actions .btn { width: 100%; justify-content: center; }
  .igd-guide-article { padding: 20px 18px; }
  .igd-done-banner {
    flex-wrap: wrap;
    gap: 10px;
  }
  .igd-done-export { margin-left: 0; width: 100%; justify-content: center; }
  .igd-sec-head { gap: 10px; }
  .igd-state-card { padding: 24px 20px; margin: 16px auto; }
}

@keyframes igd-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .6; transform: scale(.85); }
}
</style>

<!-- Guide article uses v-html so markdown styles must be global
     (scoped can't reach injected nodes). Kept non-scoped, mirroring v2. -->
<style>
.prose-chat {
  font-size: 14px;
  line-height: 1.7;
  color: var(--ink) !important;
}
.prose-chat * { color: var(--ink) !important; }
.prose-chat h1 {
  font-size: 22px;
  font-weight: 700 !important;
  letter-spacing: -0.02em;
  color: var(--ink) !important;
  margin: 0 0 18px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.prose-chat h2 {
  font-size: 19px;
  font-weight: 700 !important;
  letter-spacing: -0.02em;
  color: var(--ink) !important;
  margin-top: 28px;
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line);
}
.prose-chat h2:first-of-type { margin-top: 0; }
.prose-chat h3 {
  font-size: 16px;
  font-weight: 700 !important;
  letter-spacing: 0.01em;
  color: var(--accent) !important;
  margin-top: 18px;
  margin-bottom: 8px;
}
.prose-chat h4 {
  font-size: 14px;
  font-weight: 700 !important;
  color: var(--ink) !important;
  margin-top: 14px;
  margin-bottom: 6px;
}
.prose-chat p { margin: 0 0 12px; }
.prose-chat strong { color: var(--ink) !important; font-weight: 700 !important; }
.prose-chat em { color: var(--ink) !important; font-style: italic; }
.prose-chat ul,
.prose-chat ol {
  padding-left: 1.4rem;
  margin: 0 0 14px;
}
.prose-chat ul li { list-style: disc; margin: 0.25rem 0; }
.prose-chat ol li { list-style: decimal; margin: 0.25rem 0; }
.prose-chat code {
  padding: 0 0.3rem;
  background: rgba(10, 14, 26, .06);
  border-radius: 3px;
  font-size: 0.85em;
  font-family: var(--font-mono);
  color: var(--accent) !important;
}
.prose-chat pre {
  background: var(--bg-deep);
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 14px 18px;
  overflow-x: auto;
  font-size: 12.5px;
  margin: 0 0 14px;
}
.prose-chat pre code {
  background: transparent;
  padding: 0;
  color: var(--ink) !important;
}
.prose-chat blockquote {
  border-left: 3px solid var(--accent);
  padding: 4px 0 4px 16px;
  color: var(--ink-soft) !important;
  font-style: italic;
  margin: 0 0 14px;
}
.prose-chat hr {
  border: none;
  border-top: 1px solid var(--line);
  margin: 24px 0;
}
.prose-chat table {
  width: 100%;
  border-collapse: collapse;
  margin: 0 0 16px;
  font-size: 13px;
}
.prose-chat th,
.prose-chat td {
  border: 1px solid var(--line);
  padding: 8px 12px;
  text-align: left;
}
.prose-chat th {
  background: var(--bg-deep);
  font-weight: 700;
  color: var(--ink);
}
</style>
