<script setup lang="ts">
/**
 * InterviewGuideCard — 个人专区「面试指南集」卡片（个人专区 §四）
 *
 * 把 InterviewGuideListPanel 的行布局改为卡片：
 *   - 公司名（或"未命名目标公司"）+ G 图标
 *   - content_markdown 摘要 snippet
 *   - 日期 + 状态徽章
 *   - 删除（两步确认）
 *
 * 点击卡片 → /workspace/interview-guides/:id
 */
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useInterviewGuideStore, type InterviewGuideRead } from '@/stores/interviewGuide'

const props = defineProps<{
  guide: InterviewGuideRead
}>()

const emit = defineEmits<{
  (e: 'removed', id: string): void
}>()

const router = useRouter()
const store = useInterviewGuideStore()

const confirmDelete = ref(false)
const deleting = ref(false)
const deleteError = ref('')

function displayTitle(): string {
  // P3：命名规范「公司 · 岗位」（时间在卡片底部展示），缺省回退
  const company = props.guide.company_name?.trim()
  const position = props.guide.position_title?.trim()
  if (company && position) return `${company} · ${position}`
  if (company) return company
  if (position) return position
  return '未命名目标公司'
}

function previewSnippet(): string {
  if (!props.guide.content_markdown) return '（尚无内容）'
  const lines = props.guide.content_markdown
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean)
  for (const line of lines) {
    if (line.startsWith('#')) continue
    if (line.length < 4) continue
    return line.length > 80 ? `${line.slice(0, 80)}…` : line
  }
  return lines[0]?.slice(0, 80) ?? '（尚无内容）'
}

function statusLabel(): string {
  switch (props.guide.status) {
    case 'PENDING':
      return '排队中'
    case 'GENERATING':
      return '生成中'
    case 'DONE':
      return '已完成'
    case 'FAILED':
      return '生成失败'
    default:
      return props.guide.status
  }
}

function statusTone(): string {
  switch (props.guide.status) {
    case 'DONE':
      return 'ok'
    case 'FAILED':
      return 'warn'
    case 'PENDING':
    case 'GENERATING':
      return 'live'
    default:
      return 'idle'
  }
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    })
  } catch {
    return ''
  }
}

function goDetail() {
  if (confirmDelete.value || deleting.value) return
  router.push({ path: `/workspace/interview-guides/${props.guide.id}`, query: { stage: 'result' } })
}

function askDelete(e: Event) {
  e.stopPropagation()
  deleteError.value = ''
  confirmDelete.value = true
}

async function doDelete(e: Event) {
  e.stopPropagation()
  if (deleting.value) return
  deleting.value = true
  deleteError.value = ''
  try {
    await store.deleteGuide(props.guide.id)
    emit('removed', props.guide.id)
    confirmDelete.value = false
  } catch (err: unknown) {
    const e2 = err as Error
    deleteError.value = e2?.message || '删除失败'
  } finally {
    deleting.value = false
  }
}

function cancelDelete(e: Event) {
  e.stopPropagation()
  confirmDelete.value = false
  deleteError.value = ''
}
</script>

<template>
  <article class="igc" :class="`tone-${statusTone()}`" @click="goDetail">
    <div class="igc-head">
      <span class="igc-icon">G</span>
      <h3 class="igc-title">{{ displayTitle() }}</h3>
    </div>

    <p class="igc-snippet">{{ previewSnippet() }}</p>

    <div class="igc-foot">
      <span class="igc-date">{{ formatDate(guide.created_at) }}</span>
      <div class="igc-foot-right">
        <span v-if="!confirmDelete" class="igc-status">
          <span class="igc-status-dot"></span>
          {{ statusLabel() }}
        </span>
        <button
          v-if="!confirmDelete"
          class="igc-del"
          title="删除"
          @click="askDelete"
        >
          <span>删除</span>
        </button>
      </div>
    </div>

    <!-- 两步确认删除条 -->
    <div v-if="confirmDelete" class="igc-confirm" @click.stop>
      <p class="igc-confirm-text">
        {{ deleteError || '确认删除这条面试指南？' }}
      </p>
      <div class="igc-confirm-actions">
        <button class="igc-btn ghost" :disabled="deleting" @click="cancelDelete">取消</button>
        <button class="igc-btn danger" :disabled="deleting" @click="doDelete">
          {{ deleting ? '删除中…' : '确认删除' }}
        </button>
      </div>
    </div>
  </article>
</template>

<style scoped>
.igc {
  position: relative;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  padding: 18px 20px 16px;
  cursor: pointer;
  transition: border-color 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 168px;
}
.igc:hover {
  border-color: var(--ink);
  transform: translateY(-2px);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.06);
}

.igc-head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.igc-icon {
  width: 36px;
  height: 36px;
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-deep, #f4f1ec);
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
  flex-shrink: 0;
}
.igc-title {
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 700;
  color: var(--ink);
  margin: 0;
  letter-spacing: 0.02em;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  min-width: 0;
  line-height: 1.3;
}

.igc-snippet {
  font-family: var(--font-body);
  font-size: 13px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0;
  flex: 1;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-style: italic;
}

.igc-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-top: auto;
}
.igc-date {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.04em;
}
.igc-foot-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.igc-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--gray-faint);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.06em;
}
.igc-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--muted);
}
.tone-ok .igc-status {
  border-color: rgba(14, 124, 102, 0.35);
  background: rgba(14, 124, 102, 0.08);
  color: #0e7c66;
}
.tone-ok .igc-status-dot {
  background: #0e7c66;
}
.tone-warn .igc-status {
  border-color: rgba(192, 57, 43, 0.35);
  background: rgba(192, 57, 43, 0.08);
  color: #c0392b;
}
.tone-warn .igc-status-dot {
  background: #c0392b;
}
.tone-live .igc-status {
  border-color: rgba(230, 74, 31, 0.35);
  background: rgba(230, 74, 31, 0.08);
  color: var(--accent);
}
.tone-live .igc-status-dot {
  background: var(--accent);
  animation: igc-pulse 1.4s ease-in-out infinite;
}
@keyframes igc-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.6;
    transform: scale(0.85);
  }
}

.igc-del {
  background: transparent;
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  padding: 4px 10px;
  cursor: pointer;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.06em;
  transition: all 0.2s ease;
}
.igc-del:hover {
  border-color: #c0392b;
  color: #c0392b;
}

/* —— 两步确认 —— */
.igc-confirm {
  padding: 10px;
  background: rgba(192, 57, 43, 0.05);
  border: 1px solid rgba(192, 57, 43, 0.25);
  border-radius: 6px;
}
.igc-confirm-text {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--ink);
  margin: 0 0 8px;
  line-height: 1.5;
}
.igc-confirm-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
.igc-btn {
  padding: 5px 12px;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all 0.18s;
}
.igc-btn.ghost {
  background: transparent;
  border-color: var(--gray-faint);
  color: var(--ink);
}
.igc-btn.ghost:hover {
  border-color: var(--ink);
}
.igc-btn.danger {
  background: #c0392b;
  color: #fff;
}
.igc-btn.danger:hover {
  background: #a93226;
}
.igc-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

@media (prefers-reduced-motion: reduce) {
  .igc,
  .igc-del,
  .igc-btn {
    transition: none;
  }
  .tone-live .igc-status-dot {
    animation: none;
  }
}
</style>
