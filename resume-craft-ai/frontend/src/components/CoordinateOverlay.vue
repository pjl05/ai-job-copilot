<script setup lang="ts">
/**
 * CoordinateOverlay — 双模式坐标覆盖层（区域框选方案 §七）
 *
 * browse 模式：渲染已框选区域矩形（type 色），hover/click 区域 → 高亮该区域
 *   所有 block（整组联动）。activeRegionId 由父组件持有，与底部区域列表双向同步。
 * box 模式：渲染 BoxSelector 拖框 + 已框选区域（右上角 × 删单个），拖动时实时
 *   描边框内 block 供映射可视化验证；释放后反算 PNG 坐标 emit box-created 上抛。
 *
 * 坐标换算：regions 存 PNG 原始像素坐标，渲染时 × scale 对齐显示尺寸；
 *   BoxSelector emit 显示坐标，÷ scale 反算回 PNG 坐标存储/命中计算。
 *
 * 层叠（z-index）：block 高亮(底) < region-rect(5) < BoxSelector(10) < 删除×(20)。
 *   box 模式下 BoxSelector 覆盖全屏捕获拖框，但 × 按钮 z-index 更高仍可点。
 */
import { computed, ref, watch } from 'vue'
import type { ResumeRegion, TextBlockItem } from '@/types/document'
import { REGION_TYPES } from '@/types/document'
import BoxSelector from './BoxSelector.vue'

type Rect = { x0: number; y0: number; x1: number; y1: number }

const props = defineProps<{
  blocks: TextBlockItem[]
  page: number
  pageWidth: number
  pageHeight: number
  displayWidth: number
  displayHeight: number
  mode: 'browse' | 'box'
  regions: ResumeRegion[]
  activeRegionId: string | null
}>()

const emit = defineEmits<{
  'region-hover': [id: string | null]
  'region-select': [id: string | null]
  'box-created': [page: number, rect: Rect]
  'remove-region': [id: string]
}>()

const scaleX = computed(() =>
  props.pageWidth > 0 ? props.displayWidth / props.pageWidth : 1,
)
const scaleY = computed(() =>
  props.pageHeight > 0 ? props.displayHeight / props.pageHeight : scaleX.value,
)

// 当前页的区域 + 显示坐标 + 颜色
const pageRegions = computed(() =>
  props.regions
    .filter((r) => r.page === props.page)
    .map((r) => {
      const meta = REGION_TYPES.find((m) => m.type === r.type)
      return {
        ...r,
        color: meta?.color ?? '#6b7280',
        left: r.x0 * scaleX.value,
        top: r.y0 * scaleY.value,
        width: (r.x1 - r.x0) * scaleX.value,
        height: (r.y1 - r.y0) * scaleY.value,
      }
    }),
)

// active 区域的 paragraph_indices → 高亮其所有 block
const activeParagraphs = computed<Set<number>>(() => {
  const r = props.regions.find((x) => x.id === props.activeRegionId)
  return new Set(r ? r.paragraph_indices : [])
})

// block 显示坐标（browse 模式高亮 active 区域的 block）
const positionedBlocks = computed(() =>
  props.blocks
    .filter((b) => b.paragraph_index != null)
    .map((b) => ({
      left: b.x0 * scaleX.value,
      top: b.y0 * scaleY.value,
      width: (b.x1 - b.x0) * scaleX.value,
      height: (b.y1 - b.y0) * scaleY.value,
      paragraph_index: b.paragraph_index as number,
      isActive: activeParagraphs.value.has(b.paragraph_index as number),
    })),
)

// box 模式：实时框内 block 高亮（draft，映射可视化验证）
const draftDisplayRect = ref<Rect | null>(null)
const draftHitBlocks = computed(() => {
  const r = draftDisplayRect.value
  if (!r) return []
  return props.blocks
    .filter((b) => b.page === props.page && b.paragraph_index != null)
    .filter((b) => {
      const bx0 = b.x0 * scaleX.value
      const by0 = b.y0 * scaleY.value
      const bx1 = b.x1 * scaleX.value
      const by1 = b.y1 * scaleY.value
      return r.x0 < bx1 && r.x1 > bx0 && r.y0 < by1 && r.y1 > by0
    })
    .map((b) => ({
      left: b.x0 * scaleX.value,
      top: b.y0 * scaleY.value,
      width: (b.x1 - b.x0) * scaleX.value,
      height: (b.y1 - b.y0) * scaleY.value,
    }))
})

function onBoxDraft(rect: Rect | null) {
  draftDisplayRect.value = rect
}

function onBoxCreated(rect: Rect) {
  draftDisplayRect.value = null
  // 反算 PNG 原始像素坐标（÷ scale），由父组件做命中计算 + 类型选择
  const pngRect: Rect = {
    x0: rect.x0 / scaleX.value,
    y0: rect.y0 / scaleY.value,
    x1: rect.x1 / scaleX.value,
    y1: rect.y1 / scaleY.value,
  }
  emit('box-created', props.page, pngRect)
}

function onRegionEnter(id: string) {
  if (props.mode === 'browse') emit('region-hover', id)
}
function onRegionLeave() {
  if (props.mode === 'browse') emit('region-hover', null)
}
function onRegionClick(id: string) {
  if (props.mode === 'browse') emit('region-select', id)
}
</script>

<template>
  <div class="coord-overlay">
    <!-- block 高亮层 -->
    <template v-if="mode === 'browse'">
      <div
        v-for="b in positionedBlocks"
        :key="'b' + b.paragraph_index"
        class="block-hl"
        :class="{ active: b.isActive }"
        :style="{
          left: b.left + 'px',
          top: b.top + 'px',
          width: b.width + 'px',
          height: b.height + 'px',
        }"
      ></div>
    </template>
    <template v-else>
      <div
        v-for="(b, i) in draftHitBlocks"
        :key="'d' + i"
        class="block-hl draft-hit"
        :style="{
          left: b.left + 'px',
          top: b.top + 'px',
          width: b.width + 'px',
          height: b.height + 'px',
        }"
      ></div>
    </template>

    <!-- 区域矩形层 -->
    <div
      v-for="r in pageRegions"
      :key="r.id"
      class="region-rect"
      :class="{ active: r.id === activeRegionId }"
      :style="{
        left: r.left + 'px',
        top: r.top + 'px',
        width: r.width + 'px',
        height: r.height + 'px',
        borderColor: r.color,
        background: r.color + (r.id === activeRegionId ? '22' : '14'),
      }"
      @mouseenter="onRegionEnter(r.id)"
      @mouseleave="onRegionLeave"
      @click.stop="onRegionClick(r.id)"
    >
      <span class="region-label" :style="{ background: r.color }">{{ r.type_label }}</span>
    </div>

    <!-- box 模式：拖框层 -->
    <BoxSelector v-if="mode === 'box'" @box-draft="onBoxDraft" @box-created="onBoxCreated" />
  </div>
</template>

<style scoped>
.coord-overlay {
  position: absolute;
  inset: 0;
  pointer-events: none;
}
.block-hl {
  position: absolute;
  border: 1px solid transparent;
  border-radius: 2px;
  pointer-events: none;
  transition: background 0.15s ease, border-color 0.15s ease;
}
.block-hl.active {
  background: rgba(230, 74, 31, 0.14);
  border-color: rgba(230, 74, 31, 0.5);
}
.block-hl.draft-hit {
  background: rgba(37, 99, 235, 0.12);
  border-color: rgba(37, 99, 235, 0.5);
}
.region-rect {
  position: absolute;
  border: 1.5px solid;
  border-radius: 3px;
  pointer-events: auto;
  cursor: pointer;
  z-index: 5;
  transition: background 0.15s ease;
}
.region-rect.active {
  box-shadow: 0 0 0 2px rgba(230, 74, 31, 0.3);
}
.region-label {
  position: absolute;
  top: 2px;
  left: 2px;
  font-size: 11px;
  line-height: 16px;
  padding: 0 6px;
  border-radius: 3px;
  color: #fff;
  white-space: nowrap;
  pointer-events: none;
}
.region-del {
  position: absolute;
  top: -10px;
  right: -10px;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  border: none;
  background: #e64a1f;
  color: #fff;
  font-size: 13px;
  line-height: 18px;
  cursor: pointer;
  padding: 0;
  z-index: 20;
}
.region-del:hover {
  background: #c93d18;
}
/* BoxSelector 拖框层在区域矩形之上、删除按钮之下。
   父 .coord-overlay 是 pointer-events:none，子元素必须显式 auto 才能接收
   拖框 mousedown（否则事件穿透到下方 img，拖不动）。 */
.coord-overlay :deep(.box-selector) {
  z-index: 10;
  pointer-events: auto;
}
</style>
