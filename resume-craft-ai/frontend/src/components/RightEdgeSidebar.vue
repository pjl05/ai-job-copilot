<script setup lang="ts">
/**
 * RightEdgeSidebar — v3 右侧呼出式辅助快捷切换栏（设计文档 4.3，决策3）
 *
 * 定位：辅助角色，非主导航。与 TopBar Tab 指向相同功能，是"快捷切换"增强。
 * 触发：鼠标靠近屏幕右边缘 20px 时由 WorkspaceLayout 呼出；本组件自身
 *       mouseenter 保持显示，mouseleave 允许隐藏。
 *
 * 内容：竖向排列的图标按钮 + 分割线 + 粒子画布入口（独立页面，决策6）
 */
import { useRoute, useRouter } from 'vue-router'
import { computed } from 'vue'
import { useWorkspaceStore } from '@/stores/workspace'

const router = useRouter()
const route = useRoute()
const workspaceStore = useWorkspaceStore()

interface EdgeItem {
  key: string
  icon: string
  label: string
  target: string
  external?: boolean // 独立全屏页面（如 /canvas）
}

const items: EdgeItem[] = [
  { key: 'sections', icon: '析', label: '简历分析', target: '/workspace/sections' },
  { key: 'matching', icon: '匹', label: '岗位匹配', target: '/workspace/job-matching/new' },
  { key: 'recommendation', icon: '荐', label: '岗位推荐', target: '/workspace/job-recommendation' },
  { key: 'company-jobs', icon: '厂', label: '大厂招聘', target: '/workspace/company-jobs' },
  { key: 'interview-guides', icon: '面', label: '面试指南', target: '/workspace/interview-guides' },
]

const canvasItem: EdgeItem = {
  key: 'canvas',
  icon: '画',
  label: '粒子画布',
  target: '/canvas',
  external: true,
}

const activeKey = computed(() => {
  const path = route.path
  if (path.startsWith('/workspace/sections')) return 'sections'
  if (path.startsWith('/workspace/job-matching')) return 'matching'
  if (path.startsWith('/workspace/job-recommendation')) return 'recommendation'
  if (path.startsWith('/workspace/company-jobs')) return 'company-jobs'
  if (path.startsWith('/workspace/interview-guides')) return 'interview-guides'
  if (path.startsWith('/canvas')) return 'canvas'
  return null
})

function go(item: EdgeItem) {
  router.push(item.target)
}

function onMouseEnter() {
  workspaceStore.showRightEdge()
}

function onMouseLeave() {
  workspaceStore.hideRightEdge()
}
</script>

<template>
  <aside
    class="edge-sidebar"
    :class="{ visible: workspaceStore.rightEdgeVisible }"
    @mouseenter="onMouseEnter"
    @mouseleave="onMouseLeave"
  >
    <!-- 触发条（始终可见的细条，提示用户这里有快捷栏） -->
    <div class="edge-trigger">
      <span class="edge-trigger-line"></span>
    </div>

    <!-- 图标列表 -->
    <div class="edge-items">
      <button
        v-for="item in items"
        :key="item.key"
        class="edge-item"
        :class="{ active: activeKey === item.key }"
        :title="item.label"
        @click="go(item)"
      >
        <span class="edge-item-icon">{{ item.icon }}</span>
        <span class="edge-item-label">{{ item.label }}</span>
      </button>

      <!-- 分割线 -->
      <div class="edge-divider"></div>

      <!-- 粒子画布（决策6：独立全屏页面） -->
      <button
        class="edge-item canvas"
        :class="{ active: activeKey === 'canvas' }"
        :title="canvasItem.label"
        @click="go(canvasItem)"
      >
        <span class="edge-item-icon">{{ canvasItem.icon }}</span>
        <span class="edge-item-label">{{ canvasItem.label }}</span>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.edge-sidebar {
  width: 0;
  overflow: hidden;
  background: var(--paper);
  border-left: 1px solid transparent;
  display: flex;
  flex-direction: column;
  transition: width 0.3s cubic-bezier(0.25, 0.1, 0.25, 1),
              border-left-color 0.3s;
  position: relative;
}

/* —— 触发条（细条，始终可见） —— */
.edge-trigger {
  position: absolute;
  top: 0;
  right: 0;
  width: 4px;
  height: 100%;
  background: var(--gray-faint);
  cursor: pointer;
  transition: background 0.2s;
  z-index: 1;
}
.edge-trigger:hover {
  background: var(--accent);
}
.edge-trigger-line {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 2px;
  height: 40px;
  background: var(--muted);
  border-radius: 1px;
  opacity: 0.3;
}

/* —— 可见时展开 —— */
.edge-sidebar.visible {
  width: 64px;
  border-left-color: var(--gray-faint);
  box-shadow: -2px 0 12px rgba(0, 0, 0, 0.04);
}

/* —— 图标列表 —— */
.edge-items {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 12px 0;
  opacity: 0;
  transition: opacity 0.2s 0.1s;
}
.edge-sidebar.visible .edge-items {
  opacity: 1;
}

.edge-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  width: 52px;
  padding: 8px 4px;
  border: none;
  border-radius: var(--r-sm);
  background: transparent;
  cursor: pointer;
  transition: all 0.18s;
  position: relative;
}
.edge-item:hover {
  background: var(--bg-deep);
}
.edge-item.active {
  background: var(--ink);
}
.edge-item.active .edge-item-icon {
  color: var(--paper);
}
.edge-item.active .edge-item-label {
  color: var(--gray-light);
}

.edge-item-icon {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid var(--gray-faint);
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: all 0.18s;
}
.edge-item:hover .edge-item-icon {
  border-color: var(--accent);
  color: var(--accent);
  transform: scale(1.05);
}
.edge-item.canvas .edge-item-icon {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--paper);
}

.edge-item-label {
  font-family: var(--font-mono);
  font-size: 9px;
  letter-spacing: 0.05em;
  color: var(--muted);
  white-space: nowrap;
  transition: color 0.18s;
}
.edge-item:hover .edge-item-label {
  color: var(--ink);
}

.edge-divider {
  width: 28px;
  height: 1px;
  background: var(--gray-faint);
  margin: 4px 0;
}
</style>
