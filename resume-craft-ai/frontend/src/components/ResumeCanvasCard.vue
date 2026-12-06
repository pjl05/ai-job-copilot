<script setup lang="ts">
/**
 * ResumeCanvasCard — 简历画板上的简历卡（展示单元）
 *
 * 纯展示组件：位置与拖拽由父组件 ResumeCanvas 负责（pointerdown 绑在外层包裹）。
 * 复用 useResumeThumbnail 懒加载首页 PNG 缩略图。
 * 视觉按 source_kind 区分：
 *   - upload：深色（ink）边框 + 「上传」标签
 *   - match_generated：橙色边框 + 「匹配生成」标签 + 公司·岗位/匹配分
 *     （匹配信息来自 useMatchedResumeLibrary 的 jm 元数据，按 resume.id 映射）
 */
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { type ResumeRecord } from '@/stores/resume'
import { useResumeThumbnail } from '@/composables/useResumeThumbnail'
import { useMatchedResumeLibrary } from '@/composables/useMatchedResumeLibrary'

const props = defineProps<{
  resume: ResumeRecord
}>()

const isMatched = computed(() => props.resume.source_kind === 'match_generated')

// 匹配生成简历的「公司 · 岗位 + 匹配分」元数据：jm 信息挂在
// useMatchedResumeLibrary.versions 上，按统一约定 version_id == resume.id 映射。
const { versions } = useMatchedResumeLibrary()
const matchedInfo = computed(() =>
  isMatched.value ? versions.value.find((v) => v.version_id === props.resume.id) ?? null : null,
)

const matchedTitle = computed(() => {
  const v = matchedInfo.value
  if (!v) return '匹配生成简历'
  return `${v.company_name || '未知公司'} · ${v.position_title || '岗位'}`
})

const matchedTooltip = computed(() => {
  const v = matchedInfo.value
  const score = v?.match_score != null ? `，匹配分 ${Math.round(v.match_score)}%` : ''
  return `为「${matchedTitle.value}」生成${score}。点击进入匹配区继续完善`
})

const { getThumbState, ensureThumbnail } = useResumeThumbnail()
const thumb = getThumbState(props.resume.id)

const thumbRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function setupObserver() {
  if (!thumbRef.value) return
  if (thumb.value.status === 'ready') return
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          ensureThumbnail(props.resume.id)
          if (observer) observer.disconnect()
          observer = null
          break
        }
      }
    },
    { rootMargin: '120px' },
  )
  observer.observe(thumbRef.value)
}

function retryThumb() {
  ensureThumbnail(props.resume.id)
}

function formatDate(s: string): string {
  try {
    return new Date(s).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
  } catch {
    return ''
  }
}

onMounted(setupObserver)
onBeforeUnmount(() => {
  if (observer) { observer.disconnect(); observer = null }
})
watch(() => props.resume.id, () => {
  if (observer) { observer.disconnect(); observer = null }
  setupObserver()
})
</script>

<template>
  <div class="rcc-card" :class="{ 'rcc-card--matched': isMatched }">
    <!-- 缩略图区（3:4） -->
    <div ref="thumbRef" class="rcc-thumb">
      <img
        v-if="thumb.status === 'ready' && thumb.url"
        :src="thumb.url"
        alt="简历预览"
        class="rcc-thumb-img"
        draggable="false"
      />
      <div v-else class="rcc-thumb-ph">
        <template v-if="thumb.status === 'rendering' || thumb.status === 'loading'">
          <span class="rcc-spin"></span>
        </template>
        <template v-else-if="thumb.status === 'failed'">
          <span class="rcc-ph-err">!</span>
          <button class="rcc-retry" @click.stop="retryThumb">重试</button>
        </template>
        <template v-else>
          <span class="rcc-ph-idle">简历</span>
        </template>
      </div>
    </div>
    <!-- 信息条 -->
    <div class="rcc-meta">
      <span class="rcc-title" :title="matchedInfo ? matchedTitle : ''">
        {{ matchedInfo ? matchedTitle : formatDate(resume.created_at) }}
      </span>
      <span class="rcc-tag">{{ isMatched ? '匹配生成' : '上传' }}</span>
    </div>
    <!-- hover 白话提示气泡 -->
    <span class="rcc-tooltip" v-if="!isMatched">点击进入分析区，你可以进行详细的分析与简历的修改</span>
    <span class="rcc-tooltip" v-else>{{ matchedTooltip }}</span>
  </div>
</template>

<style scoped>
.rcc-card {
  width: 150px;
  background: var(--paper);
  border: 2px solid var(--ink);
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  user-select: none;
  pointer-events: none; /* 拖拽/点击由外层包裹处理，避免图片拖拽默认行为 */
}
/* 匹配生成简历：橙色系（沿用旧匹配卡视觉语言），区别于上传简历的墨色 */
.rcc-card--matched {
  border-color: #e8842c;
  box-shadow: 0 4px 12px rgba(232, 132, 44, 0.18);
}
.rcc-thumb {
  width: 100%;
  aspect-ratio: 3 / 4;
  background: var(--bg-deep, #f4f1ec);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.rcc-thumb-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: top center;
  background: #fff;
  pointer-events: none;
}
.rcc-thumb-ph {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 11px;
}
.rcc-ph-idle { opacity: 0.6; font-family: var(--font-body); }
.rcc-ph-err { color: #c0392b; font-weight: 700; }
.rcc-retry {
  background: transparent; border: 1px solid var(--gray-faint);
  border-radius: 999px; padding: 2px 10px; font-size: 10px;
  color: var(--ink); cursor: pointer; pointer-events: auto;
}
.rcc-spin {
  width: 22px; height: 22px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--ink);
  border-radius: 50%;
  animation: rcc-spin 0.8s linear infinite;
}
@keyframes rcc-spin { to { transform: rotate(360deg); } }
.rcc-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 10px;
  border-top: 1px solid var(--gray-faint);
}
.rcc-date {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.03em;
}
.rcc-tag {
  background: var(--ink);
  color: var(--paper);
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 4px;
  letter-spacing: 0.04em;
  white-space: nowrap;
}
.rcc-card--matched .rcc-tag {
  background: #e8842c;
}
.rcc-title {
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.02em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* hover 白话提示气泡：出现在卡片上方 */
.rcc-tooltip {
  position: absolute;
  bottom: calc(100% + 10px);
  left: 50%;
  transform: translateX(-50%) translateY(4px);
  width: 220px;
  padding: 10px 12px;
  background: rgba(42, 40, 37, 0.96);
  color: rgba(250, 246, 236, 1);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  line-height: 1.7;
  border-radius: 8px;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.25);
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  transition: all 0.2s ease;
  z-index: 20;
}
.rcc-tooltip::after {
  content: '';
  position: absolute;
  top: 100%;
  left: 50%;
  transform: translateX(-50%);
  border: 6px solid transparent;
  border-top-color: rgba(42, 40, 37, 0.96);
}
/* 气泡通过 .rcv-node（父级 wrapper）hover 触发，因为本 card 的 pointer-events 为 none */
</style>
