<script setup lang="ts">
/**
 * WorkspaceLayout — v4 主工作区外壳（无顶部导航）
 *
 * CSS Grid 布局（全高，无 header）：
 *   ┌──────────────────────────────────────────────┐
 *   │            <router-view> 主区（随专区切换）      │
 *   └──────────────────────────────────────────────┘
 *
 * v4 决策：
 *   - 顶部导航已移至信息墙（/wall），workspace 无 header
 *   - 左上角浮动 F 按钮可返回信息墙
 *   - 旧 /workspace/* 路由仍兼容（仍可访问 LeftPanel 内的功能）
 *   - 关闭了旧的鼠标触发逻辑（已无右边缘栏）
 *
 * 状态管理：workspaceStore 仅保留 leftCollapsed，作用于旧路由
 */
import { onMounted, onUnmounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import LeftPanel from './LeftPanel.vue'
import RightEdgeSidebar from './RightEdgeSidebar.vue'
import { useWorkspaceStore } from '@/stores/workspace'

const workspaceStore = useWorkspaceStore()
const route = useRoute()
const router = useRouter()

const leftCollapsed = computed(() => workspaceStore.leftCollapsed)

/**
 * 是否启用 v4 三栏区（不含 LeftPanel / EdgeSidebar）。
 * - 三大专区（resume / delivery / profile）：完全清洁的主区布局
 * - 旧路由（sections / job-matching / interview-guides 等）：保留 LeftPanel + EdgeSidebar
 */
const isV4Zone = computed(() => {
  const p = route.path
  return (
    p === '/workspace' ||
    p === '/workspace/' ||
    p.startsWith('/workspace/resume') ||
    p.startsWith('/workspace/delivery') ||
    p.startsWith('/workspace/profile')
  )
})

/**
 * 是否挂载左侧简历预览（LeftPanel）。
 * - 简历专区编辑器模式：是（三栏：左预览 + 中历史 + 右聊天）
 * - 简历专区简历库模式：否（简历列表独占主区）
 * - 投递专区：否（内容较大，独占主区更舒服）
 * - 旧功能路由：是（兼容 v3 行为）
 */
const hasLeftPanel = computed(() => {
  if (!isV4Zone.value) return true
  if (route.path.startsWith('/workspace/resume')) {
    return workspaceStore.showLeftPanelInResume
  }
  return false
})

/**
 * 是否同时挂载右侧呼出式辅助栏。
 * 仅旧路由保留；v4 专区下不显示，避免挤压聊天区。
 */
const hasRightEdge = computed(() => !isV4Zone.value)

function toggleLeftPanel() {
  workspaceStore.toggleLeftPanel()
}

/** 返回信息墙 */
function goToWall() {
  router.push('/wall')
}

// 仅在非 v4 专区下保留 EdgeSidebar 的鼠标触发逻辑
const TRIGGER_ZONE = 20
const SAFE_ZONE = 70

function onMouseMove(e: MouseEvent) {
  if (isV4Zone.value) return
  const distanceToRight = window.innerWidth - e.clientX
  if (distanceToRight < TRIGGER_ZONE) {
    workspaceStore.showRightEdge()
  } else if (workspaceStore.rightEdgeVisible && distanceToRight > SAFE_ZONE) {
    workspaceStore.hideRightEdge()
  }
}

function onResize() {
  // 仅在旧路由下沿用窄屏自动收起
  if (isV4Zone.value) return
  if (window.innerWidth < 1024 && !workspaceStore.leftCollapsed) {
    workspaceStore.setLeftCollapsed(true)
  }
}

onMounted(() => {
  window.addEventListener('mousemove', onMouseMove, { passive: true })
  window.addEventListener('resize', onResize, { passive: true })
})

onUnmounted(() => {
  window.removeEventListener('mousemove', onMouseMove)
  window.removeEventListener('resize', onResize)
})
</script>

<template>
  <div
    class="workspace"
    :class="{
      'left-collapsed': leftCollapsed,
      'is-v4-zone': isV4Zone,
      'has-resume-panel': hasLeftPanel && route.path.startsWith('/workspace/resume'),
    }"
  >
    <!-- 顶部居中：展开信息墙 -->
    <button
      class="workspace__back-fab"
      title="展开信息墙"
      aria-label="展开信息墙"
      @click="goToWall"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="18 15 12 9 6 15" />
      </svg>
      <span>展开信息墙</span>
    </button>

    <!-- 左侧简历预览（简历专区 / 旧路由显示） -->
    <div
      v-if="hasLeftPanel"
      class="workspace__left"
      :class="{ collapsed: leftCollapsed }"
    >
      <LeftPanel />
    </div>

    <!-- 左栏收起时的浮动"展开"入口 -->
    <button
      v-if="hasLeftPanel && leftCollapsed"
      class="workspace__expand-fab"
      title="展开简历预览"
      aria-label="展开简历预览"
      @click="toggleLeftPanel"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="9 18 15 12 9 6" />
      </svg>
    </button>
    <!-- 主区 -->
    <main class="workspace__right">
      <router-view v-slot="{ Component }">
        <Transition name="panel-switch" mode="out-in">
          <component :is="Component" />
        </Transition>
      </router-view>
    </main>

    <!-- 右侧呼出式辅助栏：仅旧路由可见 -->
    <RightEdgeSidebar v-if="hasRightEdge" class="workspace__edge" />
  </div>
</template>

<style scoped>
.workspace {
  display: grid;
  grid-template-columns: auto 1fr auto;
  grid-template-rows: 1fr;
  height: 100vh;
  overflow: hidden;
  background: var(--bg);
  position: relative;
}

/* —— 顶部居中：展开信息墙 —— */
.workspace__back-fab {
  position: absolute;
  top: 0;
  left: 50%;
  transform: translateX(-50%);
  z-index: 90;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 20px 8px;
  cursor: pointer;
  background: rgba(42, 40, 37, 0.92);
  border: 1px solid rgba(42, 40, 37, 0.95);
  border-top: none;
  border-radius: 0 0 10px 10px;
  box-shadow: 0 4px 14px rgba(20, 22, 28, 0.18);
  transition: all 0.2s;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  letter-spacing: 2px;
  color: rgba(250, 246, 236, 1);
}
.workspace__back-fab svg {
  width: 13px;
  height: 13px;
}
.workspace__back-fab:hover {
  background: rgba(212, 132, 56, 0.98);
  border-color: rgba(212, 132, 56, 1);
  color: #fff;
  box-shadow: 0 6px 20px rgba(212, 132, 56, 0.35);
  transform: translateX(-50%) translateY(1px);
}

/* —— 左栏：默认 520px，收起时 0 —— */
.workspace__left {
  grid-column: 1;
  grid-row: 1;
  width: 520px;
  overflow: hidden;
  transition: width 0.4s cubic-bezier(0.25, 0.1, 0.25, 1);
  position: relative;
  z-index: 10;
}
.workspace__left.collapsed {
  width: 0;
}

.workspace.left-collapsed .workspace__right {
  grid-column: 1 / 3;
}

/* —— 右栏：默认填充剩余宽度 —— */
.workspace__right {
  grid-column: 2;
  grid-row: 1;
  overflow-y: auto;
  overflow-x: hidden;
  transition: grid-column 0.4s cubic-bezier(0.25, 0.1, 0.25, 1);
  background: var(--bg);
}

/* v4 专区下：投递 / 个人专区独占全宽；简历专区保留左栏但变窄 */
.workspace.is-v4-zone:not(.has-resume-panel) {
  grid-template-columns: 1fr;
}
.workspace.is-v4-zone:not(.has-resume-panel) .workspace__right {
  grid-column: 1;
}

/* 简历专区：左栏保持原 520px（:not(.collapsed) 避免覆盖收起态的 width:0，
   否则特异性相同且后定义会使收起失效） */
.workspace.has-resume-panel .workspace__left:not(.collapsed) {
  width: 520px;
}

/* 简历专区：左栏顶部为固定 toggle 让出空间，避免「简历预览」标题被遮挡 */
.workspace.has-resume-panel :deep(.left-panel) {
  padding-top: 60px;
  box-sizing: border-box;
}

/* —— 右侧呼出栏（旧路由可见） —— */
.workspace__edge {
  grid-column: 3;
  grid-row: 1;
  z-index: 20;
}

/* —— 左栏收起时的"展开"按钮 —— */
.workspace__expand-fab {
  position: absolute;
  left: 12px;
  top: 68px;
  z-index: 80;
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  pointer-events: auto;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  color: var(--muted);
  box-shadow: 2px 2px 0 var(--gray-faint);
  transition: all 0.18s;
}
.workspace__expand-fab:hover {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
  box-shadow: 2px 2px 0 var(--ink);
}
.workspace__expand-fab svg {
  width: 14px;
  height: 14px;
}

/* ===== 响应式断点 ===== */

/* 1280-1440px：左栏 440px */
@media (max-width: 1440px) and (min-width: 1281px) {
  .workspace__left {
    width: 440px;
  }
}

/* 1024-1280px：左栏自动收起（CSS层面确保收起，展开时浮层覆盖） */
@media (max-width: 1280px) and (min-width: 1025px) {
  .workspace__left:not(.collapsed) {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 440px;
    z-index: 50;
    box-shadow: 4px 0 16px rgba(0, 0, 0, 0.1);
  }
  /* 右栏始终占满 */
  .workspace:not(.left-collapsed) .workspace__right {
    grid-column: 1 / 3;
  }
}

/* <1024px：移动端，左栏作为抽屉 */
@media (max-width: 1024px) {
  .workspace__left:not(.collapsed) {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 100%;
    max-width: 440px;
    z-index: 50;
    box-shadow: 4px 0 16px rgba(0, 0, 0, 0.15);
  }
  .workspace__right {
    grid-column: 1 / 3;
  }
}

/* ===== 面板切换过渡（墨印书香风格：淡入 + 微上浮） ===== */
.panel-switch-enter-active {
  transition: opacity 0.25s cubic-bezier(0.25, 0.1, 0.25, 1),
              transform 0.25s cubic-bezier(0.25, 0.1, 0.25, 1);
}
.panel-switch-leave-active {
  transition: opacity 0.15s cubic-bezier(0.25, 0.1, 0.25, 1),
              transform 0.15s cubic-bezier(0.25, 0.1, 0.25, 1);
}
.panel-switch-enter-from {
  opacity: 0;
  transform: translateY(8px);
}
.panel-switch-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

/* 尊重用户偏好：减少动效时禁用过渡 */
@media (prefers-reduced-motion: reduce) {
  .panel-switch-enter-active,
  .panel-switch-leave-active {
    transition: none;
  }
  .panel-switch-enter-from,
  .panel-switch-leave-to {
    opacity: 0;
    transform: none;
  }
}
</style>
