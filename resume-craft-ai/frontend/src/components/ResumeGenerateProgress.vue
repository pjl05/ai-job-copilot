/**
 * ResumeGenerateProgress — 简历生成步骤进度可视化（墨印书香风）
 *
 * 透明背景融入左侧面板（--bg-deep 暖米色），不用白卡片，避免突兀。
 * 视觉语言：衬线标题 + mono 编号/百分比 + 细线流光进度条 + 时间线节点。
 *
 * 数据来源：后端 SSE content delta（进度文本）由 useResumeVersions
 * 按关键词映射到 5 步；首版 paragraph delta 计入 paragraphCount。
 */
<script setup lang="ts">
import { computed } from 'vue'

export interface ProgressStep {
  label: string
  status: 'pending' | 'active' | 'done'
}

const props = withDefaults(defineProps<{
  steps: ProgressStep[]
  /** 当前步骤的详细文案（后端 content delta 原文）。 */
  currentText: string
  /** 已改写段落数（首版生成时「重写内容」步骤展示）。 */
  paragraphCount: number
  /** 是否生成中。 */
  active: boolean
}>(), {
  paragraphCount: 0,
  active: true,
})

/** 总体进度百分比：已完成步骤计 1，进行中计 0.5。 */
const percent = computed(() => {
  const total = props.steps.length || 1
  let done = 0
  for (const s of props.steps) {
    if (s.status === 'done') done += 1
    else if (s.status === 'active') done += 0.5
  }
  return Math.round((done / total) * 100)
})

/** 当前 active 步骤 index。 */
const activeIndex = computed(() => props.steps.findIndex((s) => s.status === 'active'))

/** 「重写内容」步骤 index（第 3 步），用于展示段落计数。 */
const REWRITE_STEP_INDEX = 2

/** 步骤编号 01 / 02 … */
function num(i: number): string {
  return String(i + 1).padStart(2, '0')
}
</script>

<template>
  <div class="rgp-wrap">
    <!-- 顶部状态行：live 标签 + 百分比 -->
    <div class="rgp-top">
      <span class="rgp-live">
        <span class="rgp-live-dot"></span>
        <span class="rgp-live-text">{{ active ? 'GENERATING' : 'DONE' }}</span>
      </span>
      <span class="rgp-percent">{{ percent }}<small>%</small></span>
    </div>

    <!-- 衬线标题 -->
    <h2 class="rgp-title">{{ active ? '正在生成简历' : '生成完成' }}</h2>

    <!-- 细线流光进度条 -->
    <div class="rgp-bar">
      <div class="rgp-bar-fill" :style="{ width: percent + '%' }">
        <span class="rgp-bar-shimmer"></span>
      </div>
    </div>

    <!-- 步骤时间线 -->
    <ol class="rgp-timeline">
      <li
        v-for="(step, i) in steps"
        :key="i"
        class="rgp-step"
        :class="'is-' + step.status"
      >
        <!-- 节点 -->
        <span class="rgp-node">
          <span v-if="step.status === 'done'" class="rgp-node-done">✓</span>
          <span v-else-if="step.status === 'active'" class="rgp-node-ring"></span>
          <span v-else class="rgp-node-num">{{ num(i) }}</span>
        </span>

        <!-- 内容 -->
        <div class="rgp-step-body">
          <div class="rgp-step-head">
            <span class="rgp-step-idx">{{ num(i) }}</span>
            <span class="rgp-step-label">{{ step.label }}</span>
          </div>
          <!-- active 步骤：展开当前文案 + 段落计数 -->
          <div v-if="step.status === 'active' && i === activeIndex" class="rgp-step-detail">
            <p v-if="currentText" class="rgp-step-text">{{ currentText }}</p>
            <p v-if="i === REWRITE_STEP_INDEX && paragraphCount > 0" class="rgp-step-count">
              已改写 {{ paragraphCount }} 段
            </p>
          </div>
        </div>
      </li>
    </ol>
  </div>
</template>

<style scoped>
/* 透明背景融入左侧面板（--bg-deep 暖米色），不用白卡片。 */
.rgp-wrap {
  width: 100%;
  height: 100%;
  min-height: 0;
  box-sizing: border-box;
  padding: 36px 32px 28px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  justify-content: center;
  max-width: 420px;
  margin: 0 auto;
}

/* —— 顶部状态行 —— */
.rgp-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.rgp-live {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.28em;
  color: var(--accent);
  font-weight: 600;
}
.rgp-live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: rgp-pulse 1.6s ease-in-out infinite;
}
.rgp-percent {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 600;
  color: var(--accent);
  letter-spacing: 0.04em;
}
.rgp-percent small {
  font-size: 10px;
  margin-left: 1px;
  opacity: 0.7;
}

/* —— 衬线标题 —— */
.rgp-title {
  font-family: var(--font-serif-cn);
  font-size: 22px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.04em;
  margin: 0 0 18px;
  line-height: 1.3;
}

/* —— 细线流光进度条 —— */
.rgp-bar {
  width: 100%;
  height: 2px;
  background: var(--line-soft);
  border-radius: 1px;
  overflow: hidden;
  margin-bottom: 28px;
  position: relative;
}
.rgp-bar-fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), #f08967);
  border-radius: 1px;
  transition: width 0.5s cubic-bezier(0.2, 0.7, 0.2, 1);
  position: relative;
  overflow: hidden;
}
/* 流光 shimmer：在填充层上叠加一道扫光，营造"实时推进"感 */
.rgp-bar-shimmer {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    90deg,
    transparent 0%,
    rgba(255, 255, 255, 0.55) 50%,
    transparent 100%
  );
  transform: translateX(-100%);
  animation: rgp-shimmer 1.8s ease-in-out infinite;
}

/* —— 步骤时间线 —— */
.rgp-timeline {
  list-style: none;
  margin: 0;
  padding: 0;
  position: relative;
}
/* 左侧竖连接线 */
.rgp-timeline::before {
  content: '';
  position: absolute;
  left: 9px;
  top: 10px;
  bottom: 10px;
  width: 1px;
  background: var(--line-soft);
}

.rgp-step {
  display: flex;
  align-items: flex-start;
  padding: 7px 0;
  position: relative;
}
.rgp-step:last-child {
  padding-bottom: 0;
}

/* 节点 */
.rgp-node {
  position: relative;
  width: 19px;
  height: 19px;
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-right: 14px;
  background: var(--bg-deep); /* 用面板底色盖住竖线，让节点"咬"在线上 */
  z-index: 1;
}
.rgp-node-done {
  width: 19px;
  height: 19px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.rgp-node-ring {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  border: 2px solid var(--accent);
  border-top-color: transparent;
  animation: rgp-spin 0.9s linear infinite;
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.rgp-node-num {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--gray-light);
  font-weight: 500;
}

/* 步骤主体 */
.rgp-step-body {
  flex: 1;
  min-width: 0;
  padding-top: 1px;
}
.rgp-step-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
}
.rgp-step-idx {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.12em;
  color: var(--gray-light);
  font-weight: 500;
}
.rgp-step-label {
  font-family: var(--font-body);
  font-size: 13.5px;
  color: var(--muted);
  letter-spacing: 0.02em;
}
/* 状态色 */
.rgp-step.is-done .rgp-step-idx { color: var(--accent); }
.rgp-step.is-done .rgp-step-label {
  color: var(--ink-soft);
  text-decoration: line-through;
  text-decoration-color: var(--line);
  text-decoration-thickness: 1px;
}
.rgp-step.is-active .rgp-step-idx { color: var(--accent); }
.rgp-step.is-active .rgp-step-label {
  color: var(--ink);
  font-weight: 600;
}

/* active 展开详情 */
.rgp-step-detail {
  margin-top: 4px;
  padding-left: 26px;
}
.rgp-step-text {
  margin: 0 0 2px;
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  line-height: 1.55;
}
.rgp-step-count {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
  font-weight: 600;
  letter-spacing: 0.04em;
}

/* —— 动画 —— */
@keyframes rgp-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50%      { opacity: 0.4; transform: scale(0.7); }
}
@keyframes rgp-spin {
  to { transform: rotate(360deg); }
}
@keyframes rgp-shimmer {
  0%   { transform: translateX(-100%); }
  100% { transform: translateX(100%); }
}
@media (prefers-reduced-motion: reduce) {
  .rgp-live-dot,
  .rgp-node-ring,
  .rgp-bar-shimmer { animation: none; }
}
</style>
