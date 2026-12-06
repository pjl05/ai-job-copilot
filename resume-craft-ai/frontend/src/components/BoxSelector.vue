<script setup lang="ts">
/**
 * BoxSelector — 拖框画矩形（区域框选方案 §七）
 *
 * 纯交互层：监听 mousedown→mousemove→mouseup 画一个矩形，实时 emit 显示坐标
 * 的 rect（CSS px，相对自身左上角）。父组件（CoordinateOverlay）负责：
 *   - box-draft：实时反算 PNG 坐标 → 高亮框内 block（映射可视化验证）
 *   - box-created：反算 PNG 坐标 + page → 上抛 LeftPanel 做命中计算 + 类型选择
 *
 * 坐标系：emit 的 rect 是「显示坐标」（CSS px）。父组件用 scaleX/scaleY 反算
 * 回 PNG 原始像素坐标存储（窗口缩放时区域仍能正确重绘）。
 *
 * 鲁棒性：mousedown 在元素上触发，mousemove/mouseup 委托到 document，这样
 * 拖动时鼠标移出 overlay 边界也不会中断拖框。
 */
import { ref, computed, onBeforeUnmount } from 'vue'

type Rect = { x0: number; y0: number; x1: number; y1: number }

const emit = defineEmits<{
  'box-draft': [rect: Rect | null]
  'box-created': [rect: Rect]
}>()

const elRef = ref<HTMLElement | null>(null)
const drawing = ref(false)
const start = ref({ x: 0, y: 0 })
const current = ref({ x: 0, y: 0 })

const draftStyle = computed(() => {
  if (!drawing.value) return { display: 'none' }
  return {
    left: Math.min(start.value.x, current.value.x) + 'px',
    top: Math.min(start.value.y, current.value.y) + 'px',
    width: Math.abs(current.value.x - start.value.x) + 'px',
    height: Math.abs(current.value.y - start.value.y) + 'px',
  }
})

/** 鼠标位置相对 box-selector 左上角（用 getBoundingClientRect 避免子元素干扰）。 */
function pos(clientX: number, clientY: number) {
  const el = elRef.value
  if (!el) return { x: 0, y: 0 }
  const r = el.getBoundingClientRect()
  return { x: clientX - r.left, y: clientY - r.top }
}

function onMove(e: MouseEvent) {
  if (!drawing.value) return
  current.value = pos(e.clientX, e.clientY)
  emit('box-draft', {
    x0: Math.min(start.value.x, current.value.x),
    y0: Math.min(start.value.y, current.value.y),
    x1: Math.max(start.value.x, current.value.x),
    y1: Math.max(start.value.y, current.value.y),
  })
}

function finish() {
  if (!drawing.value) return
  drawing.value = false
  document.removeEventListener('mousemove', onMove)
  document.removeEventListener('mouseup', finish)
  const rect: Rect = {
    x0: Math.min(start.value.x, current.value.x),
    y0: Math.min(start.value.y, current.value.y),
    x1: Math.max(start.value.x, current.value.x),
    y1: Math.max(start.value.y, current.value.y),
  }
  emit('box-draft', null)
  // 过滤误点（<4px 视为点击而非拖框）
  if (rect.x1 - rect.x0 > 4 && rect.y1 - rect.y0 > 4) {
    emit('box-created', rect)
  }
}

function onDown(e: MouseEvent) {
  e.preventDefault()
  drawing.value = true
  const p = pos(e.clientX, e.clientY)
  start.value = p
  current.value = p
  // 委托到 document，避免鼠标移出 overlay 时拖框中断
  document.addEventListener('mousemove', onMove)
  document.addEventListener('mouseup', finish)
}

onBeforeUnmount(() => {
  document.removeEventListener('mousemove', onMove)
  document.removeEventListener('mouseup', finish)
})
</script>

<template>
  <div ref="elRef" class="box-selector" @mousedown="onDown">
    <div class="draft" :style="draftStyle"></div>
  </div>
</template>

<style scoped>
.box-selector {
  position: absolute;
  inset: 0;
  cursor: crosshair;
}
.draft {
  position: absolute;
  border: 1.5px dashed #e64a1f;
  background: rgba(230, 74, 31, 0.08);
  pointer-events: none;
}
</style>
