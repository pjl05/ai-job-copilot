<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useResumeThumbnail } from '@/composables/useResumeThumbnail'

const props = withDefaults(defineProps<{
  resumeId: string
  alt?: string
  size?: 'table' | 'picker'
}>(), {
  alt: '简历预览',
  size: 'table',
})

const { getThumbState, ensureThumbnail } = useResumeThumbnail()
const thumb = getThumbState(props.resumeId)
const root = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null

function load() {
  ensureThumbnail(props.resumeId).catch(() => {})
}

function observe() {
  observer?.disconnect()
  observer = null
  if (!root.value || typeof IntersectionObserver === 'undefined') {
    load()
    return
  }
  observer = new IntersectionObserver((entries) => {
    if (entries.some((entry) => entry.isIntersecting)) {
      load()
      observer?.disconnect()
      observer = null
    }
  }, { rootMargin: '120px' })
  observer.observe(root.value)
}

onMounted(observe)
onBeforeUnmount(() => observer?.disconnect())
watch(() => props.resumeId, observe)
</script>

<template>
  <span ref="root" class="resume-thumb" :class="`resume-thumb-${size}`">
    <img v-if="thumb.status === 'ready' && thumb.url" :src="thumb.url" :alt="alt" loading="lazy" />
    <span v-else-if="thumb.status === 'loading' || thumb.status === 'rendering'" class="thumb-loading"></span>
    <span v-else-if="thumb.status === 'failed'" class="thumb-placeholder thumb-error">!</span>
    <span v-else class="thumb-placeholder">CV</span>
  </span>
</template>

<style scoped>
.resume-thumb { display: inline-grid; flex: 0 0 auto; place-items: center; overflow: hidden; border: 1px solid var(--line); border-radius: 4px; background: #fff; box-shadow: 0 2px 7px rgba(10, 14, 26, .08); }
.resume-thumb-table { width: 34px; height: 46px; }
.resume-thumb-picker { width: 76px; height: 102px; }
.resume-thumb img { width: 100%; height: 100%; object-fit: contain; object-position: top center; }
.thumb-placeholder { color: var(--muted); font: 700 10px var(--font-mono); }
.thumb-error { color: var(--accent); }
.thumb-loading { width: 16px; height: 16px; border: 2px solid var(--line); border-top-color: var(--accent); border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
