<script setup lang="ts">
/**
 * InfoCard — 信息墙单张卡片
 * --------------------------------------------------------------
 *   - 绝对定位（由父级画布通过 x/y props 控制 left/top）
 *   - 原生 mousedown/move/up 实现自由拖拽（比 HTML5 Drag API 更精确，
 *     无 ghost image 问题，适合像素级定位）
 *   - 单击（未发生明显位移）触发 select；拖拽结束触发 dragEnd
 *   - 卡片正面：类型色条 + 标题 + 副标题 + 摘要 + 已填徽标
 */
import { ref, watch, computed } from 'vue'
import { CARD_THEME, type CardInfo } from './infowall.types'

const props = withDefaults(defineProps<{
  card: CardInfo
  x: number
  y: number
  selected?: boolean
}>(), {
  selected: false,
})

const emit = defineEmits<{
  select: [id: string]
  dragEnd: [id: string, x: number, y: number]
}>()

const theme = CARD_THEME[props.card.type]

// 类型标签文案：直接用主题标签（2026-08-04 重构后 CardInfo 不再有 subtype 字段）
const typeLabel = computed(() => theme.label)

// —— 拖拽状态 ——
const dragging = ref(false)
// moved: 本次按下是否产生过明显位移（>3px），用于区分点击与拖拽
const moved = ref(false)
const offsetX = ref(0)
const offsetY = ref(0)
const curX = ref(props.x)
const curY = ref(props.y)

// 外部位置更新时同步（除非正在拖拽，避免与本地实时位置打架）
watch(() => props.x, (v) => { if (!dragging.value) curX.value = v })
watch(() => props.y, (v) => { if (!dragging.value) curY.value = v })

function onMouseDown(e: MouseEvent) {
  if (e.button !== 0) return   // 仅左键
  e.preventDefault()
  dragging.value = true
  moved.value = false
  offsetX.value = e.clientX - curX.value
  offsetY.value = e.clientY - curY.value
  document.addEventListener('mousemove', onMouseMove)
  document.addEventListener('mouseup', onMouseUp)
}

function onMouseMove(e: MouseEvent) {
  if (!dragging.value) return
  const nx = e.clientX - offsetX.value
  const ny = e.clientY - offsetY.value
  // 产生位移即标记为拖拽（避免微抖动吞掉点击）
  if (nx !== curX.value || ny !== curY.value) {
    moved.value = true
  }
  curX.value = nx
  curY.value = ny
}

function onMouseUp() {
  dragging.value = false
  document.removeEventListener('mousemove', onMouseMove)
  document.removeEventListener('mouseup', onMouseUp)
  if (moved.value) {
    emit('dragEnd', props.card.id, Math.round(curX.value), Math.round(curY.value))
  }
}

function onClick() {
  // 仅当未发生拖拽时视为点击
  if (!moved.value) emit('select', props.card.id)
}
</script>

<template>
  <div
    class="iw-card"
    :class="{ 'is-selected': selected, 'is-dragging': dragging }"
    :style="{
      left: curX + 'px',
      top: curY + 'px',
      '--card-color': theme.color,
    }"
    @mousedown="onMouseDown"
    @click="onClick"
  >
    <!-- 左侧类型色条 -->
    <span class="iw-card__bar" aria-hidden="true"></span>

    <!-- 类型标签 -->
    <span class="iw-card__type">{{ theme.icon }} {{ typeLabel }}</span>

    <h3 class="iw-card__title">{{ card.title || '未命名' }}</h3>
    <p v-if="card.subtitle" class="iw-card__subtitle">{{ card.subtitle }}</p>
    <p class="iw-card__summary">{{ card.summary || '（暂无内容，点击编辑）' }}</p>

    <!-- 已填徽标 -->
    <span class="iw-card__badge" :class="{ 'is-empty': card.fieldCount === 0 }">
      {{ card.fieldCount }}/{{ card.totalCount }}
    </span>
  </div>
</template>

<style scoped>
.iw-card {
  position: absolute;
  width: 232px;
  min-height: 124px;
  padding: 12px 14px 14px 18px;
  background: var(--paper, #fffdf7);
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 10px;
  box-shadow: 0 1px 2px rgba(20, 22, 28, 0.04), 0 2px 8px rgba(20, 22, 28, 0.04);
  cursor: grab;
  user-select: none;
  transition: box-shadow 0.18s, border-color 0.18s, transform 0.18s;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.iw-card:hover {
  box-shadow: 0 4px 14px rgba(20, 22, 28, 0.10);
  transform: translateY(-1px);
  border-color: var(--card-color);
}
.iw-card.is-dragging {
  cursor: grabbing;
  box-shadow: 0 10px 24px rgba(20, 22, 28, 0.18);
  transform: rotate(-1.2deg) scale(1.02);
  z-index: 50;
  transition: none;
}
.iw-card.is-selected {
  border-color: var(--card-color);
  box-shadow: 0 0 0 2px var(--card-color), 0 4px 14px rgba(20, 22, 28, 0.10);
}

/* 左侧色条 */
.iw-card__bar {
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 4px;
  border-radius: 0 3px 3px 0;
  background: var(--card-color);
}

.iw-card__type {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--card-color);
  text-transform: uppercase;
}

.iw-card__title {
  font-family: var(--font-serif-cn, serif);
  font-size: 16px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  margin: 2px 0 0;
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.iw-card__subtitle {
  font-size: 12px;
  color: var(--muted, #888);
  margin: 0;
  line-height: 1.4;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.iw-card__summary {
  font-size: 12.5px;
  color: var(--ink-soft, #555);
  margin: 4px 0 0;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.iw-card__badge {
  position: absolute;
  right: 10px;
  bottom: 8px;
  font-size: 10.5px;
  font-family: var(--font-mono, monospace);
  color: var(--muted, #888);
  background: rgba(20, 22, 28, 0.04);
  padding: 1px 7px;
  border-radius: 8px;
}
.iw-card__badge.is-empty {
  color: #cbd5e1;
}
</style>
