import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem('token'))
  const user = ref<{
    id: string
    email: string
    is_demo: boolean
    is_trial: boolean
    must_complete_profile: boolean
    plan?: string
    plan_expires?: string | null
    plan_activated_at?: string | null
  } | null>(
    JSON.parse(localStorage.getItem('user') || 'null'),
  )

  const isLoggedIn = computed(() => !!token.value)
  const isDemo = computed(() => user.value?.is_demo || false)
  // 2026-08-24：体验模式（邀请码注册）用户受核心功能额度限制。
  const isTrial = computed(() => user.value?.is_trial || false)
  // 2026-08-04：后端 User.must_complete_profile 同步到前端。
  // 2026-09：路由守卫已去掉强制跳转（5 步必填改为简历自动填 + 中心气泡提示），
  // 字段保留供外部使用（如未来重新启用或其他组件读取）。
  const mustCompleteProfile = computed(() => user.value?.must_complete_profile ?? false)
  // 2026-09-04：当前订阅档位（free / trial / 9 / 19 / 99）。
  const currentPlan = computed<string>(() => user.value?.plan || 'free')
  // 2026-09-04：档位中文标签，用于头像菜单展示。
  const currentPlanLabel = computed<string>(() => {
    const p = currentPlan.value
    if (p === '99') return '永久档'
    if (p === '19') return '标准月卡'
    if (p === '9') return '体验周卡'
    if (p === 'trial') return '当天体验'
    return '免费档'
  })
  // 2026-09-04：距离档位过期剩余天数；99 永久档返回 null（前端展示"永久"）。
  const planRemainingDays = computed<number | null>(() => {
    const exp = user.value?.plan_expires
    if (!exp) {
      // 99 永久档：plan_expires 为 NULL
      if (currentPlan.value === '99') return null
      // trial 档但 plan_expires 未设置（理论上不会发生，防御性返回 0）
      return 0
    }
    const target = new Date(exp).getTime()
    if (Number.isNaN(target)) return 0
    const diffMs = target - Date.now()
    if (diffMs <= 0) return 0
    return Math.ceil(diffMs / (1000 * 60 * 60 * 24))
  })

  function setAuth(
    newToken: string,
    newUser: {
      id: string
      email: string
      is_demo: boolean
      is_trial: boolean
      must_complete_profile: boolean
      plan?: string
      plan_expires?: string | null
      plan_activated_at?: string | null
    },
  ) {
    token.value = newToken
    user.value = newUser
    localStorage.setItem('token', newToken)
    localStorage.setItem('user', JSON.stringify(newUser))
    axios.defaults.headers.common['Authorization'] = `Bearer ${newToken}`
  }

  function clearAuth() {
    token.value = null
    user.value = null
    localStorage.removeItem('token')
    localStorage.removeItem('user')
    delete axios.defaults.headers.common['Authorization']
  }

  async function login(email: string, password: string) {
    const res = await axios.post(`${API_BASE}/auth/login`, { email, password })
    setAuth(res.data.token.access_token, {
      id: res.data.user.id,
      email: res.data.user.email,
      is_demo: res.data.user.is_demo || false,
      is_trial: res.data.user.is_trial || false,
      must_complete_profile: res.data.user.must_complete_profile ?? true,
      plan: res.data.user.plan || 'free',
      plan_expires: res.data.user.plan_expires ?? null,
      plan_activated_at: res.data.user.plan_activated_at ?? null,
    })
  }

  async function register(email: string, password: string, inviteCode: string) {
    const res = await axios.post(`${API_BASE}/auth/register`, {
      email,
      password,
      invite_code: inviteCode,
    })
    setAuth(res.data.token.access_token, {
      id: res.data.user.id,
      email: res.data.user.email,
      is_demo: res.data.user.is_demo || false,
      is_trial: res.data.user.is_trial || false,
      must_complete_profile: res.data.user.must_complete_profile ?? true,
      plan: res.data.user.plan || 'free',
      plan_expires: res.data.user.plan_expires ?? null,
      plan_activated_at: res.data.user.plan_activated_at ?? null,
    })
  }

  /**
   * 从后端拉取当前登录用户最新信息（GET /auth/me）并同步到 store + localStorage。
   * 用于订阅开通成功后立即刷新「当前订阅」展示，无需重新登录。
   */
  async function refreshUser() {
    if (!token.value) return
    const res = await axios.get(`${API_BASE}/auth/me`)
    user.value = {
      id: res.data.id,
      email: res.data.email,
      is_demo: res.data.is_demo || false,
      is_trial: res.data.is_trial || false,
      must_complete_profile: res.data.must_complete_profile ?? true,
      plan: res.data.plan || 'free',
      plan_expires: res.data.plan_expires ?? null,
      plan_activated_at: res.data.plan_activated_at ?? null,
    }
    localStorage.setItem('user', JSON.stringify(user.value))
  }

  async function logout() {
    clearAuth()
  }

  /**
   * 更新 must_complete_profile 标志（必填信息完成后调用）。
   * 同步到 localStorage，使路由守卫立即放行 —— 无需重新登录。
   */
  function setMustCompleteProfile(value: boolean) {
    if (user.value) {
      user.value = { ...user.value, must_complete_profile: value }
      localStorage.setItem('user', JSON.stringify(user.value))
    }
  }

  async function adminLogin(email: string, password: string) {
    const res = await axios.post(`${API_BASE}/admin/login`, { email, password })
    localStorage.setItem('admin_token', res.data.access_token)
    axios.defaults.headers.common['Authorization'] = `Bearer ${res.data.access_token}`
  }

  function adminLogout() {
    localStorage.removeItem('admin_token')
    const regularToken = localStorage.getItem('token')
    if (regularToken) {
      axios.defaults.headers.common['Authorization'] = `Bearer ${regularToken}`
    } else {
      delete axios.defaults.headers.common['Authorization']
    }
  }

  // Restore axios header on store creation
  const storedToken = localStorage.getItem('admin_token') || localStorage.getItem('token')
  if (storedToken) {
    axios.defaults.headers.common['Authorization'] = `Bearer ${storedToken}`
  }

  return {
    token, user, isLoggedIn, isDemo, isTrial, mustCompleteProfile,
    currentPlan, currentPlanLabel, planRemainingDays,
    login, register, logout, adminLogin, adminLogout, clearAuth, setMustCompleteProfile, refreshUser,
  }
})

/**
 * 2026-09-08：忘记密码（无邮箱/短信通道，本地临时验证码方案）。
 *
 * 三步流程：
 *   1) requestForgotPasswordCode(email)            → 后端生成 6 位验证码存 Redis（5 分钟）
 *   2) verifyForgotPasswordCode(email, code)       → 校验通过后下发 reset_token（5 分钟 JWT）
 *   3) resetPasswordWithToken(reset_token, newPwd)  → 用 reset_token 写入新密码
 *
 * 注意：reset_token 不能存到 store 或 localStorage 里——它是一次性短期凭证，
 * 用完即弃。如果页面刷新，verify 步骤必须重做（重新输入验证码）。
 * 这里把它放在闭包外的 module-scope 里，不写 localStorage，避免泄漏。
 */
let _resetToken: string | null = null

export function getPendingResetToken(): string | null {
  return _resetToken
}

export function clearPendingResetToken(): void {
  _resetToken = null
}

export async function requestForgotPasswordCode(
  email: string,
): Promise<{ expires_in: number; cooldown: number; code: string }> {
  const res = await axios.post(`${API_BASE}/auth/forgot-password/request`, { email })
  return {
    expires_in: res.data.expires_in,
    cooldown: res.data.cooldown,
    code: res.data.code ?? '',
  }
}

export async function verifyForgotPasswordCode(
  email: string,
  code: string,
): Promise<{ reset_token: string; expires_in: number }> {
  const res = await axios.post(`${API_BASE}/auth/forgot-password/verify`, { email, code })
  // 仅在内存中持有，不写 localStorage（防泄漏 / 防跨页面重用）
  _resetToken = res.data.reset_token
  return { reset_token: res.data.reset_token, expires_in: res.data.expires_in }
}

export async function resetPasswordWithToken(
  resetToken: string,
  newPassword: string,
): Promise<void> {
  await axios.post(`${API_BASE}/auth/forgot-password/reset`, {
    reset_token: resetToken,
    new_password: newPassword,
  })
  // 重置成功后清空内存中的 token
  _resetToken = null
}
