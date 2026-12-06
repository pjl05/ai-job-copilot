<script setup lang="ts">
/**
 * MatchingInterviewGuideCard — 岗位匹配新流程 §子任务3.3
 *
 * GUIDE_CARD 消息的渲染组件。展示 AI 流式生成的面试指南：
 *   - 流式生成中：累积 markdown + 加载态
 *   - 已完成：完整 markdown 渲染 + 「查看面试指南」按钮（打开结果弹窗）
 *   - 失败：错误提示
 *
 * 数据源：useJobMatchingChatStore.guideCards[guideId]。
 * 查看动作通过 emit 上抛，由 MatchingPanel 打开弹窗并提供 docx/pdf 导出。
 */
import { computed, ref, watch } from 'vue'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import { renderMarkdown } from '@/utils/markdown'

const props = defineProps<{
  guideId: string
}>()

const emit = defineEmits<{
  /** 重试生成（失败后） */
  retry: []
  /** 在匹配结果弹窗中查看。 */
  view: [guideId: string]
}>()

const chatStore = useJobMatchingChatStore()

const card = computed(() => chatStore.guideCards[props.guideId])
const guideHtml = computed(() => renderMarkdown(card.value?.markdown || ''))

/** 收起状态：生成完成后自动收起（避免长 markdown 占据过多对话空间）。
 *  用户点击头部可展开查看完整内容 / 再次收起。 */
const collapsed = ref(false)

// 生成完成 → 自动收起；重新生成（streaming 重新变 true）→ 自动展开
// immediate：历史加载时 done 已为 true，初始化即收起
watch(
  () => card.value?.done,
  (done, oldDone) => {
    if (done && !oldDone) collapsed.value = true
  },
  { immediate: true },
)
watch(
  () => card.value?.streaming,
  (streaming, oldStreaming) => {
    if (streaming && !oldStreaming) collapsed.value = false
  },
)

function toggleCollapse() {
  if (!card.value?.done || card.value.error) return
  collapsed.value = !collapsed.value
}

/** 收起状态下的摘要：取 markdown 前 2 行纯文本，截断到 120 字。 */
const guideSummary = computed(() => {
  const md = card.value?.markdown || ''
  const lines = md.split('\n').filter((l) => l.trim())
  const summary = lines
    .slice(0, 2)
    .join(' ')
    .replace(/[#*`>\-]/g, '')
    .trim()
  return summary.length > 120 ? summary.slice(0, 120) + '…' : summary
})

/** 在匹配页面弹窗中查看，避免离开当前匹配上下文。 */
function viewAndDownload() {
  if (!props.guideId) return
  emit('view', props.guideId)
}
</script>

<template>
  <div class="migc" :class="{ failed: card?.error, collapsed: collapsed && card?.done && !card.error }">
    <!-- 头部（完成后可点击展开/收起） -->
    <div
      class="migc-head"
      :class="{ clickable: card?.done && !card.error }"
      @click="toggleCollapse"
    >
      <span class="migc-icon">📖</span>
      <span class="migc-title">面试指南</span>
      <span v-if="card?.done" class="migc-tag done-tag">已生成</span>
      <span v-else-if="card?.streaming || !card" class="migc-tag streaming-tag">生成中</span>
      <span
        v-if="card?.done && !card.error"
        class="migc-collapse-arrow"
        :class="{ expanded: !collapsed }"
      >▾</span>
    </div>

    <!-- body -->
    <div class="migc-body">
      <!-- 失败 -->
      <div v-if="card?.error" class="migc-error">
        <p class="migc-error-msg">{{ card.error }}</p>
        <button class="migc-btn migc-btn-retry" @click="emit('retry')">重试生成</button>
      </div>

      <!-- 收起状态：只显示摘要 -->
      <div v-else-if="collapsed && card?.done && guideSummary" class="migc-summary">
        {{ guideSummary }}
      </div>
      <div v-else-if="collapsed && card?.done && !guideSummary" class="migc-summary migc-summary-empty">
        （内容为空）
      </div>

      <!-- 展开 / 流式中：完整 markdown 渲染 -->
      <template v-else>
        <div
          v-if="card?.markdown"
          class="migc-md-body"
          v-html="guideHtml"
        ></div>
        <!-- 流式光标 -->
        <div v-if="card?.streaming" class="migc-streaming-row">
          <div class="migc-spinner"></div>
          <span class="migc-cursor">▋</span>
        </div>
        <!-- 空内容 + 流式中（首 token 未到） -->
        <div v-else-if="!card || card.streaming" class="migc-streaming-row">
          <div class="migc-spinner"></div>
          <span class="migc-streaming-hint">正在基于岗位 JD 与简历生成面试指南…</span>
        </div>
      </template>
    </div>

    <!-- footer：弹窗查看与下载（仅完成后显示，收起/展开都显示） -->
    <div v-if="card?.done && !card.error" class="migc-footer">
      <span class="migc-footer-label">面试指南已生成，可查看与下载</span>
      <button
        class="migc-btn migc-btn-view"
        @click="viewAndDownload"
      >查看面试指南 <span class="migc-arrow">→</span></button>
    </div>
  </div>
</template>

<style scoped>
.migc {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--gray-faint);
  border-radius: 12px;
  background: var(--paper);
  border-left: 3px solid #0891b2;
}
.migc.failed {
  border-left-color: #c0392b;
}

.migc-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
/* 完成后头部可点击展开/收起 */
.migc-head.clickable {
  cursor: pointer;
  user-select: none;
  transition: background 0.15s;
  margin: -4px -6px;
  padding: 4px 6px;
  border-radius: 6px;
}
.migc-head.clickable:hover {
  background: var(--bg-deep, #f6f3ee);
}
/* 收起/展开箭头 */
.migc-collapse-arrow {
  margin-left: 6px;
  font-size: 11px;
  color: var(--muted, #9a9088);
  transition: transform 0.2s ease;
  flex-shrink: 0;
}
.migc-collapse-arrow.expanded {
  transform: rotate(180deg);
}
/* 收起状态：卡片整体更紧凑 */
.migc.collapsed {
  padding: 10px 16px;
}
/* 收起时的摘要文本 */
.migc-summary {
  font-size: 12px;
  color: var(--muted, #9a9088);
  line-height: 1.6;
  padding: 4px 0 2px;
  border-left: 2px solid var(--gray-faint, #e8e2d8);
  padding-left: 10px;
  font-style: italic;
}
.migc-summary-empty {
  font-style: italic;
  opacity: 0.6;
}
.migc-icon {
  font-size: 14px;
  flex-shrink: 0;
}
.migc-title {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.03em;
}
.migc-tag {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  padding: 2px 8px;
  border-radius: 3px;
  flex-shrink: 0;
}
.done-tag {
  color: #0e7c66;
  background: rgba(14, 124, 102, 0.1);
  border: 1px solid rgba(14, 124, 102, 0.3);
}
.streaming-tag {
  color: #0891b2;
  background: rgba(8, 145, 178, 0.08);
  border: 1px solid rgba(8, 145, 178, 0.3);
}

.migc-body {
  min-height: 20px;
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
  line-height: 1.7;
}
.migc-streaming-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
}
.migc-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--gray-faint);
  border-top-color: #0891b2;
  border-radius: 50%;
  animation: migc-spin 0.8s linear infinite;
  flex-shrink: 0;
}
@keyframes migc-spin { to { transform: rotate(360deg); } }
.migc-streaming-hint {
  font-size: 12px;
  color: var(--muted);
}
.migc-cursor {
  display: inline-block;
  color: #0891b2;
  animation: migc-blink 1s step-end infinite;
}
@keyframes migc-blink { 50% { opacity: 0; } }
.migc-error-msg {
  margin: 0 0 8px;
  font-size: 12px;
  color: #c0392b;
}

.migc-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px dashed var(--gray-faint);
}
.migc-footer-label {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  margin-right: auto;
}
.migc-btn {
  padding: 7px 14px;
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s;
  background: var(--bg);
  color: var(--ink);
}
.migc-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.migc-btn-view {
  color: #fff;
  border-color: #0891b2;
  background: #0891b2;
  font-weight: 600;
}
.migc-btn-view:hover {
  background: #0e7490;
  border-color: #0e7490;
}
.migc-arrow {
  display: inline-block;
  margin-left: 2px;
  transition: transform 0.15s ease;
}
.migc-btn-view:hover .migc-arrow {
  transform: translateX(2px);
}
.migc-btn-retry {
  color: var(--accent);
  border-color: var(--accent);
  background: transparent;
}

/* —— markdown 渲染样式（精简版，覆盖指南常用的标题/列表/段落/代码） —— */
.migc-md-body :deep(h1),
.migc-md-body :deep(h2),
.migc-md-body :deep(h3),
.migc-md-body :deep(h4) {
  color: var(--ink);
  font-family: var(--font-serif-cn);
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.4;
}
.migc-md-body :deep(h1) {
  font-size: 15px;
  margin: 10px 0 4px;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--gray-faint);
}
.migc-md-body :deep(h2) {
  font-size: 14px;
  margin: 8px 0 4px;
  color: #0891b2;
  padding-bottom: 3px;
  border-bottom: 1px solid var(--gray-faint);
}
.migc-md-body :deep(h3) {
  font-size: 13px;
  color: var(--accent);
  margin: 6px 0 3px;
}
.migc-md-body :deep(h4) {
  font-size: 13px;
  color: var(--ink);
  margin: 6px 0 3px;
}
.migc-md-body :deep(h1:first-child),
.migc-md-body :deep(h2:first-child),
.migc-md-body :deep(h3:first-child) {
  margin-top: 0;
}
.migc-md-body :deep(p) {
  margin: 4px 0;
  line-height: 1.7;
}
.migc-md-body :deep(p):first-child {
  margin-top: 0;
}
.migc-md-body :deep(p):last-child {
  margin-bottom: 0;
}
.migc-md-body :deep(strong) {
  color: var(--ink);
  font-weight: 700;
}
.migc-md-body :deep(code) {
  background: var(--bg-deep);
  color: #0891b2;
  padding: 1px 6px;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.88em;
  border: 1px solid var(--gray-faint);
}
.migc-md-body :deep(ul),
.migc-md-body :deep(ol) {
  color: var(--ink);
  margin: 4px 0;
  padding-left: 1.4rem;
}
.migc-md-body :deep(ul) {
  list-style-type: disc;
}
.migc-md-body :deep(ol) {
  list-style-type: decimal;
}
.migc-md-body :deep(li) {
  margin: 2px 0;
  line-height: 1.65;
}
.migc-md-body :deep(li::marker) {
  color: #0891b2;
}
.migc-md-body :deep(blockquote) {
  color: var(--ink-soft);
  border-left: 2px solid #0891b2;
  padding: 4px 12px;
  margin: 6px 0;
  background: var(--bg-deep);
  border-radius: 0 4px 4px 0;
  font-style: italic;
}
</style>
