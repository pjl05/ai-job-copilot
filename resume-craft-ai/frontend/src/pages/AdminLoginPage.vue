<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import axios from 'axios'

const router = useRouter()
const API_BASE = '/api/v1'

const email = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

async function handleLogin() {
  error.value = ''
  if (!email.value || !password.value) {
    error.value = '请填写邮箱和密码'
    return
  }
  loading.value = true
  try {
    const res = await axios.post(`${API_BASE}/admin/login`, { email: email.value, password: password.value })
    localStorage.setItem('admin_token', res.data.access_token)
    axios.defaults.headers.common['Authorization'] = `Bearer ${res.data.access_token}`
    router.push('/admin/dashboard')
  } catch (err: any) {
    error.value = err.response?.data?.message || '登录失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="admin-login">
    <div class="login-card">
      <div class="brand">
        <span class="brand-mark">A</span>
        <span class="brand-name">ADMIN</span>
      </div>
      <h1 class="title">后台管理登录</h1>
      <p class="subtitle">请输入管理员账号密码</p>

      <form @submit.prevent="handleLogin">
        <div class="form-group">
          <label class="form-label">邮箱</label>
          <input
            v-model="email"
            type="email"
            class="input-paper"
            placeholder="admin@example.com"
          />
        </div>
        <div class="form-group">
          <label class="form-label">密码</label>
          <input
            v-model="password"
            type="password"
            class="input-paper"
            placeholder="********"
          />
        </div>
        <div v-if="error" class="error-message">{{ error }}</div>
        <button type="submit" class="btn btn-primary" :disabled="loading">
          <span v-if="loading" class="loading-spinner"></span>
          {{ loading ? '登录中...' : '登录' }}
        </button>
      </form>
    </div>
  </div>
</template>

<style scoped>
.admin-login {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--bg);
}

.login-card {
  width: 100%;
  max-width: 420px;
  padding: 48px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 14px 14px 0 var(--ink);
}

.brand {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 24px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  background: var(--accent);
  color: var(--bg);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 16px;
  border-radius: 4px;
  transform: rotate(-3deg);
}

.brand-name {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 28px;
  letter-spacing: -0.02em;
  color: var(--ink);
}

.title {
  font-family: var(--font-display);
  font-size: 32px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: 0 0 8px;
}

.subtitle {
  font-size: 14px;
  color: var(--muted);
  margin: 0 0 32px;
}

.form-group {
  margin-bottom: 20px;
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
  padding: 14px 16px;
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

.input-paper::placeholder { color: var(--muted); }

.error-message {
  color: var(--accent);
  font-size: 13px;
  margin-bottom: 16px;
  font-family: var(--font-mono);
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 14px 22px;
  font-family: var(--font-body);
  font-size: 13px;
  letter-spacing: 0.06em;
  font-weight: 500;
  border-radius: 999px;
  cursor: pointer;
  border: 1px solid var(--ink);
  transition: all .25s ease;
  background: transparent;
  color: var(--ink);
  width: 100%;
}

.btn:hover:not(:disabled) { background: var(--ink); color: var(--bg); }

.btn-primary {
  background: var(--ink);
  color: var(--bg);
  font-family: var(--font-body);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.08em;
  padding: 16px 28px;
}

.btn-primary:hover:not(:disabled) { background: var(--accent); border-color: var(--accent); transform: translateY(-2px); }

.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.loading-spinner {
  width: 18px;
  height: 18px;
  border: 2px solid rgba(255, 255, 255, 0.3);
  border-top-color: #fff;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}
</style>