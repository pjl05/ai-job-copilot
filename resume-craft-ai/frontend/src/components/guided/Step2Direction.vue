<script setup lang="ts">
/**
 * Step2Direction —— 方向梳理（容器）
 * --------------------------------------------------------------
 * v2 重塑：拆为 3 个子步
 *   2A 你的意愿   Step2AIntent.vue   （必走，可空）
 *   2B AI 匹配    Step2BMatch.vue    （条件性：意愿非空 / 输入课程 → 调 LLM）
 *   2C 确认方向   Step2CConfirm.vue  （终态，写 selected）
 *
 * 子步状态：2A → 2B → 2C 单向推进，可向前回退；不修改 current_node，避免破坏
 * 现有 8 步进度条（仍是 1/8-8/8）。子步入 store.directions._step2（仅本地）。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'
import Step2AIntent from './Step2AIntent.vue'
import Step2BMatch from './Step2BMatch.vue'
import Step2CConfirm from './Step2CConfirm.vue'

const store = useGuidedResumeStore()

type Sub = 'A' | 'B' | 'C'
const subStep = ref<Sub>('A')

// 进入 Step2 默认从 A 开始；已有 selected 时跳到 C（断点续作）
onMounted(() => {
  if ((store.directions.selected || []).length > 0) subStep.value = 'C'
  else if ((store.directions.options || []).length > 0) subStep.value = 'B'
  else subStep.value = 'A'
})

function gotoA() {
  subStep.value = 'A'
}
function gotoB() {
  subStep.value = 'B'
}
function gotoC() {
  subStep.value = 'C'
}

// 外部校验：Step2 可前进条件
const canForward = computed(() => {
  if (subStep.value === 'A') return true   // A 永远可进 B（意愿可空）
  if (subStep.value === 'B') {
    // 必须有 portrait/options 才认为「已匹配」
    return (store.directions.options || []).length > 0
  }
  return (store.directions.selected || []).length > 0
})

defineExpose({ canForward, subStep })
</script>

<template>
  <div class="s2">
    <!-- 顶部子步进度（3 段） -->
    <nav class="s2-subnav" aria-label="方向梳理进度">
      <button type="button"
              :class="{ active: subStep === 'A', done: subStep !== 'A' }"
              @click="gotoA">01 你的意愿</button>
      <button type="button"
              :class="{ active: subStep === 'B', done: subStep === 'C' }"
              :disabled="(store.directions.options || []).length === 0 && subStep === 'A'"
              @click="gotoB">02 AI 匹配</button>
      <button type="button"
              :class="{ active: subStep === 'C' }"
              :disabled="(store.directions.selected || []).length === 0"
              @click="gotoC">03 确认方向</button>
    </nav>

    <Step2AIntent v-if="subStep === 'A'" @next="gotoB" />
    <Step2BMatch v-else-if="subStep === 'B'" @next="gotoC" @back="gotoA" />
    <Step2CConfirm v-else @back="gotoB" />
  </div>
</template>

<style scoped>
.s2 { display: flex; flex-direction: column; gap: 16px; }
.s2-subnav {
  display: flex; gap: 8px; padding: 4px;
  border: 1px solid var(--line-soft); border-radius: 999px;
  background: var(--paper); width: max-content;
}
.s2-subnav button {
  padding: 6px 14px; border: none; background: transparent;
  border-radius: 999px; font-size: 12px; cursor: pointer;
  color: var(--muted); transition: all 0.2s ease;
  font-family: var(--font-body);
}
.s2-subnav button.active { background: var(--ink); color: var(--bg); }
.s2-subnav button.done:not(.active) { color: var(--accent); }
.s2-subnav button:disabled { opacity: 0.4; cursor: not-allowed; }
</style>