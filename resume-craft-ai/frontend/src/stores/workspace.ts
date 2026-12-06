import { defineStore } from 'pinia'
import { ref } from 'vue'

/**
 * Workspace Store（v3）
 *
 * 管理 WorkspaceLayout 的布局状态：
 * - leftCollapsed: 左栏简历预览的展开/收起（决策5：默认展开）
 * - rightEdgeVisible: 右侧呼出式快捷栏的显隐（决策3：辅助角色）
 *
 * 收起状态持久化到 localStorage，刷新后恢复。
 *
 * 注：v3 早期基于 docx-preview 的 resumeArrayBuffer / loadResumeDocx 缓存已随
 * 区域框选方案（PNG 预览）移除——预览数据改由 useDocumentPreview 拉取，
 * 区域状态由 useResumeRegions 管理，本 store 只保留布局开关。
 */
export const useWorkspaceStore = defineStore('workspace', () => {
  // —— 左栏状态（决策5：默认展开）——
  const leftCollapsed = ref(
    localStorage.getItem('workspace_left_collapsed') === 'true',
  )

  // —— 历史会话栏状态（v4 简历专区专用，独立于左栏）——
  const historyCollapsed = ref(
    localStorage.getItem('workspace_history_collapsed') === 'true',
  )

  // —— 右侧呼出栏状态（决策3：辅助）——
  const rightEdgeVisible = ref(false)

  // —— 简历专区是否显示 LeftPanel（简历库模式时隐藏，编辑器模式时显示）——
  const showLeftPanelInResume = ref(false)

  // —— Actions ——
  function toggleLeftPanel() {
    leftCollapsed.value = !leftCollapsed.value
    localStorage.setItem('workspace_left_collapsed', String(leftCollapsed.value))
  }

  function setLeftCollapsed(value: boolean) {
    leftCollapsed.value = value
    localStorage.setItem('workspace_left_collapsed', String(value))
  }

  function toggleHistoryPanel() {
    historyCollapsed.value = !historyCollapsed.value
    localStorage.setItem(
      'workspace_history_collapsed',
      String(historyCollapsed.value),
    )
  }

  function setHistoryCollapsed(value: boolean) {
    historyCollapsed.value = value
    localStorage.setItem('workspace_history_collapsed', String(value))
  }

  function showRightEdge() {
    rightEdgeVisible.value = true
  }

  function hideRightEdge() {
    rightEdgeVisible.value = false
  }

  /** 切换用户 / 登出时清理状态 */
  function reset() {
    leftCollapsed.value = false
    historyCollapsed.value = false
    rightEdgeVisible.value = false
    localStorage.removeItem('workspace_left_collapsed')
    localStorage.removeItem('workspace_history_collapsed')
  }

  return {
    leftCollapsed,
    historyCollapsed,
    rightEdgeVisible,
    showLeftPanelInResume,
    toggleLeftPanel,
    setLeftCollapsed,
    toggleHistoryPanel,
    setHistoryCollapsed,
    showRightEdge,
    hideRightEdge,
    reset,
  }
})
