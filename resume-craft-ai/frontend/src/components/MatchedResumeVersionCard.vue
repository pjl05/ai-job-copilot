<script setup lang="ts">
/**
 * MatchedResumeVersionCard — 简历画板上的「匹配生成版」单卡（Phase 1.5）
 *
 * 替换原 MatchedStackMarker 的「堆叠」形态：每个 MATCH_GENERATED 版本都
 * 是独立的节点（一次匹配 = 一个版本），不再按 job_matching_id 堆叠。
 *
 * 视觉：
 *   - 橙色边框（区别于上传简历卡的深色）
 *   - 顶部「匹配」标签
 *   - 右上匹配分角标
 *   - 公司 · 岗位 标注
 *   - 缩略图区（3:4，复用 useVersionThumbnail 懒加载首页 PNG）
 *   - hover 显示点击提示（点击进入分析或匹配）
 *
 * 纯展示：位置/拖拽/点击由父组件 ResumeCanvas 负责（与 MatchedStackMarker 同模式）。
 */
import { computed, ref, onMounted, onBeforeUnmount, watch } from 'vue'
import type { MatchedResumeVersionItem } from '@/composables/useMatchedResumeLibrary'
import { useVersionThumbnail } from '@/composables/useVersionThumbnail'

const props = defineProps<{
  version: MatchedResumeVersionItem
}>()

const { getThumbState, ensureThumbnail } = useVersionThumbnail()
const thumb = getThumbState(props.version.version_id)

const thumbRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function setupObserver() {
  if (!thumbRef.value) return
  if (thumb.value.status === 'ready') return
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          ensureThumbnail(props.version.version_id)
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
  ensureThumbnail(props.version.version_id)
}

function formatDate(s: string): string {
  try {
    return new Date(s).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
  } catch {
    return ''
  }
}

const label = computed(() => {
  const c = props.version.company_name || '未知公司'
  const p = props.version.position_title || '岗位'
  return `${c} · ${p}`
})

const scoreText = computed(() =>
  props.version.match_score != null
    ? `${Math.round(props.version.match_score)}%`
    : '—',
)

onMounted(setupObserver)
onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
})
watch(
  () => props.version.version_id,
  () => {
    if (observer) {
      observer.disconnect()
      observer = null
    }
    setupObserver()
  },
)
</script>

<template>
  <div class="mrv-card">
    <!-- 缩略图区（3:4） -->
    <div ref="thumbRef" class="mrv-thumb">
      <img
        v-if="thumb.status === 'ready' && thumb.url"
        :src="thumb.url"
        alt="匹配简历预览"
        class="mrv-thumb-img"
        draggable="false"
      />
      <div v-else class="mrv-thumb-ph">
        <template v-if="thumb.status === 'loading'">
          <span class="mrv-spin"></span>
        </template>
        <template v-else-if="thumb.status === 'failed'">
          <span class="mrv-ph-err">!</span>
          <button class="mrv-retry" @click.stop="retryThumb">重试</button>
        </template>
        <template v-else>
          <span class="mrv-ph-idle">简历</span>
        </template>
      </div>
      <!-- 匹配分角标 -->
      <span class="mrv-score">{{ scoreText }}</span>
    </div>
    <!-- 信息条 -->
    <div class="mrv-meta">
      <span class="mrv-date">{{ formatDate(version.created_at) }}</span>
      <span class="mrv-tag">匹配</span>
    </div>
    <!-- 底部公司 · 岗位 标注 -->
    <div class="mrv-label">{{ label }}</div>
    <!-- hover 白话提示气泡 -->
    <span class="mrv-tooltip">点击进入分析或匹配</span>
  </div>
</template>

<style scoped>
.mrv-card {
  width: 130px;
  background: var(--paper);
  border: 2px solid #d97706;
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 4px 12px rgba(217, 119, 6, 0.18);
  user-select: none;
  pointer-events: none; /* 拖拽/点击由外层包裹处理 */
  position: relative;
}

.mrv-thumb {
  width: 100%;
  aspect-ratio: 3 / 4;
  background: #f7f7f8;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
}
.mrv-thumb-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: top center;
  background: #fff;
  pointer-events: none;
}
.mrv-thumb-ph {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 11px;
}
.mrv-ph-idle {
  opacity: 0.6;
  font-family: var(--body, var(--font-body));
}
.mrv-ph-err {
  color: #c0392b;
  font-weight: 700;
}
.mrv-retry {
  background: transparent;
  border: 1px solid #d97706;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 10px;
  color: #d97706;
  cursor: pointer;
  pointer-events: auto;
}
.mrv-spin {
  width: 22px;
  height: 22px;
  border: 2px solid #fde6c4;
  border-top-color: #d97706;
  border-radius: 50%;
  animation: mrv-spin 0.8s linear infinite;
}
@keyframes mrv-spin {
  to {
    transform: rotate(360deg);
  }
}

.mrv-score {
  position: absolute;
  top: 7px;
  right: 7px;
  background: rgba(217, 119, 6, 0.92);
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 5px;
  font-family: var(--font-mono);
}

.mrv-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 9px;
  border-top: 1px solid #fde6c4;
}
.mrv-date {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: 0.03em;
}
.mrv-tag {
  background: #d97706;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 4px;
  letter-spacing: 0.04em;
}
.mrv-label {
  position: absolute;
  bottom: -18px;
  left: 50%;
  transform: translateX(-50%);
  white-space: nowrap;
  font-size: 11px;
  font-weight: 600;
  color: #9a3412;
  font-family: var(--body, var(--font-body));
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* hover 白话提示气泡 */
.mrv-tooltip {
  position: absolute;
  bottom: calc(100% + 10px);
  left: 50%;
  transform: translateX(-50%) translateY(4px);
  width: 200px;
  padding: 9px 11px;
  background: rgba(42, 40, 37, 0.96);
  color: rgba(250, 246, 236, 1);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
  border-radius: 8px;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.25);
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  transition: all 0.2s ease;
  z-index: 20;
}
.mrv-tooltip::after {
  content: '';
  position: absolute;
  top: 100%;
  left: 50%;
  transform: translateX(-50%);
  border: 6px solid transparent;
  border-top-color: rgba(42, 40, 37, 0.96);
}
</style>