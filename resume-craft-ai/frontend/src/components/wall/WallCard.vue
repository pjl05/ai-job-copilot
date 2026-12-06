<script setup lang="ts">
/**
 * WallCard — 面板墙上的一张卡片
 * --------------------------------------------------------------
 * 在 #f2ede3 主题色背景上以米色纸感卡片浮起；支持自由拖动。
 * 卡片只负责外观与视觉反馈，位置/层级/拖拽状态由父页面（PanelWallPage）管理，
 * 父级通过 window 级 pointer 监听驱动拖拽并持久化坐标。
 */
interface Props {
  cardId: string
  /** 入场延迟（秒） */
  delay?: number
  /** 卡片在画布中的坐标（相对 .wall-stage 左上角） */
  pos?: { x: number; y: number }
  /** 层级 */
  z?: number
  /** 是否正在被拖动 */
  dragging?: boolean
}
withDefaults(defineProps<Props>(), { delay: 0, z: 1, dragging: false })
</script>

<template>
  <div
    class="wall-card"
    :class="{ 'is-dragging': dragging, 'is-placed': !!pos }"
    :style="{
      left: pos ? pos.x + 'px' : undefined,
      top: pos ? pos.y + 'px' : undefined,
      zIndex: z,
      animationDelay: delay + 's',
    }"
  >
    <slot />
  </div>
</template>

<style scoped>
.wall-card {
  position: absolute;
  width: 380px;
  /* 比背景略亮一点的纸面 + 深描边，让卡片在 #f2ede3 背景上有边界 */
  background: #faf6ec;
  border-radius: 4px;
  user-select: none;
  touch-action: none;
  /* 默认不可见，等位置就绪后通过 .is-placed 触发入场动画 */
  opacity: 0;
  transition: box-shadow 0.18s ease;
}
/* 位置就绪后播放入场动画（动画 both fill 会把最终 opacity:1 保持住） */
.wall-card.is-placed {
  animation: cardIn 0.6s cubic-bezier(0.34, 1.56, 0.64, 1) both;
}
.wall-card:hover {
  box-shadow:
    6px 12px 22px rgba(0, 0, 0, 0.26),
    14px 24px 48px rgba(0, 0, 0, 0.16),
    inset 0 1px 0 rgba(255, 255, 255, 0.6);
}
.wall-card.is-dragging {
  cursor: grabbing;
  transition: none;
  box-shadow:
    8px 16px 28px rgba(0, 0, 0, 0.32),
    18px 30px 60px rgba(0, 0, 0, 0.2),
    inset 0 1px 0 rgba(255, 255, 255, 0.6);
}
@keyframes cardIn {
  from { opacity: 0; transform: translateY(18px); }
  to   { opacity: 1; transform: translateY(0); }
}
</style>
