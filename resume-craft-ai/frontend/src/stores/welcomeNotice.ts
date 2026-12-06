import { defineStore } from 'pinia'
import { ref } from 'vue'

const STORAGE_KEY = 'fresume_welcome_notice_dismissed'

/**
 * 全局欢迎弹窗 store —— 用于在用户首次登录 / 注册进入主界面时，弹出「项目阶段说明」通知。
 *
 * 设计要点：
 * 1. "以后都不提醒" 选项通过 localStorage 持久化（per-user 维度不够细化，
 *    但当前是单机一台浏览器一个用户，浏览器级足够；后续如要多账号切换可再细化 key）。
 * 2. 每次调用 openAfterLogin() 时若已 dismiss 则不弹出，避免重复打扰。
 * 3. close() 仅关闭当前弹窗（不写持久化），留给用户主动勾选"不再提醒"再写。
 */
export const useWelcomeNoticeStore = defineStore('welcomeNotice', () => {
  const visible = ref(false)

  // 模块级读盘（store 创建时一次），保证热更新不会反复读 localStorage
  const dismissed = ref(localStorage.getItem(STORAGE_KEY) === '1')

  function openAfterLogin() {
    if (dismissed.value) return
    visible.value = true
  }

  function close() {
    visible.value = false
  }

  /** 用户勾选了"以后都不提醒" —— 关闭弹窗并写入持久化标记 */
  function dismissForever() {
    dismissed.value = true
    visible.value = false
    try {
      localStorage.setItem(STORAGE_KEY, '1')
    } catch {
      // 隐私模式可能写不进去 —— 静默忽略，不影响当前会话
    }
  }

  return { visible, dismissed, openAfterLogin, close, dismissForever }
})