<script setup lang="ts">
/**
 * ResumeCard — 个人专区「简历库」卡片（个人专区 §三）
 *
 * 单张卡片：
 *   - 顶部：首页 PNG 缩略图（3:4 容器，object-fit: contain）
 *     · ready：显示 PNG，hover 轻微放大
 *     · loading/rendering：占位 + 加载动画
 *     · failed：占位 + 错误提示 + 重试
 *     · idle：占位 + "点击生成预览"
 *   - 底部：上传日期 + 「下载到本地」按钮（极简信息区）
 *
 * 交互：
 *   - 点击卡片主体 → /workspace/resume
 *   - 下载按钮：直接打开 file_url 下载源文件
 *   - IntersectionObserver：可视时触发 ensureThumbnail
 */
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useResumeStore, type ResumeRecord } from '@/stores/resume'
import { useResumeThumbnail } from '@/composables/useResumeThumbnail'

const props = defineProps<{
  resume: ResumeRecord
  index: number // 0 = 最新
  total: number
}>()

const emit = defineEmits<{
  (e: 'select', resumeId: string): void
}>()

const resumeStore = useResumeStore()
const { getThumbState, ensureThumbnail } = useResumeThumbnail()

const thumb = getThumbState(props.resume.id)

// —— 下载 ——
const hasFile = computed(() => !!props.resume.file_url)

// —— 缩略图容器引用（IntersectionObserver 用）——
const thumbRef = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function formatDate(s: string): string {
  try {
    return new Date(s).toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    })
  } catch {
    return ''
  }
}

const cardNumber = computed(() => props.total - props.index)
const isLatest = computed(() => props.index === 0)

function goAnalyze() {
  // 选中这份简历：LeftPanel / ResumeCenterPanel 会跟随 currentResume 加载，
  // 这样点击非最新简历也能在简历专区左侧展示对应预览。
  resumeStore.setCurrentResume(props.resume.id)
  // 通知父组件切换到编辑器/分析模式（同步触发，立即生效）。
  // 不需要 router.push —— 我们已经在 /workspace/resume 路由上，
  // emit('select') 已经触发了父组件的视图切换。
  // 如果 URL 残留了 ?jobMatchingId=xxx，router.push 到相同路径会改变 query，
  // 可能引发不必要的副作用。
  emit('select', props.resume.id)
}

function onDownload(e: Event) {
  e.stopPropagation()
  if (props.resume.file_url) {
    window.open(props.resume.file_url, '_blank', 'noopener')
  }
}

function retryThumb() {
  ensureThumbnail(props.resume.id)
}

// —— IntersectionObserver：可视时懒加载缩略图 ——
function setupObserver() {
  if (!thumbRef.value) return
  // 已 ready 则无需观察
  if (thumb.value.status === 'ready') return
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          ensureThumbnail(props.resume.id)
          // 命中后停止观察（成功/失败由状态机驱动，不再重复触发）
          if (observer) observer.disconnect()
          observer = null
          break
        }
      }
    },
    { rootMargin: '100px' },
  )
  observer.observe(thumbRef.value)
}

onMounted(setupObserver)

onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
})

// resume.id 变化时重置观察（卡片复用场景）
watch(
  () => props.resume.id,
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
  <article
    class="rc"
    :class="{ latest: isLatest }"
    @click="goAnalyze"
  >
    <!-- 缩略图区 -->
    <div ref="thumbRef" class="rc-thumb">
      <img
        v-if="thumb.status === 'ready' && thumb.url"
        :src="thumb.url"
        :alt="`简历 ${cardNumber} 预览`"
        class="rc-thumb-img"
        loading="lazy"
      />

      <!-- 占位 / 加载 / 失败 -->
      <div v-else class="rc-thumb-placeholder">
        <template v-if="thumb.status === 'rendering' || thumb.status === 'loading'">
          <span class="rc-spinner"></span>
          <p class="rc-ph-text">正在生成预览…</p>
          <p class="rc-ph-hint">首次渲染约 3-5 秒</p>
        </template>
        <template v-else-if="thumb.status === 'failed'">
          <span class="rc-ph-icon rc-ph-icon--err">!</span>
          <p class="rc-ph-text">预览生成失败</p>
          <button class="rc-ph-retry" @click.stop="retryThumb">重试</button>
        </template>
        <template v-else>
          <span class="rc-ph-icon">W</span>
          <p class="rc-ph-text">点击生成预览</p>
        </template>
      </div>
    </div>

    <!-- 信息区：日期 + 下载按钮（极简） -->
    <div class="rc-body">
      <p class="rc-meta">{{ formatDate(resume.created_at) }}</p>
      <button
        class="rc-download"
        :disabled="!hasFile"
        @click.stop="onDownload"
      >
        <span class="rc-download-icon">↓</span> 下载到本地
      </button>
    </div>
  </article>
</template>

<style scoped>
.rc {
  position: relative;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease;
  display: flex;
  flex-direction: column;
}
.rc:hover {
  border-color: var(--ink);
  transform: translateY(-2px);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.06);
}
.rc.latest {
  border-color: var(--ink);
}
.rc.latest::after {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  width: 3px;
  height: 100%;
  background: var(--accent);
  z-index: 2;
}

/* —— 缩略图区（3:4 纵向）—— */
.rc-thumb {
  position: relative;
  width: 100%;
  aspect-ratio: 3 / 4;
  background: var(--bg-deep, #f4f1ec);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.rc-thumb-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: top center;
  transition: transform 0.3s ease;
  background: #fff;
}
.rc:hover .rc-thumb-img {
  transform: scale(1.03);
}

.rc-thumb-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--muted);
  padding: 16px;
  text-align: center;
}
.rc-ph-icon {
  width: 44px;
  height: 44px;
  border-radius: 6px;
  background: var(--ink);
  color: var(--paper);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
}
.rc-ph-icon--err {
  background: #c0392b;
}
.rc-ph-text {
  font-family: var(--font-body);
  font-size: 13px;
  margin: 0;
  color: var(--ink-soft);
}
.rc-ph-hint {
  font-family: var(--font-mono);
  font-size: 10px;
  margin: 0;
  color: var(--gray-mid);
  letter-spacing: 0.05em;
}
.rc-ph-retry {
  background: transparent;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  padding: 4px 12px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink);
  cursor: pointer;
  transition: all 0.18s;
}
.rc-ph-retry:hover {
  border-color: var(--ink);
  background: var(--paper-warm);
}

.rc-spinner {
  width: 28px;
  height: 28px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: rc-spin 0.8s linear infinite;
}
@keyframes rc-spin {
  to {
    transform: rotate(360deg);
  }
}

/* —— 信息区 —— */
.rc-body {
  padding: 12px 14px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rc-meta {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  margin: 0;
  letter-spacing: 0.04em;
}

/* —— 下载按钮 —— */
.rc-download {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  padding: 8px 12px;
  background: var(--ink);
  color: var(--paper);
  border: 1px solid var(--ink);
  border-radius: 6px;
  font-family: var(--font-body);
  font-size: 12px;
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease, opacity 0.18s ease;
}
.rc-download:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
}
.rc-download:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.rc-download-icon {
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1;
}

@media (prefers-reduced-motion: reduce) {
  .rc,
  .rc-thumb-img,
  .rc-download,
  .rc-spinner {
    transition: none;
    animation: none;
  }
}
</style>
