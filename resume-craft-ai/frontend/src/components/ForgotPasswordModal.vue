<script setup lang="ts">
/**
 * ForgotPasswordModal — 忘记密码弹窗（2026-09-08 临时验证码方案）
 *
 * 流程：
 *   Step 1「申请」：输入邮箱 → 调 /auth/forgot-password/request → 后端生成 6 位验证码。
 *     当前没有邮箱/短信通道，所以验证码**直接显示在弹窗里**给用户，
 *     并提示"5 分钟内有效，请尽快输入并完成重置"。
 *   Step 2「校验」：用户在弹窗里输入拿到的 6 位验证码 → 调 /auth/forgot-password/verify
 *     → 拿到 reset_token（5 分钟 JWT），自动进入 Step 3。
 *   Step 3「重置」：输入新密码（≥8 位）、确认密码 → 调 /auth/forgot-password/reset
 *     → 后端写入新密码，弹窗提示"请用新密码登录"并自动关闭回到登录页。
 *
 * 暴露事件：
 *   - close：用户主动关闭（点 X / 点遮罩 / 完成重置后）
 *   - done：密码重置成功
 */
import { ref, computed, onBeforeUnmount, watch } from 'vue'
import {
  requestForgotPasswordCode,
  verifyForgotPasswordCode,
  resetPasswordWithToken,
} from '@/stores/auth'

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'done'): void
}>()

// === 步骤状态机 ===
// 2026-09-08：新增 'noAccount' —— 邮箱不存在时进入此分支，
// 避免后续步骤在「没有合法验证码」的状态下还能继续走下去。
type Step = 'request' | 'noAccount' | 'showCode' | 'verify' | 'reset' | 'success'
const step = ref<Step>('request')

const email = ref('')
const code = ref('')              // 用户在 Step 2 输入的 6 位验证码
const newPassword = ref('')
const confirmPassword = ref('')

// === 验证码展示（Step 1 → Step 2 过渡）===
const issuedCode = ref('')         // 服务端生成、本弹窗显示给用户的 6 位
const codeExpiresIn = ref(300)     // 验证码剩余秒数（前端独立倒计时）
const cooldown = ref(0)            // 重发冷却剩余秒数
const cooldownTimer = ref<number | null>(null)
const codeCountdownTimer = ref<number | null>(null)

const error = ref('')
const loading = ref(false)

const codeCountdownText = computed(() => {
  const s = Math.max(codeExpiresIn.value, 0)
  const m = Math.floor(s / 60)
  const ss = s % 60
  return `${m}:${ss.toString().padStart(2, '0')}`
})

const cooldownText = computed(() => `${cooldown.value}s 后可重新获取`)

// === 倒计时驱动 ===
function startCodeCountdown(seconds: number) {
  codeExpiresIn.value = seconds
  if (codeCountdownTimer.value) window.clearInterval(codeCountdownTimer.value)
  codeCountdownTimer.value = window.setInterval(() => {
    if (codeExpiresIn.value > 0) {
      codeExpiresIn.value -= 1
    } else {
      if (codeCountdownTimer.value) {
        window.clearInterval(codeCountdownTimer.value)
        codeCountdownTimer.value = null
      }
    }
  }, 1000)
}

function startCooldown(seconds: number) {
  cooldown.value = seconds
  if (cooldownTimer.value) window.clearInterval(cooldownTimer.value)
  cooldownTimer.value = window.setInterval(() => {
    if (cooldown.value > 0) {
      cooldown.value -= 1
    } else {
      if (cooldownTimer.value) {
        window.clearInterval(cooldownTimer.value)
        cooldownTimer.value = null
      }
    }
  }, 1000)
}

// === Step 1: 申请验证码 ===
async function handleRequest() {
  error.value = ''
  if (!email.value || !/.+@.+\..+/.test(email.value)) {
    error.value = '请输入有效的邮箱地址'
    return
  }
  loading.value = true
  try {
    const res = await requestForgotPasswordCode(email.value)
    // 邮箱不存在时（防枚举静默返回），code 为空字符串。
    // 此时进入一个"引导联系管理员"的提示态，不展示验证码。
    if (!res.code) {
      step.value = 'noAccount'
      return
    }
    issuedCode.value = res.code
    startCodeCountdown(res.expires_in)
    startCooldown(res.cooldown > 0 ? res.cooldown : 60)
    step.value = 'showCode'
  } catch (e: unknown) {
    error.value = extractErrorMessage(e) || '申请失败，请稍后再试'
  } finally {
    loading.value = false
  }
}

// === Step 2: 用户手动输入验证码 ===
async function handleVerify() {
  error.value = ''
  if (!/^\d{6}$/.test(code.value)) {
    error.value = '请输入 6 位数字验证码'
    return
  }
  loading.value = true
  try {
    await verifyForgotPasswordCode(email.value, code.value)
    step.value = 'reset'
  } catch (e: unknown) {
    error.value = extractErrorMessage(e) || '验证码不正确或已过期'
  } finally {
    loading.value = false
  }
}

// === Step 3: 重置密码 ===
async function handleReset() {
  error.value = ''
  if (newPassword.value.length < 8) {
    error.value = '新密码长度至少需要 8 位'
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  loading.value = true
  try {
    const { getPendingResetToken } = await import('@/stores/auth')
    const token = getPendingResetToken()
    if (!token) {
      error.value = '会话已过期，请重新申请验证码'
      step.value = 'request'
      return
    }
    await resetPasswordWithToken(token, newPassword.value)
    step.value = 'success'
  } catch (e: unknown) {
    error.value = extractErrorMessage(e) || '密码重置失败，请稍后再试'
  } finally {
    loading.value = false
  }
}

// === 重新申请验证码 ===
async function handleResend() {
  if (cooldown.value > 0) return
  await handleRequest()
}

// === 错误提取 ===
function extractErrorMessage(e: unknown): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    const msg = err.response?.data?.message
    if (msg && /[\u4e00-\u9fa5]/.test(msg)) return msg
  }
  return ''
}

// === 关闭 ===
function handleClose() {
  emit('close')
}

// === 清理定时器 ===
onBeforeUnmount(() => {
  if (cooldownTimer.value) window.clearInterval(cooldownTimer.value)
  if (codeCountdownTimer.value) window.clearInterval(codeCountdownTimer.value)
})

// === 成功时自动关闭 ===
watch(step, (s) => {
  if (s === 'success') {
    window.setTimeout(() => {
      emit('done')
      emit('close')
    }, 1800)
  }
})
</script>

<template>
  <div class="fp-overlay" @click.self="handleClose">
    <div class="fp-modal" role="dialog" aria-labelledby="fp-title">
      <button class="fp-close" type="button" aria-label="关闭" @click="handleClose">×</button>

      <header class="fp-header">
        <h3 id="fp-title" class="fp-title">找回密码</h3>
        <p class="fp-sub">使用注册邮箱重置登录密码</p>
      </header>

      <!-- Step 1: 输入邮箱 -->
      <section v-if="step === 'request'" class="fp-body">
        <div class="fp-field">
          <label class="fp-label">注册邮箱</label>
          <input
            v-model="email"
            type="email"
            class="fp-input"
            placeholder="you@example.com"
            autocomplete="email"
            :disabled="loading"
            @keyup.enter="handleRequest"
          />
        </div>

        <p v-if="error" class="fp-error">{{ error }}</p>

        <button
          type="button"
          class="fp-btn fp-btn-primary"
          :disabled="loading"
          @click="handleRequest"
        >
          {{ loading ? '生成中…' : '生成临时验证码' }}
        </button>

        <p class="fp-tip">
          提交后系统会生成一个 6 位数字临时验证码（5 分钟内有效）。
          当前未接入邮箱/短信通道，验证码会直接显示在下一步的弹窗中，
          请尽快用它完成密码重置。
        </p>
      </section>

      <!-- Step 1.5: 邮箱不存在（防枚举静默返回） -->
      <section v-else-if="step === 'noAccount'" class="fp-body">
        <div class="fp-notice">
          <strong>该邮箱未注册</strong>
          <p>请确认邮箱地址是否正确，或先完成注册。</p>
        </div>
        <div class="fp-actions">
          <button type="button" class="fp-btn fp-btn-ghost" @click="step = 'request'">
            返回上一步
          </button>
          <button type="button" class="fp-btn fp-btn-primary" @click="handleClose">
            去注册
          </button>
        </div>
      </section>

      <!-- Step 2: 验证码已生成，引导用户输入 -->
      <section v-else-if="step === 'showCode'" class="fp-body">
        <div class="fp-banner">
          <div class="fp-banner-title">您的临时验证码</div>
          <div class="fp-code">{{ issuedCode }}</div>
          <div class="fp-banner-meta">
            <span>有效期剩余</span>
            <strong>{{ codeCountdownText }}</strong>
          </div>
        </div>

        <p class="fp-tip">
          请在 <strong>5 分钟</strong>内将此验证码输入到下方输入框并完成重置。
          超时请点"重新获取验证码"。
        </p>

        <div class="fp-field">
          <label class="fp-label">输入验证码</label>
          <input
            v-model="code"
            type="text"
            inputmode="numeric"
            maxlength="6"
            class="fp-input fp-input-code"
            placeholder="例如 123456"
            :disabled="loading"
            @keyup.enter="handleVerify"
          />
        </div>

        <p v-if="error" class="fp-error">{{ error }}</p>

        <div class="fp-actions">
          <button
            type="button"
            class="fp-btn fp-btn-ghost"
            :disabled="loading || cooldown > 0"
            @click="handleResend"
          >
            {{ cooldown > 0 ? cooldownText : '重新获取验证码' }}
          </button>
          <button
            type="button"
            class="fp-btn fp-btn-primary"
            :disabled="loading || codeExpiresIn === 0"
            @click="handleVerify"
          >
            {{ loading ? '校验中…' : '下一步' }}
          </button>
        </div>
      </section>

      <!-- Step 3: 输入新密码 -->
      <section v-else-if="step === 'reset'" class="fp-body">
        <p class="fp-tip">请输入新的登录密码（至少 8 位）。</p>

        <div class="fp-field">
          <label class="fp-label">新密码</label>
          <input
            v-model="newPassword"
            type="password"
            class="fp-input"
            placeholder="至少 8 位"
            autocomplete="new-password"
            :disabled="loading"
          />
        </div>

        <div class="fp-field">
          <label class="fp-label">确认新密码</label>
          <input
            v-model="confirmPassword"
            type="password"
            class="fp-input"
            placeholder="再次输入新密码"
            autocomplete="new-password"
            :disabled="loading"
            @keyup.enter="handleReset"
          />
        </div>

        <p v-if="error" class="fp-error">{{ error }}</p>

        <button
          type="button"
          class="fp-btn fp-btn-primary"
          :disabled="loading"
          @click="handleReset"
        >
          {{ loading ? '提交中…' : '重置密码' }}
        </button>
      </section>

      <!-- Step 4: 成功 -->
      <section v-else-if="step === 'success'" class="fp-body fp-success">
        <div class="fp-success-icon">✓</div>
        <h4 class="fp-success-title">密码重置成功</h4>
        <p class="fp-success-sub">请使用新密码重新登录</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.fp-overlay {
  position: fixed;
  inset: 0;
  background: rgba(15, 18, 28, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  backdrop-filter: blur(2px);
  padding: 20px;
}

.fp-modal {
  position: relative;
  width: 100%;
  max-width: 440px;
  background: #fff;
  border-radius: 14px;
  padding: 32px 32px 28px;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.18);
  animation: fp-fade-in 0.2s ease-out;
}

@keyframes fp-fade-in {
  from { opacity: 0; transform: translateY(-8px); }
  to { opacity: 1; transform: translateY(0); }
}

.fp-close {
  position: absolute;
  top: 12px;
  right: 12px;
  width: 32px;
  height: 32px;
  border: none;
  background: transparent;
  font-size: 22px;
  line-height: 1;
  color: var(--muted);
  cursor: pointer;
  border-radius: 6px;
  transition: background 0.15s;
}
.fp-close:hover {
  background: var(--bg);
  color: var(--ink);
}

.fp-header {
  text-align: center;
  margin-bottom: 24px;
}

.fp-title {
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 4px;
  letter-spacing: -0.01em;
}

.fp-sub {
  font-size: 13px;
  color: var(--muted);
  margin: 0;
}

.fp-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.fp-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.fp-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--ink-soft);
}

.fp-input {
  height: 40px;
  padding: 0 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  font-size: 14px;
  color: var(--ink);
  background: var(--bg);
  transition: border-color 0.15s, background 0.15s;
  outline: none;
  font-family: inherit;
}
.fp-input:focus {
  border-color: var(--ink);
  background: #fff;
}
.fp-input:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.fp-input-code {
  letter-spacing: 6px;
  font-size: 18px;
  text-align: center;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.fp-error {
  font-size: 13px;
  color: var(--accent);
  margin: 0;
}

.fp-btn {
  height: 42px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all 0.15s;
  font-family: inherit;
}
.fp-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.fp-btn-primary {
  background: var(--ink);
  color: #fff;
}
.fp-btn-primary:hover:not(:disabled) {
  background: #000;
}

.fp-btn-ghost {
  background: transparent;
  color: var(--ink-soft);
  border-color: var(--line);
}
.fp-btn-ghost:hover:not(:disabled) {
  border-color: var(--ink);
  color: var(--ink);
}

.fp-actions {
  display: flex;
  gap: 10px;
}
.fp-actions .fp-btn {
  flex: 1;
}

.fp-tip {
  font-size: 12px;
  color: var(--muted);
  background: var(--bg);
  border-radius: 6px;
  padding: 10px 12px;
  margin: 0;
  line-height: 1.6;
}

.fp-banner {
  background: linear-gradient(135deg, rgba(15, 18, 28, 0.04), rgba(15, 18, 28, 0.01));
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.fp-banner-title {
  font-size: 13px;
  color: var(--muted);
  font-weight: 500;
}

.fp-code {
  font-family: var(--font-display);
  font-size: 36px;
  font-weight: 700;
  letter-spacing: 8px;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  background: #fff;
  padding: 10px 18px;
  border-radius: 8px;
  border: 1px dashed var(--line);
  user-select: all;
}

.fp-banner-meta {
  display: flex;
  justify-content: space-between;
  width: 100%;
  font-size: 12px;
  color: var(--muted);
  padding: 0 4px;
}
.fp-banner-meta strong {
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}

.fp-notice {
  background: var(--bg);
  border-radius: 8px;
  padding: 14px 16px;
  font-size: 13px;
  color: var(--ink-soft);
  line-height: 1.6;
}
.fp-notice strong {
  display: block;
  color: var(--ink);
  font-size: 14px;
  margin-bottom: 4px;
}
.fp-notice p {
  margin: 0;
}

.fp-success {
  align-items: center;
  text-align: center;
  padding: 8px 0 0;
}

.fp-success-icon {
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: rgba(76, 175, 80, 0.12);
  color: #4caf50;
  font-size: 28px;
  line-height: 56px;
  font-weight: 600;
}

.fp-success-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
}

.fp-success-sub {
  font-size: 13px;
  color: var(--muted);
  margin: 0;
}
</style>
