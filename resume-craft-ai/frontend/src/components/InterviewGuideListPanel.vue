<script setup lang="ts">
/**
 * InterviewGuideListPanel — v3 工作区右侧面板（设计文档 5.6）
 *
 * 由 v2 InterviewGuideListPage 适配而来。适配原则（设计文档 5.6）：
 *   - 不重写业务逻辑，保留 interviewGuideStore + listGuides/deleteGuide API
 *   - 移除 v2 TopBar、hero、site-footer、右侧浮动状态过滤 rail
 *   - 包裹 PanelShell；hero 统计迁移至 header-actions 芯片
 *   - 状态过滤 rail 改为 header-actions 内的可点击芯片（统计 + 过滤合一，
 *     因为本面板的统计维度与过滤维度完全一致，合并可避免重复显示）
 *   - bodyFill: false —— 指南列表随面板自然滚动
 *   - 路由 v2 → v3：/interview-guides/:id → /workspace/interview-guides/:id，
 *     /job-matching/new → /workspace/job-matching/new
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  useInterviewGuideStore,
  type InterviewGuideRead,
} from '@/stores/interviewGuide'
import PanelShell from './PanelShell.vue'

type StatusFilter = 'ALL' | 'DONE' | 'PROCESSING' | 'FAILED'

const router = useRouter()
const store = useInterviewGuideStore()

const guides = ref<InterviewGuideRead[]>([])
const loading = ref(false)
const error = ref<string>('')

// Two-step confirm for deletion
const confirmDeleteId = ref<string | null>(null)
const deletingId = ref<string | null>(null)
const deleteError = ref<string>('')

// Filter rail state（v2 为右侧浮动 rail，v3 迁入 header-actions 芯片）
const statusFilter = ref<StatusFilter>('ALL')

async function loadList() {
  loading.value = true
  error.value = ''
  try {
    guides.value = await store.listGuides()
    confirmDeleteId.value = null
    deletingId.value = null
  } catch (e: unknown) {
    error.value = extractMessage(e, '加载历史指南失败')
  } finally {
    loading.value = false
  }
}

onMounted(loadList)

function goGuide(id: string) {
  if (confirmDeleteId.value) return
  router.push({ path: `/workspace/interview-guides/${id}`, query: { stage: 'result' } })
}

function goMatching() {
  router.push('/workspace/job-matching/new')
}

function askDelete(id: string) {
  deleteError.value = ''
  confirmDeleteId.value = id
}

async function confirmDelete(id: string) {
  if (deletingId.value) return
  deletingId.value = id
  deleteError.value = ''
  try {
    await store.deleteGuide(id)
    guides.value = guides.value.filter((g) => g.id !== id)
    confirmDeleteId.value = null
  } catch (e: unknown) {
    deleteError.value = extractMessage(e, '删除失败')
    confirmDeleteId.value = null
  } finally {
    deletingId.value = null
  }
}

// --- Display helpers ---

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

function displayTitle(g: InterviewGuideRead): string {
  // P3：命名规范「公司 · 岗位」（时间在 meta 行展示），缺省回退
  const company = g.company_name?.trim()
  const position = g.position_title?.trim()
  if (company && position) return `${company} · ${position}`
  if (company) return company
  if (position) return position
  return '未命名目标公司'
}

function previewSnippet(g: InterviewGuideRead): string {
  if (!g.content_markdown) return ''
  const lines = g.content_markdown.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
  for (const line of lines) {
    if (line.startsWith('#')) continue
    if (line.length < 4) continue
    return line.length > 60 ? `${line.slice(0, 60)}…` : line
  }
  return lines[0]?.slice(0, 60) ?? ''
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return ''
  }
}

function extractMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    return err.response?.data?.message ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

// --- Filter + stats（原 v2 右侧 rail 的业务逻辑，模板改用 header-actions 芯片呈现）---
const filteredGuides = computed(() => {
  if (statusFilter.value === 'ALL') return guides.value
  if (statusFilter.value === 'PROCESSING') {
    return guides.value.filter((g) => g.status === 'PENDING' || g.status === 'GENERATING')
  }
  if (statusFilter.value === 'DONE') return guides.value.filter((g) => g.status === 'DONE')
  if (statusFilter.value === 'FAILED') return guides.value.filter((g) => g.status === 'FAILED')
  return guides.value
})

const counts = computed(() => ({
  ALL: guides.value.length,
  DONE: guides.value.filter((g) => g.status === 'DONE').length,
  PROCESSING: guides.value.filter((g) => g.status === 'PENDING' || g.status === 'GENERATING').length,
  FAILED: guides.value.filter((g) => g.status === 'FAILED').length,
}))

const railItems = computed<Array<{ key: StatusFilter; label: string; en: string }>>(() => [
  { key: 'ALL', label: '全部', en: 'ALL' },
  { key: 'DONE', label: '已完成', en: 'DONE' },
  { key: 'PROCESSING', label: '生成中', en: 'GENERATING' },
  { key: 'FAILED', label: '失败', en: 'FAILED' },
])

const heroStats = computed(() => ({
  total: guides.value.length,
  done: counts.value.DONE,
  generating: counts.value.PROCESSING,
  failed: counts.value.FAILED,
}))
</script>

<template>
  <PanelShell
    title="面试指南"
    subtitle="Interview Guide"
    index-label="§ 05"
    back-to="/workspace"
    :body-fill="false"
  >
    <template #header-actions>
      <div class="igl-actions">
        <!-- 统计 + 过滤合一芯片（由 v2 hero stats + 右侧 rail 合并而来） -->
        <div
          v-if="guides.length > 0"
          class="igl-chips"
          role="tablist"
          aria-label="状态筛选"
        >
          <button
            v-for="r in railItems"
            :key="r.key"
            type="button"
            class="igl-chip"
            :class="{ 'is-active': statusFilter === r.key }"
            role="tab"
            :aria-selected="statusFilter === r.key"
            :aria-label="`筛选 ${r.label}`"
            @click="statusFilter = r.key"
          >
            <span class="mono-tag igl-chip-label">{{ r.label }}</span>
            <span
              class="igl-chip-count"
              :class="{ 'has-dot': r.key === 'PROCESSING' && counts.PROCESSING > 0 }"
            >
              <span
                v-if="r.key === 'PROCESSING' && counts.PROCESSING > 0"
                class="igl-chip-dot"
              ></span>
              {{ String(counts[r.key]).padStart(2, '0') }}
            </span>
          </button>
        </div>

        <button class="btn btn-primary igl-new-btn" @click="goMatching">
          + 新建指南 <span class="arrow">→</span>
        </button>
      </div>
    </template>

    <!-- ========== 状态分支 ========== -->
    <!-- Loading -->
    <section v-if="loading && guides.length === 0" class="state-card sticker-sm reveal">
      <span class="mono-tag-accent mono-tag">§ 加载中</span>
      <p class="state-desc">
        <span class="loading-dot"></span>
        正在加载历史指南…
      </p>
    </section>

    <!-- Error -->
    <section v-else-if="error && guides.length === 0" class="state-card sticker-sm reveal">
      <span class="mono-tag-accent mono-tag">§ 错误</span>
      <h2 class="state-title font-display">加载 <em>失败</em></h2>
      <p class="state-desc">{{ error }}</p>
      <button class="btn btn-primary" @click="loadList">
        重试 <span class="arrow">↻</span>
      </button>
    </section>

    <!-- Empty -->
    <section
      v-else-if="!loading && guides.length === 0"
      class="state-card sticker-sm reveal"
    >
      <span class="mono-tag-accent mono-tag">§ 空</span>
      <h2 class="state-title font-display">还没有生成过 <em>面试指南</em></h2>
      <p class="state-desc">请先去岗位匹配中上传你的岗位，得到你的专属指南。</p>
      <button class="btn btn-primary" @click="goMatching">
        前往岗位匹配 <span class="arrow">→</span>
      </button>
    </section>

    <!-- List -->
    <template v-else>
      <div v-if="deleteError" class="banner banner-error reveal">
        <span class="banner-dot"></span>
        <span class="banner-text">删除失败：{{ deleteError }}</span>
        <button class="banner-x" @click="deleteError = ''">×</button>
      </div>

      <div
        v-if="filteredGuides.length === 0 && statusFilter !== 'ALL'"
        class="state-card sticker-sm reveal"
      >
        <span class="mono-tag-accent mono-tag">§ 空</span>
        <p class="state-desc">当前筛选状态下没有任何指南。</p>
        <button class="btn btn-ghost" @click="statusFilter = 'ALL'">
          查看全部 <span class="arrow">↻</span>
        </button>
      </div>

      <ul v-else class="guide-list">
        <li
          v-for="g in filteredGuides"
          :key="g.id"
          class="guide-row"
          :class="{ 'is-confirm': confirmDeleteId === g.id }"
          @click="goGuide(g.id)"
        >
          <span class="guide-icon mono-tag">G</span>

          <div class="guide-info">
            <p class="guide-title">
              <span class="guide-company">{{ displayTitle(g) }}</span>
              <span class="guide-divider mono-tag">·</span>
              <span class="guide-snippet">{{ previewSnippet(g) || '（尚无内容）' }}</span>
            </p>
            <p class="guide-meta mono-tag">
              {{ formatDate(g.created_at) }} · § {{ g.id.slice(0, 8) }}
            </p>
          </div>

          <span :class="['guide-status', `tone-${statusTone(g.status)}`]">
            <span class="guide-status-dot"></span>
            <span class="mono-tag">{{ statusLabel(g.status) }}</span>
          </span>

          <button
            v-if="confirmDeleteId !== g.id"
            class="guide-del"
            title="删除这条指南"
            @click.stop="askDelete(g.id)"
          >
            <span class="mono-tag">删除</span>
          </button>
          <button
            v-else
            class="guide-del is-confirm"
            :disabled="deletingId === g.id"
            @click.stop="confirmDelete(g.id)"
          >
            <span class="mono-tag">
              {{ deletingId === g.id ? '删除中…' : '再次点击确认删除' }}
            </span>
          </button>

          <span class="guide-arrow">→</span>
        </li>
      </ul>
    </template>
  </PanelShell>
</template>

<style scoped>
/* ===== header-actions：统计/过滤芯片 + 新建按钮 ===== */
.igl-actions {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.igl-chips {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.igl-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper-warm);
  cursor: pointer;
  transition: transform 0.18s ease, box-shadow 0.18s ease,
    border-color 0.18s ease, background 0.18s ease;
}
.igl-chip:hover {
  border-color: var(--ink);
  transform: translate(-1px, -1px);
  box-shadow: 3px 3px 0 var(--ink);
}
.igl-chip.is-active {
  background: var(--accent);
  border-color: var(--accent);
  box-shadow: 3px 3px 0 var(--ink);
}
.igl-chip-label {
  color: var(--gray-mid);
  font-size: 10px;
  letter-spacing: 0.15em;
}
.igl-chip.is-active .igl-chip-label {
  color: #fff;
}
.igl-chip-count {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
}
.igl-chip.is-active .igl-chip-count {
  color: #fff;
}
.igl-chip-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  flex-shrink: 0;
  animation: ig-pulse 1.6s ease-in-out infinite;
}
.igl-chip.is-active .igl-chip-dot {
  background: #fff;
}
.igl-new-btn {
  flex-shrink: 0;
}

/* ===== 状态卡片（加载/错误/空） ===== */
.state-card {
  max-width: 520px;
  margin: 24px auto 0;
  padding: 32px 32px 28px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  display: flex;
  flex-direction: column;
  gap: 12px;
  align-items: flex-start;
}
.state-title {
  font-family: var(--font-serif-cn);
  font-size: 24px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--ink);
  margin: 0;
  line-height: 1.15;
}
.state-title em {
  font-style: italic;
  color: var(--accent);
  font-weight: 400;
}
.state-desc {
  font-family: var(--font-body);
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0;
}
.loading-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  margin-right: 6px;
  vertical-align: middle;
  animation: ig-pulse 1.2s ease-in-out infinite;
}

/* ===== banner ===== */
.banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 18px;
  margin-bottom: 16px;
  border: 1px solid var(--gray-faint);
  border-left-width: 3px;
  border-radius: 4px;
  background: var(--paper);
}
.banner-error {
  border-left-color: #c0392b;
  background: rgba(192, 57, 43, 0.04);
}
.banner-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #c0392b;
  flex-shrink: 0;
}
.banner-text {
  flex: 1;
  font-size: 12px;
  color: var(--ink);
}
.banner-x {
  background: transparent;
  border: none;
  color: var(--muted);
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
  padding: 4px;
}
.banner-x:hover {
  color: var(--ink);
}

/* ===== 指南列表 ===== */
.guide-list {
  list-style: none;
  padding: 0;
  margin: 16px 0 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.guide-row {
  display: grid;
  grid-template-columns: 40px 1fr auto auto auto 16px;
  gap: 18px;
  align-items: center;
  padding: 16px 20px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.25s ease;
}
.guide-row:hover {
  border-color: var(--ink);
  transform: translate(-1px, -1px);
  box-shadow: 4px 4px 0 var(--ink);
}
.guide-row.is-confirm {
  border-color: #c0392b;
  background: rgba(192, 57, 43, 0.03);
}
.guide-icon {
  width: 40px;
  height: 40px;
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-deep);
  color: var(--accent);
  font-weight: 700;
  font-size: 14px;
  flex-shrink: 0;
}
.guide-info {
  min-width: 0;
}
.guide-title {
  margin: 0 0 4px;
  font-size: 14px;
  font-weight: 500;
  color: var(--ink);
  display: flex;
  align-items: baseline;
  gap: 8px;
  white-space: nowrap;
  overflow: hidden;
}
.guide-company {
  font-weight: 600;
}
.guide-divider {
  color: var(--muted);
}
.guide-snippet {
  color: var(--ink-soft);
  font-family: var(--font-display);
  font-style: italic;
  font-size: 13px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
  min-width: 0;
}
.guide-meta {
  font-size: 10px;
  color: var(--muted);
  margin: 0;
}

.guide-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--gray-faint);
  flex-shrink: 0;
}
.guide-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--muted);
}
.tone-ok {
  border-color: rgba(14, 124, 102, 0.35);
  background: rgba(14, 124, 102, 0.08);
  color: #0e7c66;
}
.tone-ok .guide-status-dot {
  background: #0e7c66;
}
.tone-warn {
  border-color: rgba(192, 57, 43, 0.35);
  background: rgba(192, 57, 43, 0.08);
  color: #c0392b;
}
.tone-warn .guide-status-dot {
  background: #c0392b;
}
.tone-live {
  border-color: rgba(230, 74, 31, 0.35);
  background: rgba(230, 74, 31, 0.08);
  color: var(--accent);
}
.tone-live .guide-status-dot {
  background: var(--accent);
  animation: ig-pulse 1.4s ease-in-out infinite;
}
.tone-idle {
  color: var(--muted);
}

.guide-del {
  background: transparent;
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  padding: 6px 10px;
  cursor: pointer;
  color: var(--muted);
  flex-shrink: 0;
  transition: all 0.2s ease;
}
.guide-del:hover {
  border-color: #c0392b;
  color: #c0392b;
}
.guide-del.is-confirm {
  background: #c0392b;
  border-color: #c0392b;
  color: #fff;
}
.guide-del.is-confirm:hover {
  background: #a93226;
}
.guide-del.is-confirm .mono-tag {
  color: #fff !important;
}

.guide-arrow {
  font-size: 16px;
  color: var(--muted);
  text-align: right;
}
.guide-row:hover .guide-arrow {
  color: var(--accent);
}

/* ===== 响应式：窄屏单列回退 ===== */
@media (max-width: 880px) {
  .guide-row {
    grid-template-columns: 40px 1fr auto;
    grid-template-areas:
      "icon info status"
      "del del del"
      "arrow arrow arrow";
    row-gap: 12px;
  }
  .guide-icon {
    grid-area: icon;
  }
  .guide-info {
    grid-area: info;
  }
  .guide-status {
    grid-area: status;
    justify-self: end;
  }
  .guide-del {
    grid-area: del;
    justify-self: end;
  }
  .guide-arrow {
    grid-area: arrow;
  }
}

@media (max-width: 600px) {
  .igl-actions {
    width: 100%;
    justify-content: stretch;
  }
  .igl-chips {
    width: 100%;
  }
  .igl-chip {
    flex: 1 1 auto;
    justify-content: center;
  }
  .igl-new-btn {
    width: 100%;
    justify-content: center;
  }
  .state-card {
    margin: 16px 0 0;
    padding: 24px 20px;
  }
  .guide-row {
    padding: 14px 16px;
    gap: 12px;
  }
}

@keyframes ig-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.6; transform: scale(0.85); }
}

@media (prefers-reduced-motion: reduce) {
  .guide-row,
  .igl-chip,
  .guide-del {
    transition: none;
  }
  .loading-dot,
  .tone-live .guide-status-dot,
  .igl-chip-dot {
    animation: none;
  }
}
</style>
