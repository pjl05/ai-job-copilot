<script setup lang="ts">
/**
 * TopBar · 共享顶栏（V2 精简版）
 * --------------------------------------------------------------
 * V2 改动：
 *   1. 删除「帮助」「关于」两个 icon
 *   2. 把 SubNav 合并进来：在品牌右侧平铺 3 个顶级入口（纯文本 tab，当前页用 accent 下划线）
 *   3. 删掉副标题「简历·拆解·驾驶舱」
 *   4. 头像下拉菜单保持不变：邮箱 / 修改密码 / 退出登录
 */
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import { useAuthStore } from '../stores/auth'
import { toast } from '@/utils/toast'

interface Props {
  /** 是否展示账号区（头像 + icon）。false 用于未登录访客页 */
  showAccount?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  showAccount: true,
})

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

// 头像首字母
const avatarText = computed(() => {
  const email = auth.user?.email || ''
  if (!email) return '·'
  return email[0].toUpperCase()
})

const userEmail = computed(() => auth.user?.email || '')

// ===== 顶级 tab =====

type NavKey = 'dash' | 'company' | 'autumn'

const navItems: { key: NavKey; label: string; target: string }[] = [
  { key: 'dash', label: '驾驶舱', target: '/dashboard' },
  { key: 'company', label: '大厂招聘', target: '/company-jobs' },
  { key: 'autumn', label: '秋招信息源', target: '/autumn-source' },
]

const activeNav = computed<NavKey | null>(() => {
  const path = route.path
  if (path === '/dashboard') return 'dash'
  if (path.startsWith('/autumn-source')) return 'autumn'
  if (path.startsWith('/company-jobs')) return 'company'
  return null
})

function navigateTo(target: string) {
  router.push(target)
}

// ===== 修改密码弹窗 =====

const showPasswordModal = ref(false)
const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const passwordError = ref('')
const savingPassword = ref(false)

function openPasswordModal() {
  showPasswordModal.value = true
  oldPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  passwordError.value = ''
}

function closePasswordModal() {
  showPasswordModal.value = false
}

async function submitPassword() {
  passwordError.value = ''
  if (!oldPassword.value || !newPassword.value || !confirmPassword.value) {
    passwordError.value = '请填写所有字段'
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    passwordError.value = '两次输入的密码不一致'
    return
  }
  if (newPassword.value.length < 8) {
    passwordError.value = '新密码长度至少需要 8 位'
    return
  }
  if (oldPassword.value === newPassword.value) {
    passwordError.value = '新密码不能与原密码相同'
    return
  }
  savingPassword.value = true
  try {
    await axios.put('/api/v1/auth/password', {
      old_password: oldPassword.value,
      new_password: newPassword.value,
    })
    closePasswordModal()
    toast.success('密码修改成功，请重新登录')
    setTimeout(async () => {
      await auth.logout()
      router.push('/login')
    }, 800)
  } catch (err: any) {
    passwordError.value = err.response?.data?.message || '修改失败，请检查原密码'
  } finally {
    savingPassword.value = false
  }
}

async function handleLogout() {
  await auth.logout()
  router.push('/')
}
</script>

<template>
  <header class="topbar">
    <!-- 左侧：品牌 + 顶级 tab -->
    <div class="topbar-left">
      <div class="brand" @click="navigateTo('/dashboard')" role="button" tabindex="0">
        <span class="brand-mark">F</span>
        <span class="brand-name">FRESUME</span>
      </div>

      <nav class="nav" aria-label="顶级导航">
        <button
          v-for="item in navItems"
          :key="item.key"
          class="nav-tab"
          :class="{ active: activeNav === item.key }"
          :aria-current="activeNav === item.key ? 'page' : undefined"
          type="button"
          @click="navigateTo(item.target)"
        >
          {{ item.label }}
        </button>
      </nav>
    </div>

    <!-- 右侧：账号区 -->
    <div v-if="showAccount" class="topbar-right">
      <!-- 通知 icon -->
      <button class="icon-btn" title="通知" aria-label="通知">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
          <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
        </svg>
        <span class="badge" aria-hidden="true"></span>
      </button>

      <!-- 头像 + 下拉 -->
      <div class="dropdown">
        <button class="avatar" :title="userEmail" aria-label="账号菜单">{{ avatarText }}</button>
        <div class="dropdown-menu" role="menu">
          <div class="dropdown-head">
            <div class="label">当前账号</div>
            <div class="email">{{ userEmail || '未登录' }}</div>
          </div>

          <div class="dropdown-item" role="menuitem" @click="openPasswordModal">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="11" width="18" height="11" rx="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
            <span>修改密码</span>
          </div>

          <div class="dropdown-divider"></div>

          <div class="dropdown-item danger" role="menuitem" @click="handleLogout">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
              <polyline points="16 17 21 12 16 7" />
              <line x1="21" y1="12" x2="9" y2="12" />
            </svg>
            <span>退出登录</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 未登录态：右侧只展示「登录」按钮 -->
    <div v-else class="topbar-right">
      <button class="btn-ghost" @click="router.push('/login')">
        登录 <span class="arrow">→</span>
      </button>
    </div>

    <!-- 修改密码弹窗 -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="showPasswordModal" class="modal-mask" @click.self="closePasswordModal">
          <div class="modal">
            <div class="modal-head">
              <h3 class="modal-title font-display">修改密码</h3>
              <button class="modal-close" aria-label="关闭" @click="closePasswordModal">✕</button>
            </div>
            <div class="modal-body">
              <div class="form-group">
                <label class="form-label">原密码</label>
                <input
                  v-model="oldPassword"
                  type="password"
                  class="input-paper"
                  placeholder="请输入当前密码"
                  autocomplete="current-password"
                />
              </div>
              <div class="form-group">
                <label class="form-label">新密码</label>
                <input
                  v-model="newPassword"
                  type="password"
                  class="input-paper"
                  placeholder="至少 6 位"
                  autocomplete="new-password"
                />
              </div>
              <div class="form-group">
                <label class="form-label">确认新密码</label>
                <input
                  v-model="confirmPassword"
                  type="password"
                  class="input-paper"
                  placeholder="再次输入新密码"
                  autocomplete="new-password"
                />
              </div>
              <div v-if="passwordError" class="error-message">{{ passwordError }}</div>
            </div>
            <div class="modal-foot">
              <button class="btn btn-ghost-line" @click="closePasswordModal">取消</button>
              <button class="btn btn-primary" :disabled="savingPassword" @click="submitPassword">
                {{ savingPassword ? '保存中...' : '确认修改' }} <span v-if="!savingPassword" class="arrow">→</span>
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </header>
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 22px 0;
  border-bottom: 1px solid var(--line);
  gap: 24px;
  flex-wrap: wrap;
}

/* ===== 左侧：品牌 + 顶级 tab ===== */
.topbar-left {
  display: flex;
  align-items: center;
  gap: 28px;
  flex-wrap: wrap;
}

.brand {
  display: flex;
  align-items: baseline;
  gap: 12px;
  cursor: pointer;
  user-select: none;
}
.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  background: var(--ink);
  color: var(--bg);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 14px;
  border-radius: 4px;
  transform: rotate(-3deg);
  transition: transform 0.2s;
}
.brand:hover .brand-mark {
  transform: rotate(-3deg) scale(1.08);
}
.brand-name {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 24px;
  letter-spacing: -0.02em;
  color: var(--ink);
}

/* ===== 顶级 tab（纯文本 + 下划线） ===== */
.nav {
  display: flex;
  align-items: center;
  gap: 6px;
}
.nav-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  padding: 6px 4px;
  background: transparent;
  border: none;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  font-weight: 700;
  color: var(--muted);
  cursor: pointer;
  transition: color 0.18s;
}
.nav-tab:hover {
  color: var(--ink);
}
.nav-tab::after {
  content: "";
  position: absolute;
  left: 4px;
  right: 4px;
  bottom: -2px;
  height: 2px;
  background: transparent;
  transition: background 0.18s;
}
.nav-tab.active {
  color: var(--ink);
}
.nav-tab.active::after {
  background: var(--accent);
}

/* ===== 右侧：账号区 ===== */
.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

/* ===== icon btn ===== */
.icon-btn {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: 0.18s;
  position: relative;
}
.icon-btn:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.icon-btn svg {
  width: 16px;
  height: 16px;
}
.icon-btn .badge {
  position: absolute;
  top: 5px;
  right: 5px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
}

/* ===== avatar ===== */
.avatar {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--bg);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  border: none;
  transition: 0.18s;
  letter-spacing: 0;
}
.avatar::after {
  content: "▾";
  margin-left: 4px;
  font-size: 9px;
  opacity: 0.7;
}
.avatar:hover {
  transform: scale(1.06);
  box-shadow: 0 0 0 4px rgba(20, 22, 28, 0.06);
}

/* ===== dropdown ===== */
.dropdown {
  position: relative;
  display: inline-block;
}
.dropdown-menu {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  min-width: 240px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 4px;
  padding: 8px;
  box-shadow: 6px 6px 0 var(--ink);
  opacity: 0;
  visibility: hidden;
  transform: translateY(-6px);
  transition: 0.18s;
  z-index: 50;
}
.dropdown:hover .dropdown-menu,
.dropdown:focus-within .dropdown-menu {
  opacity: 1;
  visibility: visible;
  transform: translateY(0);
}
.dropdown-head {
  padding: 10px 12px 12px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 6px;
}
.dropdown-head .label {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 4px;
}
.dropdown-head .email {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
  font-weight: 600;
  word-break: break-all;
}
.dropdown-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 3px;
  font-size: 14px;
  color: var(--ink);
  cursor: pointer;
  transition: 0.14s;
}
.dropdown-item:hover {
  background: var(--bg-deep);
}
.dropdown-item .soon {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.18em;
  color: var(--muted);
  border: 1px solid var(--line);
  padding: 2px 6px;
  border-radius: 3px;
}
.dropdown-item.danger {
  color: var(--accent);
}
.dropdown-item.danger:hover {
  background: rgba(230, 74, 31, 0.08);
}
.dropdown-divider {
  height: 1px;
  background: var(--line);
  margin: 6px 0;
}
.dropdown-item svg {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  color: var(--muted);
}
.dropdown-item:hover svg {
  color: var(--ink);
}
.dropdown-item.danger svg {
  color: var(--accent);
}

/* ===== 访客态：登录按钮 ===== */
.btn-ghost {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  font-weight: 700;
  padding: 8px 14px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
  transition: 0.18s;
}
.btn-ghost:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.btn-ghost .arrow {
  font-family: var(--font-display);
  font-size: 14px;
}

/* ===== 修改密码弹窗 ===== */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, 0.6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.modal {
  width: 100%;
  max-width: 440px;
  padding: 28px 28px 24px;
  background: var(--bg);
  border: 1px solid var(--ink);
  box-shadow: 8px 8px 0 var(--ink);
}
.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}
.modal-title {
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: 0;
}
.modal-close {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
  font-size: 14px;
  font-family: var(--font-mono);
  transition: 0.18s;
}
.modal-close:hover {
  background: var(--ink);
  color: var(--bg);
}
.modal-body {
  margin-bottom: 20px;
}
.form-group {
  margin-bottom: 16px;
}
.form-label {
  display: block;
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 8px;
  font-weight: 700;
}
.input-paper {
  width: 100%;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 12px 14px;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 14px;
  outline: none;
  transition: border-color .2s, background .2s;
  box-sizing: border-box;
}
.input-paper:focus {
  border-color: var(--accent);
  background: #FFFAF2;
}
.input-paper::placeholder {
  color: var(--muted);
}
.error-message {
  color: var(--accent);
  font-family: var(--font-mono);
  font-size: 12px;
  margin-top: 4px;
}
.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.modal-foot .btn {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  font-weight: 700;
  padding: 8px 16px;
  border-radius: 999px;
  border: 1px solid var(--ink);
  cursor: pointer;
  transition: 0.18s;
}
.modal-foot .btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.modal-foot .btn-ghost-line {
  background: var(--bg);
  color: var(--ink);
}
.modal-foot .btn-ghost-line:hover {
  background: var(--line);
}
.modal-foot .btn-primary {
  background: var(--ink);
  color: var(--bg);
}
.modal-foot .btn-primary:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
}
.modal-foot .arrow {
  font-family: var(--font-display);
  font-size: 14px;
  margin-left: 2px;
}

.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.2s;
}
.modal-enter-active .modal,
.modal-leave-active .modal {
  transition: transform 0.22s cubic-bezier(0.2, 0.7, 0.2, 1), opacity 0.22s;
}
.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}
.modal-enter-from .modal,
.modal-leave-to .modal {
  transform: translateY(10px) scale(0.98);
  opacity: 0;
}
</style>