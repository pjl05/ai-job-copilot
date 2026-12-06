import { defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'

export type TrialCode = 'trial_quota_exceeded' | 'trial_modify_blocked'

/**
 * 体验模式额度超限提示弹窗 — 全局唯一实例。
 *
 * 由 axios response 拦截器和 streamSSE 的 onError 共同触发：
 * 后端返回 ``code === 'trial_quota_exceeded'`` 或 ``'trial_modify_blocked'``
 * 时调用 ``trigger(code, message)``，全局弹窗即可显示。
 *
 * 2026-09-03：
 *   - 所有新注册用户默认 is_trial=True，体验额度用完就触发本弹窗
 *   - trial 用户额度：上传 1 / 生成 1 / 分析 2 / 匹配 0（0 表示直接禁止）
 *   - 按钮文案按 used_trial 区分：
 *       - false（未用过 trial 档）：「前往获取更多额度」+ trial 档仍可购买
 *       - true（已用过 trial 档）：「升级正式套餐」+ trial 档已对该用户隐藏
 */
const TRIAL_TITLE_TEXT = '体验模式额度已到'
const TRIAL_MODIFY_TITLE_TEXT = '体验模式受限'

export const useTrialQuotaStore = defineStore('trialQuota', () => {
  const visible = ref(false)
  const code = ref<TrialCode | ''>('')
  const title = ref('')
  const message = ref('')
  const usedTrial = ref(false)

  function trigger(c: string, msg: string) {
    if (c !== 'trial_quota_exceeded' && c !== 'trial_modify_blocked') return
    code.value = c
    title.value = c === 'trial_modify_blocked' ? TRIAL_MODIFY_TITLE_TEXT : TRIAL_TITLE_TEXT
    message.value = msg
    visible.value = true
    // 异步拉套餐元数据，标记是否已用 trial 档（用于按钮文案分支）
    void refreshUsedTrial()
  }

  async function refreshUsedTrial() {
    try {
      const { useAuthStore } = await import('@/stores/auth')
      const auth = useAuthStore()
      const email = auth.user?.email?.trim()
      if (!email) {
        usedTrial.value = false
        return
      }
      const res = await axios.get('/api/v1/subscription/plans', {
        params: { email },
        timeout: 8000,
      })
      usedTrial.value = !!res.data?.used_trial
    } catch {
      usedTrial.value = false
    }
  }

  function close() {
    visible.value = false
  }

  return { visible, code, title, message, usedTrial, trigger, close }
})