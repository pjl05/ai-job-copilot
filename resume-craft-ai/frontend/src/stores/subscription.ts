import { defineStore } from 'pinia'
import { ref } from 'vue'

/**
 * 订阅服务弹窗 — 全局唯一实例。
 *
 * 把原本散落在 WallUserMenu 等组件里的 SubscriptionModal 控制逻辑
 * 统一到 Pinia store，方便 trial 配额超限等场景从任意位置触发：
 *
 *   const sub = useSubscriptionStore()
 *   sub.open()
 *
 * 挂载由 App.vue 完成（与 Toast 同级，全局可见）。
 */
export const useSubscriptionStore = defineStore('subscription', () => {
  const visible = ref(false)

  function open() {
    visible.value = true
  }
  function close() {
    visible.value = false
  }

  return { visible, open, close }
})