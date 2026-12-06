<script setup lang="ts">
/**
 * ApplicationPackCard — 岗位网申包消息流卡片
 *
 * 网申包卡片化：与 GUIDE_CARD 同构，作为 APP_PACK_CARD 消息在消息流中渲染。
 * 每次生成都追加新卡片（首版 / 迭代重生成），历史可追溯。
 *
 * 三种态（由 store.packCards[packId].status 驱动）：
 *   - generating：生成中（spinner + 文案），由 appack_generating 事件创建
 *   - done：已生成，展示版本标签 + 「查看网申包」弹窗按钮
 *   - failed：生成失败，展示错误 + 「重新生成」按钮
 *
 * 数据源：useJobMatchingChatStore.packCards[packId]。
 * mount 时若 packCards 缺少 version_label（reload 场景），fetch /application-packs/{id} 补全。
 * 交互通过 emit 上抛，由 MatchingPanel 调 store action。
 */
import { computed, onMounted, ref } from 'vue'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import axios from 'axios'

const props = defineProps<{
  /** 网申包 id（APP_PACK_CARD 消息关联的 application_pack_id）。 */
  packId: string
}>()

const emit = defineEmits<{
  /** 重新生成（失败重试）。 */
  regenerate: []
  /** 在匹配结果弹窗中查看。 */
  view: [packId: string]
}>()

const chatStore = useJobMatchingChatStore()

/** 本地补充状态（reload 时 packCards 可能缺 version_label，mount 时 fetch 补全）。 */
const localLabel = ref('')
const localError = ref('')

/** 卡片状态（优先用 store.packCards，兜底用本地 fetch 结果）。 */
const cardState = computed(() => {
  const store = chatStore.packCards[props.packId]
  return (
    store ?? {
      pack_id: props.packId,
      status: 'generating' as const,
      version_label: localLabel.value,
      error: localError.value,
    }
  )
})

const status = computed(() => cardState.value.status)
const versionLabel = computed(
  () => cardState.value.version_label || localLabel.value,
)
const errorMsg = computed(() => cardState.value.error || localError.value)

/** 是否正在生成中（按钮禁用）。 */
const regenerating = computed(
  () => chatStore.phaseStreaming || status.value === 'generating',
)

/** mount 时若 packCards 缺少 version_label（reload 场景），fetch pack 详情补全。 */
onMounted(async () => {
  const store = chatStore.packCards[props.packId]
  if (store && store.version_label) return // SSE 期间已有数据，无需 fetch
  try {
    const { data } = await axios.get(`/api/v1/application-packs/${props.packId}`)
    if (data?.version_label) localLabel.value = data.version_label
    if (data?.error_message) localError.value = data.error_message
  } catch {
    // 静默：fetch 失败时卡片继续用 store 状态渲染
  }
})

/** 在匹配页面弹窗中查看，避免离开当前匹配上下文。 */
function goDelivery() {
  emit('view', props.packId)
}

function onRegenerate() {
  if (regenerating.value) return
  emit('regenerate')
}
</script>

<template>
  <div
    class="apc"
    :class="{
      'apc--generating': status === 'generating',
      'apc--done': status === 'done',
      'apc--failed': status === 'failed',
    }"
  >
    <!-- 头部 -->
    <div class="apc-head">
      <span class="apc-icon">📦</span>
      <span class="apc-title">岗位网申包</span>
      <span v-if="versionLabel && status !== 'generating'" class="apc-tag apc-tag-version">
        {{ versionLabel }}
      </span>
      <span v-if="status === 'generating'" class="apc-tag apc-tag-gen">生成中</span>
      <span v-else-if="status === 'done'" class="apc-tag apc-tag-done">已生成</span>
      <span v-else-if="status === 'failed'" class="apc-tag apc-tag-fail">失败</span>
    </div>

    <!-- body -->
    <div class="apc-body">
      <!-- 生成中：spinner + 文案 -->
      <div v-if="status === 'generating'" class="apc-gen">
        <div class="apc-spinner"></div>
        <p class="apc-gen-text">AI 正在从适配简历中抽取实习 / 工作 / 项目经历与自我评价，并合并主库基本信息、教育、奖项、社交账号…</p>
      </div>

      <!-- 失败：错误提示 + 重试 -->
      <div v-else-if="status === 'failed'" class="apc-error">
        <p class="apc-error-msg">{{ errorMsg || '生成失败，请重试' }}</p>
      </div>

      <!-- 已生成：8 类信息源摘要 -->
      <template v-else>
        <p class="apc-summary">
          已为本次岗位匹配生成完整的网申信息包，包含 8 类信息源：基本信息、教育、奖项、社交账号（自主库快照），以及实习 / 工作 / 项目经历、自我评价（按 JD 适配抽取）。
        </p>
        <div class="apc-blocks">
          <span class="apc-block-chip">基本信息</span>
          <span class="apc-block-chip">教育</span>
          <span class="apc-block-chip">奖项</span>
          <span class="apc-block-chip">社交账号</span>
          <span class="apc-block-chip apc-block-chip--extract">实习经历</span>
          <span class="apc-block-chip apc-block-chip--extract">工作经历</span>
          <span class="apc-block-chip apc-block-chip--extract">项目经历</span>
          <span class="apc-block-chip apc-block-chip--extract">自我评价</span>
        </div>
      </template>
    </div>

    <!-- footer：操作区 -->
    <div class="apc-footer">
      <!-- 生成中：禁用 -->
      <button
        v-if="status === 'generating'"
        class="apc-btn apc-btn-ghost"
        disabled
      >生成中…</button>

      <!-- 失败：重新生成 -->
      <template v-else-if="status === 'failed'">
        <button
          class="apc-btn apc-btn-primary"
          :disabled="regenerating"
          @click="onRegenerate"
        >{{ regenerating ? '生成中…' : '重新生成' }}</button>
      </template>

      <!-- 已生成：查看投递专区 -->
      <template v-else-if="status === 'done'">
        <button class="apc-btn apc-btn-primary" @click="goDelivery">查看网申包</button>
      </template>
    </div>
  </div>
</template>

<style scoped>
.apc {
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
.apc--done {
  border-left-color: #0e7c66;
  background: rgba(14, 124, 102, 0.04);
}
.apc--failed {
  border-left-color: #c0392b;
}

.apc-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.apc-icon {
  font-size: 14px;
  flex-shrink: 0;
}
.apc-title {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.03em;
}
.apc-tag {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  padding: 2px 8px;
  border-radius: 3px;
  flex-shrink: 0;
}
.apc-tag-version {
  color: var(--muted);
  background: var(--bg-deep);
  border: 1px solid var(--gray-faint);
}
.apc-tag-gen {
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid rgba(230, 74, 31, 0.3);
}
.apc-tag-done {
  color: #0e7c66;
  background: rgba(14, 124, 102, 0.1);
  border: 1px solid rgba(14, 124, 102, 0.3);
}
.apc-tag-fail {
  color: #c0392b;
  background: rgba(192, 57, 43, 0.1);
  border: 1px solid rgba(192, 57, 43, 0.3);
}

.apc-body { min-height: 20px; }

.apc-gen {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.apc-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: apc-spin 0.8s linear infinite;
  flex-shrink: 0;
  margin-top: 2px;
}
@keyframes apc-spin { to { transform: rotate(360deg); } }
.apc-gen-text {
  margin: 0;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  line-height: 1.6;
}

.apc-error-msg {
  margin: 0;
  font-family: var(--font-body);
  font-size: 12px;
  color: #c0392b;
  line-height: 1.5;
}

.apc-summary {
  margin: 0;
  font-family: var(--font-body);
  font-size: 12.5px;
  color: var(--ink-soft);
  line-height: 1.65;
}

.apc-blocks {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}
.apc-block-chip {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.05em;
  padding: 2px 8px;
  border-radius: 3px;
  color: var(--muted);
  background: var(--bg-deep);
  border: 1px solid var(--gray-faint);
}
.apc-block-chip--extract {
  color: #0e7c66;
  background: rgba(14, 124, 102, 0.08);
  border-color: rgba(14, 124, 102, 0.25);
}

.apc-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px dashed var(--gray-faint);
}
.apc-btn {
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
.apc-btn:hover:not(:disabled) {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--paper);
}
.apc-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.apc-btn-primary {
  background: var(--accent);
  color: #fff;
  border-color: var(--accent);
}
.apc-btn-primary:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
  color: #fff;
}
.apc-btn-ghost {
  background: transparent;
  color: var(--ink-soft);
}
.apc-btn-ghost:hover:not(:disabled) {
  background: var(--bg-deep);
  color: var(--ink);
  border-color: var(--gray-faint);
}
</style>
