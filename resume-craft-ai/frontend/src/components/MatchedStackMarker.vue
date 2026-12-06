<script setup lang="ts">
/**
 * MatchedStackMarker — 简历画板上的「匹配堆叠」标记（展示单元）
 *
 * 纯展示：位置/拖拽/点击由父组件 ResumeCanvas 负责。
 * 视觉：多层卡牌错落（模拟一叠）+ 橙色边框 + 「匹配」标签 + 数量徽标 +
 *       底部公司·岗位标注 + 右上最高匹配分。区别于上传简历卡（深色）。
 *
 * 顶层卡牌展示代表性版本的首页 PNG 缩略图（useVersionThumbnail 懒加载），
 * 底层为装饰性橙色卡背。
 */
import { computed, ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { useVersionThumbnail } from '@/composables/useVersionThumbnail'

const props = defineProps<{
  company: string
  position: string
  matchScore: number | null
  count: number
  /** 代表性版本 id（取堆叠中匹配分最高的版本），用于加载缩略图 */
  versionId: string
}>()

const { getThumbState, ensureThumbnail } = useVersionThumbnail()
const thumb = getThumbState(props.versionId)

const stackRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function setupObserver() {
  if (!stackRef.value) return
  if (thumb.value.status === 'ready') return
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          ensureThumbnail(props.versionId)
          if (observer) observer.disconnect()
          observer = null
          break
        }
      }
    },
    { rootMargin: '120px' },
  )
  observer.observe(stackRef.value)
}

function retryThumb() {
  ensureThumbnail(props.versionId)
}

const label = computed(() => {
  const c = props.company || '未知公司'
  const p = props.position || '岗位'
  return `${c} · ${p}`
})
const scoreText = computed(() =>
  props.matchScore != null ? `${Math.round(props.matchScore)}%` : '',
)
// 堆叠层数视觉：最多显示 3 层错落卡背
const layers = computed(() => Math.min(3, Math.max(1, props.count)))

onMounted(setupObserver)
onBeforeUnmount(() => {
  if (observer) { observer.disconnect(); observer = null }
})
watch(() => props.versionId, () => {
  if (observer) { observer.disconnect(); observer = null }
  setupObserver()
})
</script>

<template>
  <div ref="stackRef" class="msm-stack">
    <!-- 错落卡背（从下往上画，下层先渲染；顶层显示缩略图） -->
    <div
      v-for="i in layers"
      :key="i"
      class="msm-layer"
      :style="{
        transform: `rotate(${(i - 1) * (i % 2 ? -1 : 1) * 3}deg) translate(${(i - 1) * 3}px, ${(i - 1) * -2}px)`,
        zIndex: i,
      }"
    >
      <!-- 顶层且缩略图就绪 → 显示预览图 -->
      <img
        v-if="i === layers && thumb.status === 'ready' && thumb.url"
        :src="thumb.url"
        alt="匹配简历预览"
        class="msm-thumb-img"
        draggable="false"
      />
      <div v-else class="msm-layer-inner">
        <!-- 顶层加载中/失败时显示状态 -->
        <template v-if="i === layers">
          <span v-if="thumb.status === 'loading'" class="msm-spin"></span>
          <template v-else-if="thumb.status === 'failed'">
            <span class="msm-ph-err">!</span>
            <button class="msm-retry" @click.stop="retryThumb">重试</button>
          </template>
          <span v-else class="msm-ph-idle">简历</span>
        </template>
      </div>
    </div>
    <!-- 数量徽标 -->
    <span class="msm-count">{{ count }}</span>
    <!-- 匹配标签 -->
    <span class="msm-tag">匹配</span>
    <!-- 右上匹配分 -->
    <span v-if="scoreText" class="msm-score">{{ scoreText }}</span>
    <!-- 底部公司·岗位标注 -->
    <div class="msm-label">{{ label }}</div>
    <!-- hover 白话提示气泡 -->
    <span class="msm-tooltip">点击可查看详情</span>
  </div>
</template>

<style scoped>
.msm-stack {
  position: relative;
  width: 110px;
  height: 145px;
  user-select: none;
  pointer-events: none; /* 拖拽/点击由外层包裹处理 */
}
.msm-layer {
  position: absolute;
  inset: 0;
}
.msm-layer-inner {
  width: 100%;
  height: 100%;
  background: var(--paper);
  border: 2px solid #d97706;
  border-radius: 8px;
  box-shadow: 0 2px 6px rgba(217, 119, 6, 0.18);
  background-image: linear-gradient(135deg, #fff7ed, #ffedd5);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  overflow: hidden;
}
.msm-thumb-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: top center;
  background: #fff;
  border: 2px solid #d97706;
  border-radius: 8px;
  box-shadow: 0 3px 10px rgba(217, 119, 6, 0.25);
  pointer-events: none;
}
.msm-ph-idle { opacity: 0.6; font-size: 11px; font-family: var(--font-body); color: #c2410c; }
.msm-ph-err { color: #c0392b; font-weight: 700; font-size: 14px; }
.msm-retry {
  background: transparent; border: 1px solid #d97706;
  border-radius: 999px; padding: 2px 10px; font-size: 10px;
  color: #d97706; cursor: pointer; pointer-events: auto;
}
.msm-spin {
  width: 20px; height: 20px;
  border: 2px solid #fde6c4;
  border-top-color: #d97706;
  border-radius: 50%;
  animation: msm-spin 0.8s linear infinite;
}
@keyframes msm-spin { to { transform: rotate(360deg); } }
.msm-count {
  position: absolute;
  top: -8px;
  left: -8px;
  background: var(--paper);
  border: 1.5px solid #d97706;
  color: #d97706;
  font-size: 11px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 9px;
  z-index: 6;
  font-family: var(--font-mono);
}
.msm-tag {
  position: absolute;
  top: -8px;
  right: -6px;
  background: #d97706;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 4px;
  z-index: 6;
  letter-spacing: 0.04em;
}
.msm-score {
  position: absolute;
  top: 7px;
  right: 7px;
  background: rgba(217, 119, 6, 0.92);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 4px;
  z-index: 7;
  font-family: var(--font-mono);
}
.msm-label {
  position: absolute;
  bottom: -18px;
  left: 50%;
  transform: translateX(-50%);
  white-space: nowrap;
  font-size: 11px;
  font-weight: 600;
  color: #9a3412;
  font-family: var(--font-body);
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* hover 白话提示气泡：出现在堆叠上方 */
.msm-tooltip {
  position: absolute;
  bottom: calc(100% + 16px);
  left: 50%;
  transform: translateX(-50%) translateY(4px);
  width: 160px;
  padding: 8px 10px;
  background: rgba(42, 40, 37, 0.96);
  color: rgba(250, 246, 236, 1);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  line-height: 1.5;
  text-align: center;
  border-radius: 8px;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.25);
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  transition: all 0.2s ease;
  z-index: 20;
}
.msm-tooltip::after {
  content: '';
  position: absolute;
  top: 100%;
  left: 50%;
  transform: translateX(-50%);
  border: 5px solid transparent;
  border-top-color: rgba(42, 40, 37, 0.96);
}
</style>
