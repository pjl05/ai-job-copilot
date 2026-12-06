<script setup lang="ts">
/**
 * WorkspaceTopBar — v4 工作区顶部导航
 *
 * 结构：[F + FRESUME → 返回信息墙]   [用户▾]
 *
 * v4 决策：
 *   1. 专区导航移除 —— 简历专区 / 投递专区通过信息墙（/wall）卡片进入
 *   2. 品牌图标点击返回信息墙
 *   3. "展开/收起简历预览"由 LeftPanel 内部 / 收起时的浮动按钮负责
 */
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import { useAuthStore } from '@/stores/auth'
import { useLlmConfigStore } from '@/stores/llmConfig'
import { useResumeStore } from '@/stores/resume'
import { toast } from '@/utils/toast'
import LlmSettingsModal from './LlmSettingsModal.vue'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const llmStore = useLlmConfigStore()
const resumeStore = useResumeStore()

// —— 用户信息 ——
const avatarText = computed(() => {
  const email = authStore.user?.email || ''
  return email ? email[0].toUpperCase() : '·'
})
const userEmail = computed(() => authStore.user?.email || '')

// ===== 路由跳转 =====
function goto(target: string) {
  if (route.path !== target) router.push(target)
}

// ===== 用户菜单 =====
const userMenuOpen = ref(false)

// ===== AI 模型设置弹窗 =====
const showLlmModal = ref(false)
function openLlmModal() {
  userMenuOpen.value = false
  showLlmModal.value = true
}
function closeLlmModal() {
  showLlmModal.value = false
}

// ===== 修改密码弹窗 =====
const showPasswordModal = ref(false)
const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const passwordError = ref('')
const savingPassword = ref(false)

function openPasswordModal() {
  userMenuOpen.value = false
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
      await handleLogout()
    }, 800)
  } catch (err: any) {
    passwordError.value = err.response?.data?.message || '修改失败，请检查原密码'
  } finally {
    savingPassword.value = false
  }
}

// ===== 退出登录 =====
async function handleLogout() {
  await authStore.logout()
  resumeStore.reset()
  router.push('/')
}

// ===== 使用手册入口 =====
function openHelp() {
  window.open('/help-guide', '_blank', 'noopener,noreferrer')
}
</script>

<template>
  <header class="ws-topbar">
    <!-- 左侧：品牌图标（点回信息墙） -->
    <div class="ws-tb-left">
      <div class="ws-tb-brand" @click="goto('/wall')" role="button" tabindex="0" title="返回信息墙">
        <span class="ws-tb-brand-mark">F</span>
        <span class="ws-tb-brand-name">FRESUME</span>
      </div>
    </div>

    <!-- 右侧：用户菜单 -->
    <div class="ws-tb-right">
      <!-- 使用手册 icon（替代原右下角 HelpFab） -->
      <button
        class="ws-tb-help"
        type="button"
        title="使用手册"
        aria-label="使用手册"
        @click="openHelp"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="10" />
          <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
          <line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
      </button>
      <div class="ws-tb-user" @click.stop="userMenuOpen = !userMenuOpen">
        <button class="ws-tb-avatar" :title="userEmail">{{ avatarText }}</button>
        <Transition name="ws-dropdown">
          <div v-if="userMenuOpen" class="ws-tb-user-menu" @click.stop>
            <div class="ws-tb-user-head">
              <div class="ws-tb-user-label">当前账号</div>
              <div class="ws-tb-user-email">{{ userEmail || '未登录' }}</div>
            </div>
            <button class="ws-tb-user-item" @click.stop="openLlmModal">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 2v4" />
                <path d="M12 18v4" />
                <path d="M4.93 4.93l2.83 2.83" />
                <path d="M16.24 16.24l2.83 2.83" />
                <path d="M2 12h4" />
                <path d="M18 12h4" />
                <path d="M4.93 19.07l2.83-2.83" />
                <path d="M16.24 7.76l2.83-2.83" />
              </svg>
              <span>AI 模型设置</span>
              <span class="ws-tb-llm-badge" :class="{ 'is-custom': llmStore.isActive }">
                {{ llmStore.isActive ? '自定义' : '平台' }}
              </span>
            </button>
            <button class="ws-tb-user-item" @click.stop="openPasswordModal">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <rect x="3" y="11" width="18" height="11" rx="2" />
                <path d="M7 11V7a5 5 0 0 1 10 0v4" />
              </svg>
              <span>修改密码</span>
            </button>
            <div class="ws-tb-user-divider"></div>
            <button class="ws-tb-user-item danger" @click.stop="handleLogout">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
              <span>退出登录</span>
            </button>
          </div>
        </Transition>
      </div>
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
                <input v-model="oldPassword" type="password" class="input-paper" placeholder="请输入当前密码" autocomplete="current-password" />
              </div>
              <div class="form-group">
                <label class="form-label">新密码</label>
                <input v-model="newPassword" type="password" class="input-paper" placeholder="至少 8 位" autocomplete="new-password" />
              </div>
              <div class="form-group">
                <label class="form-label">确认新密码</label>
                <input v-model="confirmPassword" type="password" class="input-paper" placeholder="再次输入新密码" autocomplete="new-password" />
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

    <!-- AI 模型设置弹窗 -->
    <LlmSettingsModal v-if="showLlmModal" @close="closeLlmModal" />
  </header>
</template>

<style scoped>
.ws-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 20px;
  background: var(--paper);
  border-bottom: 1px solid var(--gray-faint);
  gap: 20px;
  position: relative;
  z-index: 100;
  flex-shrink: 0;
}

/* ===== 左侧 ===== */
.ws-tb-left {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

/* ===== 左侧品牌图标 ===== */
.ws-tb-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  user-select: none;
}
.ws-tb-brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  background: var(--ink);
  color: var(--paper);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 13px;
  border-radius: 4px;
  transform: rotate(-3deg);
  transition: transform 0.2s;
}
.ws-tb-brand:hover .ws-tb-brand-mark {
  transform: rotate(-3deg) scale(1.08);
}
.ws-tb-brand-name {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 18px;
  letter-spacing: 0.02em;
  color: var(--ink);
}

/* ===== 右侧用户区 ===== */
.ws-tb-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.ws-tb-user {
  position: relative;
}
/* 使用手册 icon 按钮（与头像同款圆圈风格）*/
.ws-tb-help {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: transparent;
  color: var(--ink);
  border: 1px solid var(--gray-faint);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: 0.18s;
}
.ws-tb-help svg {
  width: 16px;
  height: 16px;
}
.ws-tb-help:hover {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
}
.ws-tb-avatar {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 13px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  border: none;
  transition: 0.18s;
}
.ws-tb-avatar::after {
  content: '▾';
  margin-left: 3px;
  font-size: 8px;
  opacity: 0.7;
}
.ws-tb-avatar:hover {
  transform: scale(1.06);
  box-shadow: 0 0 0 4px rgba(20, 22, 28, 0.06);
}
.ws-tb-user-menu {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  min-width: 220px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: var(--r-sm);
  padding: 6px;
  box-shadow: 4px 4px 0 var(--ink);
  z-index: 50;
}
.ws-tb-user-head {
  padding: 10px 12px 12px;
  border-bottom: 1px solid var(--gray-faint);
  margin-bottom: 4px;
}
.ws-tb-user-label {
  font-family: var(--font-mono);
  font-size: 9px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 4px;
}
.ws-tb-user-email {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
  font-weight: 600;
  word-break: break-all;
}
.ws-tb-user-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 12px;
  border: none;
  background: transparent;
  border-radius: 3px;
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
  cursor: pointer;
  transition: background 0.14s;
  text-align: left;
}
.ws-tb-user-item:hover {
  background: var(--bg-deep);
}
.ws-tb-user-item.danger {
  color: var(--accent);
}
.ws-tb-user-item.danger:hover {
  background: var(--accent-soft);
}
.ws-tb-user-item svg {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  color: var(--muted);
}
.ws-tb-user-item:hover svg {
  color: var(--ink);
}
.ws-tb-user-item.danger svg {
  color: var(--accent);
}
.ws-tb-llm-badge {
  margin-left: auto;
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid rgba(42, 40, 37, 0.2);
  color: var(--muted);
}
.ws-tb-llm-badge.is-custom {
  color: #0891b2;
  border-color: rgba(8, 145, 178, 0.35);
  background: rgba(8, 145, 178, 0.08);
  font-weight: 600;
}
.ws-tb-user-divider {
  height: 1px;
  background: var(--gray-faint);
  margin: 4px 0;
}

/* ===== 下拉动画 ===== */
.ws-dropdown-enter-active,
.ws-dropdown-leave-active {
  transition: opacity 0.15s, transform 0.15s;
}
.ws-dropdown-enter-from,
.ws-dropdown-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* ===== 修改密码弹窗（复用 v2 样式）===== */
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
  transition: border-color 0.2s, background 0.2s;
  box-sizing: border-box;
}
.input-paper:focus {
  border-color: var(--accent);
  background: #fffaf2;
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

/* ===== 响应式 ===== */
@media (max-width: 768px) {
  .ws-topbar {
    padding: 0 12px;
    gap: 12px;
  }
}
</style>
