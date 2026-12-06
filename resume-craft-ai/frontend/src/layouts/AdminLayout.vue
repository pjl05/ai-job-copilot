<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'

const router = useRouter()
const route = useRoute()

const navItems = [
  { key: 'dashboard', label: '数据概览', icon: 'bar-chart', path: '/admin/dashboard' },
  { key: 'users', label: '用户管理', icon: 'users', path: '/admin/users' },
  { key: 'invite-codes', label: '邀请码管理', icon: 'key', path: '/admin/invite-codes' },
  { key: 'subscription-orders', label: '订阅工单', icon: 'subscription', path: '/admin/subscription-orders' },
  { key: 'feedbacks', label: '反馈管理', icon: 'message-square', path: '/admin/feedbacks' },
  { key: 'resume-templates', label: '简历模板', icon: 'template', path: '/admin/resume-templates' },
  { key: 'announcements', label: '系统公告', icon: 'bell', path: '/admin/announcements' },
  { key: 'autumn-source', label: '秋招信息源', icon: 'briefcase', path: '/admin/autumn-source' },
  { key: 'operation-logs', label: '操作日志', icon: 'file-text', path: '/admin/operation-logs' },
  { key: 'stats', label: '访问统计', icon: 'activity', path: '/admin/stats' },
]

const activeNav = computed(() => {
  const path = route.path
  return navItems.find(item => path.startsWith(item.path))?.key || ''
})

const showChangePasswordModal = ref(false)
const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const passwordError = ref('')

function handleLogout() {
  localStorage.removeItem('admin_token')
  router.push('/admin/login')
}

function openChangePasswordModal() {
  showChangePasswordModal.value = true
  oldPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  passwordError.value = ''
}

function closeChangePasswordModal() {
  showChangePasswordModal.value = false
}

async function changePassword() {
  passwordError.value = ''
  if (!oldPassword.value || !newPassword.value || !confirmPassword.value) {
    passwordError.value = '请填写所有字段'
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    passwordError.value = '两次输入的密码不一致'
    return
  }
  try {
    await adminAxios.put('/admin/password', {
      old_password: oldPassword.value,
      new_password: newPassword.value,
    })
    closeChangePasswordModal()
    toast.success('密码修改成功，请重新登录')
    handleLogout()
  } catch (err: any) {
    passwordError.value = err.response?.data?.message || '修改失败'
  }
}
</script>

<template>
  <div class="admin-layout">
    <aside class="sidebar">
      <div class="sidebar-brand">
        <span class="brand-mark">A</span>
        <span class="brand-name">ADMIN</span>
      </div>
      <nav class="sidebar-nav">
        <button
          v-for="item in navItems"
          :key="item.key"
          class="nav-item"
          :class="{ active: activeNav === item.key }"
          @click="router.push(item.path)"
        >
          <svg :viewBox="item.icon === 'bar-chart' ? '0 0 24 24' : '0 0 24 24'" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <template v-if="item.icon === 'bar-chart'">
              <line x1="18" y1="20" x2="18" y2="10"></line>
              <line x1="12" y1="20" x2="12" y2="4"></line>
              <line x1="6" y1="20" x2="6" y2="16"></line>
            </template>
            <template v-else-if="item.icon === 'users'">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path>
              <circle cx="9" cy="7" r="4"></circle>
              <path d="M23 21v-2a4 4 0 0 0-3-3.87"></path>
              <path d="M16 3.13a4 4 0 0 1 0 7.75"></path>
            </template>
            <template v-else-if="item.icon === 'key'">
              <path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1 7.78 0l-.54.53"></path>
              <path d="m12.5 7.5 4.5 4.5"></path>
            </template>
            <template v-else-if="item.icon === 'subscription'">
              <rect x="2" y="5" width="20" height="14" rx="2"></rect>
              <line x1="2" y1="10" x2="22" y2="10"></line>
            </template>
            <template v-else-if="item.icon === 'bell'">
              <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"></path>
              <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"></path>
            </template>
            <template v-else-if="item.icon === 'briefcase'">
              <rect x="2" y="7" width="20" height="14" rx="2" ry="2"></rect>
              <path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"></path>
            </template>
            <template v-else-if="item.icon === 'file-text'">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <polyline points="14 2 14 8 20 8"></polyline>
              <line x1="16" y1="13" x2="8" y2="13"></line>
              <line x1="16" y1="17" x2="8" y2="17"></line>
              <polyline points="10 9 9 9 8 9"></polyline>
            </template>
            <template v-else-if="item.icon === 'activity'">
              <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline>
            </template>
            <template v-else-if="item.icon === 'message-square'">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
            </template>
            <template v-else-if="item.icon === 'template'">
              <rect x="4" y="3" width="16" height="18" rx="2"></rect>
              <line x1="8" y1="8" x2="16" y2="8"></line>
              <line x1="8" y1="12" x2="16" y2="12"></line>
              <line x1="8" y1="16" x2="13" y2="16"></line>
            </template>
          </svg>
          <span>{{ item.label }}</span>
        </button>
      </nav>
      <div class="sidebar-footer">
        <button class="change-password-btn" @click="openChangePasswordModal">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect>
            <path d="M7 11V7a5 5 0 0 1 10 0v4"></path>
          </svg>
          <span>修改密码</span>
        </button>
        <button class="logout-btn" @click="handleLogout">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path>
            <polyline points="16 17 21 12 16 7"></polyline>
            <line x1="21" y1="12" x2="9" y2="12"></line>
          </svg>
          <span>退出登录</span>
        </button>
      </div>
    </aside>
    <main class="main-content">
      <RouterView />
    </main>

    <Teleport to="body">
      <div v-if="showChangePasswordModal" class="modal-mask" @click="closeChangePasswordModal">
        <div class="modal" @click.stop>
          <div class="modal-header">
            <h3>修改密码</h3>
            <button class="modal-close" @click="closeChangePasswordModal">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <line x1="18" y1="6" x2="6" y2="18"></line>
                <line x1="6" y1="6" x2="18" y2="18"></line>
              </svg>
            </button>
          </div>
          <div class="modal-body">
            <div class="form-group">
              <label class="form-label">原密码</label>
              <input
                v-model="oldPassword"
                type="password"
                class="input-paper"
                placeholder="请输入原密码"
              />
            </div>
            <div class="form-group">
              <label class="form-label">新密码</label>
              <input
                v-model="newPassword"
                type="password"
                class="input-paper"
                placeholder="请输入新密码"
              />
            </div>
            <div class="form-group">
              <label class="form-label">确认密码</label>
              <input
                v-model="confirmPassword"
                type="password"
                class="input-paper"
                placeholder="请再次输入新密码"
              />
            </div>
            <div v-if="passwordError" class="error-message">{{ passwordError }}</div>
          </div>
          <div class="modal-footer">
            <button class="modal-btn cancel" @click="closeChangePasswordModal">取消</button>
            <button class="modal-btn confirm" @click="changePassword">确认修改</button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.admin-layout {
  display: flex;
  min-height: 100vh;
  background: var(--bg);
}

.sidebar {
  width: 240px;
  background: var(--ink-card);
  border-right: 1px solid var(--ink);
  display: flex;
  flex-direction: column;
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 24px;
  border-bottom: 1px solid var(--ink-card-soft);
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  background: var(--accent);
  color: var(--bg);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 14px;
  border-radius: 4px;
}

.brand-name {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 20px;
  letter-spacing: -0.02em;
  color: #fff;
}

.sidebar-nav {
  flex: 1;
  padding: 16px 8px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  width: 100%;
  border: none;
  background: transparent;
  color: #B8B8B8;
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border-radius: 6px;
  transition: all 0.2s;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}

.nav-item.active {
  background: var(--accent);
  color: #fff;
}

.nav-item svg {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}

.sidebar-footer {
  padding: 16px 8px;
  border-top: 1px solid var(--ink-card-soft);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.change-password-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  width: 100%;
  border: none;
  background: transparent;
  color: #B8B8B8;
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border-radius: 6px;
  transition: all 0.2s;
}

.change-password-btn:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}

.change-password-btn svg {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}

.logout-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  width: 100%;
  border: none;
  background: transparent;
  color: #B8B8B8;
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border-radius: 6px;
  transition: all 0.2s;
}

.logout-btn:hover {
  background: rgba(230, 74, 31, 0.15);
  color: var(--accent);
}

.logout-btn svg {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}

.main-content {
  flex: 1;
  margin-left: 240px;
  padding: 32px;
}

.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  z-index: 200;
  display: flex;
  align-items: center;
  justify-content: center;
}

.modal {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  width: 100%;
  max-width: 420px;
  padding: 24px;
  box-shadow: 14px 14px 0 var(--ink);
}

.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.modal-header h3 {
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
}

.modal-close {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
}

.modal-close:hover {
  background: var(--ink);
  color: var(--bg);
}

.modal-close svg {
  width: 16px;
  height: 16px;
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
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 8px;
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
  background: #FFFAF2;
}

.input-paper::placeholder {
  color: var(--muted);
}

.error-message {
  color: var(--accent);
  font-size: 13px;
  font-family: var(--font-mono);
  margin-bottom: 8px;
}

.modal-footer {
  display: flex;
  gap: 12px;
}

.modal-btn {
  flex: 1;
  padding: 12px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  cursor: pointer;
  transition: all 0.2s;
}

.modal-btn.cancel {
  background: transparent;
  color: var(--ink);
}

.modal-btn.cancel:hover {
  background: var(--line);
}

.modal-btn.confirm {
  background: var(--ink);
  color: var(--bg);
}

.modal-btn.confirm:hover {
  background: var(--accent);
  border-color: var(--accent);
}
</style>
