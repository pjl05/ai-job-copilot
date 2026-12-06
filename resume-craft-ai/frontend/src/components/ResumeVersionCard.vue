<script setup lang="ts">
/**
 * ResumeVersionCard — 岗位匹配新流程 §子任务3.2（P2 重构）
 *
 * RESUME_CARD 消息的渲染组件。展示 AI 按 JD 重写生成的简历版本：
 *   - 流式生成中：展示进度文本 + 加载态
 *   - 已生成未应用：分部分对比（原简历 vs 适配版本）+ 版本名输入框 +
 *     应用按钮 + 换个版本按钮
 *   - 已应用：保留显示已应用的对比内容（不变淡）+ 版本名 + 查看预览 +
 *     禁用的"换个版本"（tooltip：新简历已生成，你可以继续对话）
 *   - 失败：错误提示 + 重试
 *
 * 数据源：useJobMatchingChatStore.versionCards[versionId]。
 * 交互通过 emit 上抛，由 MatchingPanel 调 store action（保持单向数据流）。
 */
import { computed, ref, watch } from 'vue'
import {
  useJobMatchingChatStore,
  type SectionComparison,
  type SectionComparisonItem,
} from '@/stores/jobMatchingChat'

const props = withDefaults(defineProps<{
  versionId: string
  /** 是否显示未应用态的"换个版本"按钮（全量重写）。
   *  仅 RESUME_GENERATE 阶段可用；CHAT_OPEN 阶段改用预设面板生成新版本，
   *  故隐藏该按钮（避免命中要求 phase=RESUME_GENERATE 的 stream 端点而 409）。 */
  canRegenerate?: boolean
}>(), {
  canRegenerate: true,
})

const emit = defineEmits<{
  /** 应用版本：携带用户命名的版本名 */
  apply: [versionId: string, versionName: string]
  /** 换个版本：按需追加生成新版本 */
  regenerate: []
  /** 查看预览：切换左侧预览到该版本 */
  preview: [versionId: string]
  /** 打开三层溯源对比 modal（MatchingPanel 接管 modal 显隐） */
  compare: [versionId: string]
  /** 重试生成（失败后） */
  retry: []
}>()

const chatStore = useJobMatchingChatStore()

const card = computed(() => chatStore.versionCards[props.versionId])

const versionNameInput = ref('')

// 当卡片从"未应用"变为"已应用"时，同步版本名输入框（用于回显）
watch(
  () => card.value?.version_name,
  (name) => {
    if (name) versionNameInput.value = name
  },
)

// 卡片首次出现时，给个默认版本名占位（用户可改）
watch(
  () => card.value?.version_id,
  (vid) => {
    if (vid && !versionNameInput.value) {
      versionNameInput.value = 'JD 适配版'
    }
  },
  { immediate: true },
)

/** 是否有分部分对比数据可渲染（done 事件透传或 preview 回填后）。 */
const hasComparisons = computed(
  () => (card.value?.section_comparisons?.length ?? 0) > 0,
)

/** 段落是否"保留原样"（原文 == 新版 或 reason 标注保留）。 */
function isPreserved(it: SectionComparisonItem): boolean {
  return (
    it.reason === '保留原样' ||
    (it.original_text || '') === (it.new_text || '')
  )
}

/** 压缩阶段中文 + 是否需要警告色（与 ParagraphCompareModal 对齐）。 */
const COMPRESSION_META: Record<
  string,
  { label: string; tone: 'none' | 'compact' | 'warn' }
> = {
  none: { label: '未压缩', tone: 'none' },
  density_compact: { label: '紧凑排版', tone: 'compact' },
  density_ultra: { label: '超紧凑排版', tone: 'compact' },
  content_compacted: { label: '内容精简', tone: 'compact' },
  downgraded_to_standard_template: { label: '降级标准模板', tone: 'warn' },
}

/** 当前卡片的压缩徽标元信息；compression_status 为 'none' 时返回 null 不展示。 */
const compressionBadge = computed(() => {
  const s = card.value?.compression_status
  if (!s || s === 'none') return null
  return COMPRESSION_META[s] || { label: s, tone: 'none' as const }
})

/** 降级到标准模板且仍 >1 页时，卡片内显示降级提示条。 */
const showDowngradeWarn = computed(() => {
  return (
    card.value?.compression_status === 'downgraded_to_standard_template' &&
    typeof card.value?.final_page_count === 'number' &&
    (card.value?.final_page_count ?? 0) > 1
  )
})

function onApply() {
  const name = versionNameInput.value.trim()
  if (!name || card.value?.applying) return
  emit('apply', props.versionId, name)
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    onApply()
  }
}

/** 改写统计：改写段数 / 保留段数。 */
const stats = computed(() => {
  let changed = 0
  let preserved = 0
  for (const sec of card.value?.section_comparisons ?? []) {
    for (const it of sec.items) {
      if (isPreserved(it)) preserved++
      else changed++
    }
  }
  return { changed, preserved, total: changed + preserved }
})
</script>

<template>
  <div class="rvc" :class="{ applied: card?.applied, failed: card?.error }">
    <!-- 头部 -->
    <div class="rvc-head">
      <span class="rvc-icon">✎</span>
      <span class="rvc-title">AI 生成的简历版本</span>
      <!-- 压缩管线徽标（compression_status != 'none' 时展示） -->
      <span
        v-if="compressionBadge"
        class="rvc-tag rvc-compression"
        :class="`rvc-compression-${compressionBadge.tone}`"
        :title="`1 页约束压缩管线命中：${compressionBadge.label}`"
      >{{ compressionBadge.label }}</span>
      <span v-if="card?.applied" class="rvc-tag applied-tag">已应用</span>
      <span v-else-if="card?.streaming || !card" class="rvc-tag streaming-tag">生成中</span>
    </div>

    <!-- body -->
    <div class="rvc-body">
      <!-- 流式生成中（card 不存在 = 消息 streaming 中 version_id 未就绪） -->
      <div v-if="!card || card.streaming" class="rvc-streaming">
        <div class="rvc-spinner"></div>
        <p class="rvc-streaming-text">{{ card?.summary || '正在基于岗位 JD 重写简历（保留个人信息与教育背景）…' }}</p>
      </div>

      <!-- 失败 -->
      <div v-else-if="card.error" class="rvc-error">
        <p class="rvc-error-msg">{{ card.error }}</p>
        <button class="rvc-btn rvc-btn-retry" @click="emit('retry')">重试生成</button>
      </div>

      <!-- 已生成：摘要 + 改写统计 + 三层溯源对比入口 -->
      <template v-else>
        <div class="rvc-collapsed">
          <p class="rvc-summary">{{ card.summary || '已生成新简历版本' }}</p>
          <div v-if="hasComparisons" class="rvc-stats">
            <span class="rvc-stat">共 {{ stats.total }} 段</span>
            <span class="rvc-stat rvc-stat-change">改写 {{ stats.changed }}</span>
            <span class="rvc-stat rvc-stat-keep">保留 {{ stats.preserved }}</span>
            <button class="rvc-expand-btn" @click="emit('compare', versionId)">
              查看三层溯源对比
            </button>
          </div>
        </div>
        <!-- 降级到标准模板后仍 >1 页的提示条 -->
        <div v-if="showDowngradeWarn" class="rvc-downgrade-warn">
          <span class="rvc-downgrade-icon">!</span>
          <span class="rvc-downgrade-text">
            已尝试压缩仍无法压到 1 页（{{ card?.final_page_count }} 页），已自动降级到标准模板排版。
            可在三层溯源对比中查看精简后的内容。
          </span>
        </div>
      </template>
    </div>

    <!-- footer：操作区 -->
    <div v-if="card && !card.streaming && !card.error" class="rvc-footer">
      <!-- 未应用：命名 + 应用 + 查看预览 + 换个版本 -->
      <template v-if="!card.applied">
        <input
          v-model="versionNameInput"
          class="rvc-name-input"
          placeholder="为这个版本命名（如：拼多多适配版）"
          maxlength="60"
          :disabled="card.applying"
          @keydown="onKeydown"
        />
        <button
          class="rvc-btn rvc-btn-apply"
          :disabled="!versionNameInput.trim() || card.applying"
          @click="onApply"
        >{{ card.applying ? '应用中…' : '应用到简历' }}</button>
        <button
          class="rvc-btn rvc-btn-preview"
          :disabled="card.applying"
          @click="emit('preview', versionId)"
        >查看预览</button>
        <button
          v-if="canRegenerate"
          class="rvc-btn rvc-btn-regen"
          :disabled="card.applying"
          @click="emit('regenerate')"
        >换个版本</button>
      </template>

      <!-- 已应用：版本名 + 查看预览 + 禁用的换个版本（提示新简历已生成） -->
      <template v-else>
        <span class="rvc-applied-name">{{ card.version_name || '已命名版本' }}</span>
        <button class="rvc-btn rvc-btn-preview" @click="emit('preview', versionId)">查看预览</button>
        <button
          class="rvc-btn rvc-btn-regen rvc-btn-regen-locked"
          disabled
          title="新简历已生成，你可以继续对话"
        >换个版本</button>
        <span class="rvc-applied-hint">新简历已生成，可继续对话</span>
      </template>
    </div>
  </div>
</template>

<style scoped>
.rvc {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--gray-faint);
  border-radius: 12px;
  background: var(--paper);
  border-left: 3px solid var(--accent);
  transition: border-color 0.2s;
}
.rvc.applied {
  border-left-color: #0e7c66;
  background: rgba(14, 124, 102, 0.04);
}
.rvc.failed {
  border-left-color: #c0392b;
}

.rvc-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rvc-icon {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  flex-shrink: 0;
}
.rvc.applied .rvc-icon {
  background: #0e7c66;
}
.rvc-title {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.03em;
}
.rvc-tag {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  padding: 2px 8px;
  border-radius: 3px;
  flex-shrink: 0;
}
.applied-tag {
  color: #0e7c66;
  background: rgba(14, 124, 102, 0.1);
  border: 1px solid rgba(14, 124, 102, 0.3);
}
.streaming-tag {
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid rgba(230, 74, 31, 0.3);
}

.rvc-body {
  min-height: 20px;
}
.rvc-streaming {
  display: flex;
  align-items: center;
  gap: 10px;
}
.rvc-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: rvc-spin 0.8s linear infinite;
  flex-shrink: 0;
}
@keyframes rvc-spin { to { transform: rotate(360deg); } }
.rvc-streaming-text {
  margin: 0;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}
.rvc-summary {
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}

/* —— 折叠态：摘要 + 改写统计 —— */
.rvc-collapsed {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rvc-stats {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.rvc-stat {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.03em;
}
.rvc-stat-change {
  color: var(--accent);
}
.rvc.applied .rvc-stat-change {
  color: #0e7c66;
}
.rvc-stat-keep {
  color: var(--muted);
}
.rvc-expand-btn {
  margin-left: auto;
  border: 1px solid var(--gray-faint);
  background: var(--bg);
  border-radius: 5px;
  padding: 3px 10px;
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
  cursor: pointer;
  transition: all 0.15s;
}
.rvc-expand-btn:hover {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.rvc.applied .rvc-expand-btn {
  color: #0e7c66;
}
.rvc.applied .rvc-expand-btn:hover {
  border-color: #0e7c66;
  background: rgba(14, 124, 102, 0.06);
}
.rvc-error-msg {
  margin: 0 0 8px;
  font-family: var(--font-body);
  font-size: 12px;
  color: #c0392b;
}

/* —— 压缩管线徽标 —— */
.rvc-compression {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.05em;
  padding: 2px 7px;
  border-radius: 3px;
  border: 1px solid;
}
.rvc-compression-compact {
  color: #1f6fb6;
  background: rgba(31, 111, 182, 0.08);
  border-color: rgba(31, 111, 182, 0.35);
}
.rvc-compression-warn {
  color: #c0392b;
  background: rgba(192, 57, 43, 0.08);
  border-color: rgba(192, 57, 43, 0.4);
}

/* —— 降级到标准模板后仍 >1 页的提示条 —— */
.rvc-downgrade-warn {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 8px;
  padding: 6px 10px;
  background: rgba(192, 57, 43, 0.06);
  border: 1px solid rgba(192, 57, 43, 0.2);
  border-radius: 6px;
}
.rvc-downgrade-icon {
  flex-shrink: 0;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #c0392b;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
  margin-top: 1px;
}
.rvc-downgrade-text {
  font-family: var(--font-body);
  font-size: 11.5px;
  line-height: 1.55;
  color: #c0392b;
}

/* —— footer —— */
.rvc-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px dashed var(--gray-faint);
}
.rvc-name-input {
  flex: 1;
  min-width: 180px;
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
  background: var(--bg);
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  padding: 7px 10px;
  outline: none;
  transition: border-color 0.15s;
}
.rvc-name-input:focus {
  border-color: var(--accent);
}
.rvc-name-input:disabled {
  opacity: 0.6;
}
.rvc-applied-name {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: #0e7c66;
  margin-right: auto;
}
.rvc-applied-hint {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--muted);
  font-style: italic;
  letter-spacing: 0.02em;
}
.rvc-btn {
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
.rvc-btn:hover:not(:disabled) {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--paper);
}
.rvc-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.rvc-btn-apply {
  background: var(--accent);
  color: #fff;
  border-color: var(--accent);
}
.rvc-btn-apply:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
  color: #fff;
}
.rvc-btn-preview {
  color: #0e7c66;
  border-color: #0e7c66;
  background: transparent;
}
.rvc-btn-preview:hover:not(:disabled) {
  background: #0e7c66;
  color: #fff;
}
.rvc-btn-regen {
  color: var(--accent);
  border-color: var(--gray-faint);
  background: transparent;
}
.rvc-btn-regen:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
/* 已应用后的"换个版本"锁定态：保持可见但禁用，hover 不变色 */
.rvc-btn-regen-locked {
  opacity: 0.55;
  cursor: not-allowed;
  color: var(--muted);
  border-color: var(--gray-faint);
}
.rvc-btn-retry {
  color: var(--accent);
  border-color: var(--accent);
  background: transparent;
}
</style>
