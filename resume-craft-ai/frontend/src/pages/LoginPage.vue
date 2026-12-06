<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { useResumeStore } from '../stores/resume'
import { useWelcomeNoticeStore } from '../stores/welcomeNotice'
import ForgotPasswordModal from '../components/ForgotPasswordModal.vue'
import BG_LOGIN from '../assets/docs/background/login.png'
import BG_REGISTER from '../assets/docs/background/register.png'
const LEGACY_ENTRY_URL = import.meta.env.VITE_LEGACY_URL || ''

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const resumeStore = useResumeStore()
const welcomeStore = useWelcomeNoticeStore()

const isLogin = ref(true)
const email = ref('')
const password = ref('')
const confirmPassword = ref('')
const error = ref('')
const loading = ref(false)
// 2026-09-08：忘记密码弹窗开关
const showForgotModal = ref(false)
// 服务协议与隐私政策勾选状态 + 协议详情弹窗
const agreedPolicy = ref(false)
const showPolicyModal = ref(false)
function openPolicy() { showPolicyModal.value = true }
function closePolicy() { showPolicyModal.value = false }

const imageLoaded = ref(false)
const bgImage = computed(() => isLogin.value ? BG_LOGIN : BG_REGISTER)
const bgAlt = computed(() => isLogin.value ? '登录背景' : '注册背景')

watch(isLogin, () => {
  imageLoaded.value = false
  // 切回登录时清掉勾选状态，避免误传到注册分支
  agreedPolicy.value = false
  error.value = ''
})

function onImageLoad() {
  imageLoaded.value = true
}

async function handleSubmit() {
  error.value = ''

  if (!email.value || !password.value) {
    error.value = '请填写完整信息'
    return
  }

  if (!isLogin.value && password.value !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'
    return
  }

  if (!isLogin.value && password.value.length < 8) {
    error.value = '密码至少需要 8 位'
    return
  }

  // 登录 / 注册都必须勾选服务协议与隐私政策
  if (!agreedPolicy.value) {
    error.value = '请先阅读并勾选《用户服务协议》与《隐私政策》'
    return
  }

  loading.value = true
  try {
    if (isLogin.value) {
      await auth.login(email.value, password.value)
    } else {
      // 放开注册，不再要求邀请码。auth.register 仍保留
      // invite_code 参数以便未来重新启用「邀请码注册=体验模式」时不破坏签名。
      await auth.register(email.value, password.value, '')
    }

    // 2026-08-04：注册成功后必跳到"开始方式选择"页（忽略 redirect query）。
    // 老用户登录分支保持原逻辑不变。
    if (!isLogin.value) {
      // 2026-09-01：首次进入应用触发欢迎弹窗（含「以后都不提醒」持久化）
      welcomeStore.openAfterLogin()
      router.replace('/onboarding/start')
      return
    }

    // v4 跳转逻辑：登录后统一进入「个人专区」简历库（/workspace → redirect profile）。
    // 1. 若有 redirect query 且不是 /login 自身 → 尊重用户原意图（requiresResume 守卫会兜底）
    // 2. 否则：无论有无简历都进 /workspace（个人专区自带空状态，不再强制跳 /upload）
    const redirect = route.query.redirect as string
    if (redirect && redirect !== '/login') {
      router.push(redirect)
      return
    }
    try {
      await resumeStore.fetchMyResumes()
    } catch {
      // 简历查询失败：仍进面板墙，简历图卡会展示空/重试状态
    }
    // 2026-08-04：面板墙是系统主界面，登录后落到 /wall（4 张信息卡 + 简历图卡）。
    // 2026-09-01：老用户登录也弹出欢迎信（未勾选"不再提醒"时），让所有用户都看得到项目阶段说明
    welcomeStore.openAfterLogin()
    router.replace('/wall')
  } catch (e: unknown) {
    if (e && typeof e === 'object' && 'response' in e) {
      const err = e as { response?: { status?: number; data?: { code?: string; message?: string } } }
      const message = err.response?.data?.message
      const status = err.response?.status
      if (message && /[\u4e00-\u9fa5]/.test(message)) {
        error.value = message
      } else if (status === 401) {
        if (isLogin.value) {
          error.value = '邮箱或密码不正确'
        } else {
          error.value = '注册信息有误，请检查邮箱和密码'
        }
      } else if (status === 422) {
        if (!isLogin.value) {
          error.value = '注册信息校验失败，请检查邮箱和密码'
        } else {
          error.value = '请求参数有误，请稍后再试'
        }
      } else if (status === 403) {
        error.value = '账号已被禁用，请联系管理员'
      } else if (status === 404) {
        error.value = '账号不存在，请先注册'
      } else if (status === 409) {
        error.value = '该邮箱已被注册'
      } else if (status && status >= 500) {
        error.value = '服务器开小差，请稍后再试'
      } else {
        error.value = isLogin.value ? '登录失败，请检查邮箱和密码' : '注册失败，请稍后再试'
      }
    } else {
      error.value = isLogin.value ? '登录失败，请稍后再试' : '注册失败，请稍后再试'
    }
  } finally {
    loading.value = false
  }
}

</script>

<template>
  <div class="login-page">
    <!-- 旧版本体验入口（仅当配置 VITE_LEGACY_URL 时显示） -->
    <a
      v-if="LEGACY_ENTRY_URL"
      :href="LEGACY_ENTRY_URL"
      target="_blank"
      rel="noopener noreferrer"
      class="legacy-entry"
    >
      <span class="legacy-entry__icon">↩</span>
      <span class="legacy-entry__text">旧版本体验</span>
    </a>

    <!-- 左侧：背景图区域 65% -->
    <div class="login-image">
      <img
        :src="bgImage"
        :alt="bgAlt"
        class="login-image__img"
        :class="{ 'is-loaded': imageLoaded }"
        @load="onImageLoad"
        decoding="async"
      />
      <div class="login-image__gradient"></div>
    </div>

    <!-- 右侧：表单区域 35% -->
    <div class="login-form-area">
      <div class="login-form-card">
        <!-- 标题 -->
        <header class="form-header">
          <h2 class="form-title">{{ isLogin ? '欢迎回来' : '创建账号' }}</h2>
          <p class="form-sub">{{ isLogin ? '登录您的 FRESUME 账号' : '填写邮箱与密码即可注册' }}</p>
        </header>

        <!-- Tab 切换 -->
        <div class="form-tabs">
          <button
            class="form-tab"
            :class="{ active: isLogin }"
            @click="isLogin = true"
          >登录</button>
          <button
            class="form-tab"
            :class="{ active: !isLogin }"
            @click="isLogin = false"
          >注册</button>
        </div>

        <!-- 表单 -->
        <form class="form-body" @submit.prevent="handleSubmit">
          <div class="form-field">
            <label class="form-label">邮箱</label>
            <input
              v-model="email"
              type="email"
              placeholder="you@example.com"
              class="input-paper"
              autocomplete="email"
            />
          </div>
          <div class="form-field">
            <div class="form-label-row">
              <label class="form-label">密码</label>
              <!-- 2026-09-08：忘记密码入口，仅登录态可见 -->
              <button
                v-if="isLogin"
                type="button"
                class="forgot-link"
                @click="showForgotModal = true"
              >忘记密码？</button>
            </div>
            <input
              v-model="password"
              type="password"
              placeholder="至少 8 位"
              class="input-paper"
              :autocomplete="isLogin ? 'current-password' : 'new-password'"
            />
          </div>
          <div v-if="!isLogin" class="form-field">
            <label class="form-label">确认密码</label>
            <input
              v-model="confirmPassword"
              type="password"
              placeholder="再次输入密码"
              class="input-paper"
              autocomplete="new-password"
            />
          </div>
          <!-- 2026-08-27：放开注册，移除了邀请码输入框与提示文案。
               auth.register 仍保留 invite_code 参数以便未来重新启用。 -->

          <!-- 错误提示 -->
          <p v-if="error" class="form-error">{{ error }}</p>

          <!-- 提交按钮 -->
          <button
            type="submit"
            class="btn btn-primary form-submit"
            :disabled="loading"
          >
            {{ loading ? '提交中…' : (isLogin ? '登录' : '注册') }}
            <span class="arrow">→</span>
          </button>

          <!-- 2026-09-13：服务协议与隐私政策勾选（登录 / 注册均强制勾选） -->
          <label class="form-policy form-policy--required">
            <input
              v-model="agreedPolicy"
              type="checkbox"
              class="form-policy__checkbox"
            />
            <span class="form-policy__text">
              我已阅读并同意
              <button type="button" class="form-policy__link" @click="openPolicy">《用户服务协议》</button>
              与
              <button type="button" class="form-policy__link" @click="openPolicy">《隐私政策》</button>
              <span class="form-policy__required-mark">*</span>
            </span>
          </label>

          </form>

        <!-- 底部切换 -->
        <footer class="form-footer">
          <span>{{ isLogin ? '还没有账号？' : '已有账号？' }}</span>
          <button class="form-switch" @click="isLogin = !isLogin">
            {{ isLogin ? '立即注册' : '去登录' }}
          </button>
        </footer>
      </div>
    </div>

    <!-- 2026-09-13：ICP 备案信息 -->
    <div class="login-icp">
      <a
        href="https://beian.miit.gov.cn/"
        target="_blank"
        rel="noopener noreferrer"
        class="login-icp__link"
      >赣ICP备2026013304号</a>
    </div>

    <!-- 2026-09-08：忘记密码弹窗 -->
    <ForgotPasswordModal
      v-if="showForgotModal"
      @close="showForgotModal = false"
      @done="showForgotModal = false"
    />

    <!-- 2026-09-13：服务协议与隐私政策详情弹窗 -->
    <Teleport to="body">
      <Transition name="policy-modal">
        <div v-if="showPolicyModal" class="policy-modal" @click.self="closePolicy">
          <div class="policy-modal__card" role="dialog" aria-modal="true" aria-labelledby="policy-title">
            <header class="policy-modal__head">
              <h2 id="policy-title" class="policy-modal__title">用户服务协议 & 隐私政策</h2>
              <button type="button" class="policy-modal__close" aria-label="关闭" @click="closePolicy">✕</button>
            </header>
            <div class="policy-modal__body">
              <p class="policy-modal__lead">
                我们非常重视你的简历与求职信息。以下承诺说明 FRESUME 如何使用、保护你的数据，以及你拥有的权利。
              </p>

              <section class="policy-modal__section">
                <h3>① 用途范围</h3>
                <ul>
                  <li>你的简历内容<strong>仅用于简历生成、区域编辑、岗位匹配、面试指南生成与网申包生成</strong>，不会用作任何其他用途。</li>
                  <li><strong>不会</strong>将你的简历、对话记录、岗位匹配结果用于训练任何 AI 模型（包括我们的自有模型与第三方模型）。</li>
                  <li><strong>不会</strong>向第三方出售、出租或交易你的个人数据。</li>
                </ul>
              </section>

              <section class="policy-modal__section">
                <h3>② 授权与登录</h3>
                <ul>
                  <li>所有功能需要使用 FRESUME 账号登录后才能使用，账号体系与密码加密存储。</li>
                  <li>Chrome 浏览器插件同样需要登录你的账号密码，登录令牌仅保存在你浏览器的扩展隔离存储中，其他网站无法读取。</li>
                  <li>FRESUME 不会在你的电脑上读取任何无关的浏览活动。</li>
                </ul>
              </section>

              <section class="policy-modal__section">
                <h3>③ 删除与恢复机制</h3>
                <ul>
                  <li>在<strong>简历库</strong>左下角提供「🗑 回收站」按钮：拖动简历到回收站即可触发删除流程。</li>
                  <li><strong>匹配生成的简历</strong>被删除时，对应的<strong>面试指南</strong>与<strong>网申包</strong>会一并清除。</li>
                  <li><strong>上传的简历</strong>被删除时，会同步清除其关联的所有匹配简历、面试指南、网申包，操作前会显式提示确认。</li>
                  <li>回收站中的简历有 <strong>7 天恢复期限</strong>，期间可一键还原；超过 7 天将被物理清除（不可恢复）。</li>
                </ul>
              </section>

              <section class="policy-modal__section">
                <h3>④ 你的权利</h3>
                <ul>
                  <li>随时查看、修改、上传新简历覆盖旧简历。</li>
                  <li>随时删除简历与关联数据（见简历库回收站）。</li>
                  <li>随时退出登录（清除本地令牌）；卸载扩展会自动清理本地存储。</li>
                </ul>
              </section>

              <section class="policy-modal__section policy-modal__section--soft">
                <h3>⑤ 传输与存储安全</h3>
                <p class="policy-modal__muted">
                  所有数据通过 HTTPS 加密传输，文件存储于阿里云 OSS（STS 临时凭证，最小权限）。我们采取合理的技术与管理措施保护你的数据安全。
                </p>
              </section>
            </div>
            <footer class="policy-modal__foot">
              <span class="policy-modal__hint">如有疑问：contact@example.com</span>
              <button type="button" class="policy-modal__ok" @click="closePolicy">我已了解</button>
            </footer>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
/* ============================================================
   布局层
   ============================================================ */
.login-page {
  display: flex;
  min-height: 100vh;
  background: var(--bg);
  overflow: hidden;
}

/* ============================================================
   2026-09-15：旧版本体验入口（固定在登录页右上角）
   ============================================================ */
.legacy-entry {
  position: fixed;
  top: 18px;
  right: 24px;
  z-index: 50;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 13px;
  color: var(--ink-soft);
  text-decoration: none;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
  transition: background 0.18s, color 0.18s, transform 0.18s, box-shadow 0.18s;
}
.legacy-entry:hover {
  background: var(--ink);
  color: #fff;
  transform: translateY(-1px);
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.12);
}
.legacy-entry:active { transform: translateY(0); }
.legacy-entry__icon {
  font-size: 14px;
  line-height: 1;
}
.legacy-entry__text {
  font-weight: 500;
  letter-spacing: 0.02em;
}

@media (max-width: 768px) {
  .legacy-entry {
    top: 12px;
    right: 12px;
    padding: 6px 12px;
    font-size: 12px;
  }
}

/* ============================================================
   左侧：背景图区域 (65%)
   ============================================================ */
.login-image {
  flex: 0 0 65%;
  position: relative;
  overflow: hidden;
}

.login-image__img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: left center;
  opacity: 0;
  transition: opacity 0.6s ease;
}

.login-image__img.is-loaded {
  opacity: 1;
}

.login-image__gradient {
  position: absolute;
  top: 0;
  right: 0;
  width: 120px;
  height: 100%;
  background: linear-gradient(to right, transparent, var(--bg));
  pointer-events: none;
  z-index: 1;
}

/* ============================================================
   右侧：表单区域 (35%)
   ============================================================ */
.login-form-area {
  flex: 0 0 35%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 60px 40px;
  background: var(--bg);
}

.login-form-card {
  width: 100%;
  max-width: 400px;
  background: #fff;
  border-radius: var(--r-lg);
  padding: 48px 40px 40px;
  box-shadow: 0 2px 24px rgba(0, 0, 0, 0.06);
}

/* ============================================================
   表单头部
   ============================================================ */
.form-header {
  margin-bottom: 28px;
  text-align: center;
}

.form-title {
  font-family: var(--font-display);
  font-size: 28px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 8px;
  letter-spacing: -0.02em;
}

.form-sub {
  font-size: 14px;
  color: var(--muted);
  margin: 0;
}

/* ============================================================
   Tab 切换
   ============================================================ */
.form-tabs {
  display: flex;
  border: 1px solid var(--line);
  border-radius: 6px;
  margin-bottom: 28px;
  overflow: hidden;
}

.form-tab {
  flex: 1;
  padding: 10px 0;
  border: none;
  background: transparent;
  font-size: 14px;
  font-weight: 500;
  color: var(--muted);
  cursor: pointer;
  transition: background 0.2s, color 0.2s;
}

.form-tab:first-child {
  border-right: 1px solid var(--line);
}

.form-tab:hover {
  color: var(--ink);
}

.form-tab.active {
  background: var(--ink);
  color: #fff;
}

/* ============================================================
   表单字段
   ============================================================ */
.form-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.form-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--ink-soft);
}

/* 2026-09-08：忘记密码链接（与密码 label 同行右对齐） */
.form-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.forgot-link {
  background: none;
  border: none;
  font-size: 12px;
  color: var(--muted);
  cursor: pointer;
  padding: 0;
  transition: color 0.15s;
}
.forgot-link:hover {
  color: var(--ink);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.required {
  color: var(--accent);
}

.form-error {
  font-size: 13px;
  color: var(--accent);
  text-align: center;
  margin: 0;
}

.form-submit {
  width: 100%;
  justify-content: center;
  margin-top: 4px;
}

.form-submit:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* ============================================================
   底部切换
   ============================================================ */
.form-footer {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--muted);
}

.form-switch {
  background: none;
  border: none;
  color: var(--accent);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 2px;
}

.form-switch:hover {
  color: var(--ink);
}

/* ============================================================
   2026-09-13：ICP 备案信息（页面底部）
   ============================================================ */
.login-icp {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 16px;
  text-align: center;
  z-index: 5;
  pointer-events: none;
}
.login-icp__link {
  font-size: 12px;
  color: var(--muted);
  text-decoration: none;
  transition: color 0.15s;
  pointer-events: auto;
}
.login-icp__link:hover {
  color: var(--ink-soft);
  text-decoration: underline;
  text-underline-offset: 2px;
}

/* ============================================================
   2026-09-13：服务协议与隐私政策勾选
   ============================================================ */
.form-policy {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: -4px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
}
.form-policy__checkbox {
  margin: 2px 0 0;
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  accent-color: var(--ink);
  cursor: pointer;
}
.form-policy__text {
  flex: 1;
}
.form-policy__link {
  background: none;
  border: none;
  padding: 0;
  color: var(--accent);
  font: inherit;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 2px;
  transition: color 0.15s;
}
.form-policy__link:hover {
  color: var(--ink);
}
.form-policy__required-mark {
  color: var(--accent);
  font-weight: 600;
  margin-left: 2px;
}
.form-policy__version {
  margin-left: 4px;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  color: var(--muted);
  opacity: 0.8;
}
.form-policy--required.form-policy--invalid .form-policy__text {
  color: var(--accent);
}

/* —— 协议详情弹窗 —— */
.policy-modal {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(20, 20, 20, 0.45);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  padding: 24px;
}
.policy-modal__card {
  width: 560px;
  max-width: 100%;
  max-height: calc(100vh - 48px);
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 12px;
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.22);
  overflow: hidden;
}
.policy-modal__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 22px 14px;
  border-bottom: 1px solid var(--line);
}
.policy-modal__title {
  margin: 0;
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.01em;
}
.policy-modal__close {
  width: 28px;
  height: 28px;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--muted);
  font-size: 15px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.policy-modal__close:hover {
  background: rgba(0, 0, 0, 0.06);
  color: var(--ink);
}
.policy-modal__body {
  flex: 1;
  overflow-y: auto;
  padding: 18px 22px 22px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--ink-soft);
}
.policy-modal__lead {
  margin: 0 0 16px;
  color: var(--muted);
}
.policy-modal__section {
  margin-bottom: 16px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(0, 0, 0, 0.02);
}
.policy-modal__section--soft {
  background: rgba(230, 74, 31, 0.04);
  border-color: rgba(230, 74, 31, 0.18);
}
.policy-modal__section h3 {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}
.policy-modal__section ul {
  margin: 0;
  padding-left: 20px;
}
.policy-modal__section li { margin-bottom: 4px; }
.policy-modal__section li:last-child { margin-bottom: 0; }
.policy-modal__section strong {
  color: rgba(230, 74, 31, 0.95);
  font-weight: 600;
}
.policy-modal__muted {
  margin: 0;
  color: var(--muted);
}
.policy-modal__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 22px 16px;
  border-top: 1px solid var(--line);
  gap: 12px;
}
.policy-modal__hint {
  font-size: 12px;
  color: var(--muted);
}
.policy-modal__ok {
  padding: 8px 22px;
  background: var(--ink);
  color: #fff;
  border: none;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  cursor: pointer;
  transition: background 0.15s, transform 0.15s;
}
.policy-modal__ok:hover {
  background: var(--accent);
  transform: translateY(-1px);
}
.policy-modal__ok:active { transform: translateY(0); }

/* 弹窗动画 */
.policy-modal-enter-active,
.policy-modal-leave-active {
  transition: opacity 0.22s ease;
}
.policy-modal-enter-active .policy-modal__card,
.policy-modal-leave-active .policy-modal__card {
  transition: transform 0.26s cubic-bezier(0.34, 1.4, 0.64, 1), opacity 0.22s ease;
}
.policy-modal-enter-from,
.policy-modal-leave-to {
  opacity: 0;
}
.policy-modal-enter-from .policy-modal__card,
.policy-modal-leave-to .policy-modal__card {
  opacity: 0;
  transform: translateY(12px) scale(0.96);
}
@media (max-width: 640px) {
  .policy-modal__card {
    width: 100%;
    max-height: calc(100vh - 32px);
  }
  .policy-modal__body { font-size: 13px; padding: 16px; }
}

/* ============================================================
   响应式：移动端 <= 768px
   ============================================================ */
@media (max-width: 768px) {
  .login-page {
    flex-direction: column;
  }

  .login-image {
    flex: 0 0 220px;
    width: 100%;
  }

  .login-image__gradient {
    top: auto;
    bottom: 0;
    left: 0;
    width: 100%;
    height: 60px;
    background: linear-gradient(to bottom, transparent, var(--bg));
  }

  .login-form-area {
    flex: 1;
    padding: 32px 20px 48px;
    align-items: flex-start;
  }

  .login-form-card {
    padding: 36px 24px 32px;
    max-width: 100%;
    box-shadow: none;
    border-radius: 0;
  }
}
</style>