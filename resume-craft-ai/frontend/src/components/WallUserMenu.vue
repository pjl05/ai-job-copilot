<script setup lang="ts">
/**
 * WallUserMenu — 信息墙右上角内嵌式用户菜单
 *
 * 2026-09-08 改造：
 * - 「联系我们」按钮更名为「反馈与联系」，并把单一弹窗拆为：
 *     1) "提供反馈" 入口（→ 弹出 FeedbackSubmitModal，文本+多图）
 *     2) "查看反馈圈" 入口（→ 跳 /workspace/feedbacks 反馈圈页面）
 *     3) "联系方式"（保留邮箱/QQ/微信三项 + 复制按钮）
 *
 * 内部依赖：
 * - FeedbackSubmitModal 组件
 */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import axios from 'axios'
import { useAuthStore } from '@/stores/auth'
import { useLlmConfigStore } from '@/stores/llmConfig'
import { useResumeStore } from '@/stores/resume'
import { useSubscriptionStore } from '@/stores/subscription'
import { toast } from '@/utils/toast'
import FeedbackSubmitModal from './FeedbackSubmitModal.vue'
import LlmSettingsModal from './LlmSettingsModal.vue'
import SubscriptionUsageModal from './SubscriptionUsageModal.vue'

const router = useRouter()
const authStore = useAuthStore()
const llmStore = useLlmConfigStore()
const resumeStore = useResumeStore()

// —— 用户信息 ——
const avatarText = computed(() => {
  const email = authStore.user?.email || ''
  return email ? email[0].toUpperCase() : '·'
})
const userEmail = computed(() => authStore.user?.email || '')

// ===== 用户菜单 =====
const userMenuOpen = ref(false)

// ===== 订阅服务弹窗（由全局 SubscriptionStore 控制，App.vue 挂载）=====
const subStore = useSubscriptionStore()
function openSubscription() {
  userMenuOpen.value = false
  subStore.open()
}

// ===== 使用情况弹窗（2026-09-14）=====
const showUsageModal = ref(false)
function openUsageModal() {
  userMenuOpen.value = false
  showUsageModal.value = true
}
function closeUsageModal() {
  showUsageModal.value = false
}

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
// 2026-08-09：操作手册未更新期间暂时隐藏 wum-help 按钮。改为 true 一键恢复。
const SHOW_HELP_BUTTON = false

function openHelp() {
  if (!SHOW_HELP_BUTTON) return
  window.open('/help-guide', '_blank', 'noopener,noreferrer')
}

// ===== 反馈与联系 弹窗（2026-09-08）=====
const showContactModal = ref(false)
// 弹窗内的二级路由：'home' / 'submit'
const contactStep = ref<'home' | 'submit'>('home')

function openContactModal() {
  userMenuOpen.value = false
  contactStep.value = 'home'
  showContactModal.value = true
}

function closeContactModal() {
  showContactModal.value = false
  // 关闭后清空 step，下次打开仍从 home 开始
  contactStep.value = 'home'
}

function goFeedbackFeed() {
  // 2026-09-08：在新标签页打开反馈圈（保留当前 Wall 页面的状态，
  // 用户看完反馈圈后切回原标签可继续操作）。
  closeContactModal()
  // 顶层路由 /feedbacks，独立全屏，不走 WorkspaceLayout（无左侧简历预览区）。
  const url = router.resolve('/feedbacks').href
  window.open(url, '_blank', 'noopener,noreferrer')
}

function openSubmitModal() {
  contactStep.value = 'submit'
}

function backToHome() {
  contactStep.value = 'home'
}

function onSubmitted() {
  // 提交成功：弹窗回到 home，并给一个引导提示用户跳反馈圈
  contactStep.value = 'home'
}

// 一键复制到剪贴板
async function copyContact(value: string, label: string) {
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
      toast.success(`${label} 已复制：${value}`)
    } else {
      toast.success(`${label}：${value}（请手动复制）`)
    }
  } catch {
    toast.success(`${label}：${value}（请手动复制）`)
  }
}
</script>

<template>
  <div class="wum-shell">
    <!-- 使用手册 icon —— 2026-08-09 暂时隐藏：SHOW_HELP_BUTTON=false -->
    <button
      v-if="SHOW_HELP_BUTTON"
      class="wum-help"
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

    <!-- 订阅服务按钮 -->
    <button
      class="wum-subscribe"
      type="button"
      title="订阅服务"
      aria-label="订阅服务"
      @click="openSubscription"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" />
        <line x1="7" y1="7" x2="7.01" y2="7" />
      </svg>
      <span class="wum-subscribe-text">订阅服务</span>
    </button>

    <!-- 反馈与联系按钮（2026-09-08 改名 + 改造入口） -->
    <button
      class="wum-contact"
      type="button"
      title="反馈与联系"
      aria-label="反馈与联系"
      @click="openContactModal"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
      </svg>
      <span class="wum-contact-text">反馈与联系</span>
    </button>

    <!-- 用户头像 + 下拉菜单 -->
    <div class="wum-user" @click.stop="userMenuOpen = !userMenuOpen">
      <button class="wum-avatar" :title="userEmail">{{ avatarText }}</button>
      <Transition name="wum-dropdown">
        <div v-if="userMenuOpen" class="wum-menu" @click.stop>
          <div class="wum-head">
            <div class="wum-head-label">当前账号</div>
            <div class="wum-head-email">{{ userEmail || '未登录' }}</div>
          </div>

          <!-- 2026-09-04：当前订阅档位展示（免费 / 体验周卡 / 标准月卡 / 永久档） -->
          <div class="wum-plan" @click.stop>
            <div class="wum-plan-row">
              <span class="wum-plan-label">当前订阅</span>
              <span class="wum-plan-tag" :class="`wum-plan-tag--${authStore.currentPlan}`">
                {{ authStore.currentPlanLabel }}
              </span>
            </div>
            <div class="wum-plan-meta">
              <template v-if="authStore.planRemainingDays === null">
                <span class="wum-plan-meta-text">永久有效</span>
              </template>
              <template v-else-if="authStore.planRemainingDays > 0">
                <span class="wum-plan-meta-text">
                  还剩 <strong>{{ authStore.planRemainingDays }}</strong> 天到期
                </span>
              </template>
              <template v-else>
                <span class="wum-plan-meta-text wum-plan-meta-text--expired">
                  已到期，请升级套餐
                </span>
              </template>
            </div>
            <div class="wum-plan-actions">
              <button
                type="button"
                class="wum-plan-usage"
                @click.stop="openUsageModal"
              >
                查看使用情况
              </button>
              <button
                type="button"
                class="wum-plan-cta"
                @click.stop="openSubscription"
              >
                {{ authStore.currentPlan === '99' ? '查看套餐' : '升级套餐' }}
              </button>
            </div>
          </div>

          <button class="wum-item" @click.stop="openLlmModal">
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
            <span class="wum-llm-badge" :class="{ 'is-custom': llmStore.isActive }">
              {{ llmStore.isActive ? '自定义' : '平台' }}
            </span>
          </button>

          <button class="wum-item" @click.stop="openPasswordModal">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="11" width="18" height="11" rx="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
            <span>修改密码</span>
          </button>
          <div class="wum-divider"></div>
          <button class="wum-item danger" @click.stop="handleLogout">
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

    <!-- 反馈与联系 弹窗（2026-09-08） -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="showContactModal" class="modal-mask" @click.self="closeContactModal">
          <div class="modal modal-contact">
            <div class="modal-head">
              <h3 class="modal-title font-display">
                {{ contactStep === 'submit' ? '提供反馈' : '反馈与联系' }}
              </h3>
              <button class="modal-close" aria-label="关闭" @click="closeContactModal">✕</button>
            </div>

            <!-- 子页：home（默认） -->
            <div v-if="contactStep === 'home'" class="modal-body">
              <p class="contact-lead">
                FRESUME 仍在快速迭代中，希望你在使用过程中积极反馈建议与问题。
                <strong>每一条反馈我们都会认真阅读</strong>，并从积极反馈的用户中抽取
                <span class="contact-reward">额外额度奖励</span>与
                <span class="contact-reward">永久会员名额</span>。
              </p>

              <!-- 两个动作入口 -->
              <div class="contact-actions">
                <button type="button" class="contact-action" @click="openSubmitModal">
                  <div class="contact-action-icon">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                      <line x1="9" y1="10" x2="15" y2="10" />
                    </svg>
                  </div>
                  <div class="contact-action-body">
                    <div class="contact-action-title">提供反馈</div>
                    <div class="contact-action-sub">写下你的意见或建议，可附图片</div>
                  </div>
                  <span class="contact-action-arrow">→</span>
                </button>

                <button type="button" class="contact-action" @click="goFeedbackFeed">
                  <div class="contact-action-icon">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <circle cx="12" cy="12" r="10" />
                      <polygon points="10 8 16 12 10 16 10 8" />
                    </svg>
                  </div>
                  <div class="contact-action-body">
                    <div class="contact-action-title">查看反馈圈</div>
                    <div class="contact-action-sub">浏览大家的反馈与官方回复</div>
                  </div>
                  <span class="contact-action-arrow">→</span>
                </button>
              </div>

              <!-- 联系方式 -->
              <div class="contact-divider"><span>其他联系方式</span></div>

              <ul class="contact-channels">
                <li class="contact-channel">
                  <div class="contact-channel-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" />
                      <polyline points="22,6 12,13 2,6" />
                    </svg>
                  </div>
                  <div class="contact-channel-body">
                    <div class="contact-channel-label">邮箱</div>
                    <button
                      type="button"
                      class="contact-channel-value"
                      :title="'点击复制 ' + 'contact@example.com'"
                      @click="copyContact('contact@example.com', '邮箱')"
                    >contact@example.com</button>
                  </div>
                </li>

                <li class="contact-channel">
                  <div class="contact-channel-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M9 4c-2.2 0-4 1.8-4 4v4c0 1.1-.6 2-1.5 2.5C2.6 14.9 2 15.7 2 16.6c0 1.5 2 1.9 3.4 2 .2 1 1 1.4 1.6 1.4h.4c-.2.5-.4 1-.4 1.5 0 .3.2.5.5.5.5 0 1.4-.4 2-1 .6.6 1.5 1 2 1 .3 0 .5-.2.5-.5 0-.5-.2-1-.4-1.5h.4c.6 0 1.4-.4 1.6-1.4 1.4-.1 3.4-.5 3.4-2 0-.9-.6-1.7-1.5-2.1-.9-.5-1.5-1.4-1.5-2.5V8c0-2.2-1.8-4-4-4H9z" />
                      <circle cx="9.5" cy="9" r="0.5" fill="currentColor" />
                      <circle cx="14.5" cy="9" r="0.5" fill="currentColor" />
                    </svg>
                  </div>
                  <div class="contact-channel-body">
                    <div class="contact-channel-label">QQ</div>
                    <button
                      type="button"
                      class="contact-channel-value"
                      :title="'点击复制 ' + '100000000'"
                      @click="copyContact('100000000', 'QQ')"
                    >100000000</button>
                  </div>
                </li>

                <li class="contact-channel">
                  <div class="contact-channel-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M9 4C5.1 4 2 6.7 2 10c0 1.9 1 3.6 2.7 4.7L4 17l2.5-1.4c.8.2 1.6.3 2.5.3" />
                      <path d="M22 15c0-2.8-2.7-5-6-5s-6 2.2-6 5 2.7 5 6 5c.7 0 1.3-.1 1.9-.2L20 21l-.5-1.9c1.6-.9 2.5-2.4 2.5-4.1z" />
                      <circle cx="7" cy="9" r="0.5" fill="currentColor" />
                      <circle cx="11" cy="9" r="0.5" fill="currentColor" />
                      <circle cx="14.5" cy="14.5" r="0.4" fill="currentColor" />
                      <circle cx="18" cy="14.5" r="0.4" fill="currentColor" />
                    </svg>
                  </div>
                  <div class="contact-channel-body">
                    <div class="contact-channel-label">微信</div>
                    <button
                      type="button"
                      class="contact-channel-value"
                      :title="'点击复制 ' + 'your-wechat-id'"
                      @click="copyContact('your-wechat-id', '微信号')"
                    >your-wechat-id</button>
                  </div>
                </li>
              </ul>

              <p class="contact-foot">
                反馈时请尽量描述使用场景与具体问题，附上截图更佳。
              </p>
            </div>

            <!-- 子页：submit（提交反馈） -->
            <div v-else class="modal-body">
              <FeedbackSubmitModal
                embedded
                @submitted="onSubmitted"
                @back="backToHome"
              />
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
    <!-- 使用情况弹窗（2026-09-14） -->
    <SubscriptionUsageModal v-if="showUsageModal" @close="closeUsageModal" />
    <!-- AI 模型设置弹窗 -->
    <LlmSettingsModal v-if="showLlmModal" @close="closeLlmModal" />
  </div>
</template>

<style scoped>
.wum-shell {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* —— 使用手册按钮 —— */
.wum-help {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: transparent;
  color: rgba(42, 40, 37, 0.6);
  border: 1px solid rgba(42, 40, 37, 0.18);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: 0.18s;
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
.wum-help svg {
  width: 16px;
  height: 16px;
}
.wum-help:hover {
  background: rgba(42, 40, 37, 0.9);
  color: rgba(250, 246, 236, 1);
  border-color: rgba(42, 40, 37, 0.9);
}

/* —— 用户头像 —— */
.wum-user {
  position: relative;
}

/* —— 订阅服务按钮 —— */
.wum-subscribe {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border: 1px solid rgba(42, 40, 37, 0.22);
  border-radius: 999px;
  background: rgba(252, 249, 242, 0.7);
  color: rgba(42, 40, 37, 0.78);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  cursor: pointer;
  transition: background 0.18s, color 0.18s, border-color 0.18s,
              box-shadow 0.18s, transform 0.18s;
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
.wum-subscribe svg {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}
.wum-subscribe:hover {
  background: rgba(42, 40, 37, 0.92);
  color: rgba(252, 249, 242, 1);
  border-color: rgba(42, 40, 37, 0.92);
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(20, 22, 28, 0.18);
}
.wum-subscribe:active { transform: translateY(0); }
@media (max-width: 520px) {
  .wum-subscribe-text { display: none; }
  .wum-subscribe {
    width: 36px;
    padding: 0;
    justify-content: center;
  }
}
.wum-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: rgba(42, 40, 37, 0.9);
  color: rgba(250, 246, 236, 1);
  font-family: 'DM Mono', monospace;
  font-weight: 700;
  font-size: 13px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  border: 1px solid rgba(42, 40, 37, 0.2);
  transition: 0.18s;
}
.wum-avatar::after {
  content: '▾';
  margin-left: 3px;
  font-size: 8px;
  opacity: 0.7;
}
.wum-avatar:hover {
  transform: scale(1.06);
  box-shadow: 0 0 0 4px rgba(42, 40, 37, 0.1);
}

/* —— 下拉菜单 —— */
.wum-menu {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  min-width: 220px;
  background: rgba(252, 249, 242, 0.97);
  border: 1px solid rgba(42, 40, 37, 0.9);
  border-radius: 10px;
  padding: 6px;
  box-shadow: 4px 4px 0 rgba(42, 40, 37, 0.9);
  z-index: 50;
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
}
.wum-head {
  padding: 10px 12px 12px;
  border-bottom: 1px solid rgba(42, 40, 37, 0.08);
  margin-bottom: 4px;
}
.wum-head-label {
  font-family: 'DM Mono', monospace;
  font-size: 9px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: rgba(42, 40, 37, 0.5);
  margin-bottom: 4px;
}
.wum-head-email {
  font-family: 'DM Mono', monospace;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.9);
  font-weight: 600;
  word-break: break-all;
}

/* —— 2026-09-04：当前订阅档位卡片 —— */
.wum-plan {
  margin: 6px 6px 8px;
  padding: 12px 14px 12px;
  border: 1px solid rgba(42, 40, 37, 0.12);
  border-radius: 8px;
  background: rgba(252, 249, 242, 0.55);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.wum-plan-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.wum-plan-label {
  font-family: 'DM Mono', monospace;
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: rgba(42, 40, 37, 0.5);
  font-weight: 700;
}
.wum-plan-tag {
  display: inline-block;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid currentColor;
  white-space: nowrap;
}
/* 各档位颜色：永久档红、月卡青、周卡灰、体验橙、免费黑 */
.wum-plan-tag--free {
  color: rgba(42, 40, 37, 0.7);
  background: rgba(42, 40, 37, 0.05);
}
.wum-plan-tag--trial {
  color: #f97316;
  background: rgba(249, 115, 22, 0.08);
}
.wum-plan-tag--9 {
  color: #6b7280;
  background: rgba(107, 114, 128, 0.08);
}
.wum-plan-tag--19 {
  color: #0891b2;
  background: rgba(8, 145, 178, 0.08);
}
.wum-plan-tag--99 {
  color: #dc2626;
  background: rgba(220, 38, 38, 0.08);
}
.wum-plan-meta {
  display: flex;
  align-items: center;
  gap: 6px;
}
.wum-plan-meta-text {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.72);
}
.wum-plan-meta-text strong {
  font-weight: 700;
  color: var(--ink, #1a1a1a);
  margin: 0 2px;
}
.wum-plan-meta-text--expired {
  color: #dc2626;
  font-weight: 600;
}
.wum-plan-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}
/* —— 2026-09-14：查看使用情况（次级按钮） —— */
.wum-plan-usage {
  align-self: flex-start;
  padding: 6px 14px;
  border: 1px solid rgba(42, 40, 37, 0.3);
  background: transparent;
  color: rgba(42, 40, 37, 0.78);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s, border-color 0.15s, transform 0.15s;
  white-space: nowrap;
}
.wum-plan-usage:hover {
  background: rgba(42, 40, 37, 0.08);
  border-color: rgba(42, 40, 37, 0.6);
  transform: translateY(-1px);
}
.wum-plan-cta {
  margin-top: 4px;
  align-self: flex-start;
  padding: 6px 14px;
  border: 1px solid rgba(42, 40, 37, 0.9);
  background: rgba(42, 40, 37, 0.92);
  color: rgba(252, 249, 242, 1);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s, transform 0.15s;
  white-space: nowrap;
}
.wum-plan-cta:hover {
  background: var(--accent, #0891b2);
  border-color: var(--accent, #0891b2);
  transform: translateY(-1px);
}
.wum-plan-cta:active { transform: translateY(0); }
.wum-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 12px;
  border: none;
  background: transparent;
  border-radius: 6px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  color: rgba(42, 40, 37, 0.85);
  cursor: pointer;
  transition: background 0.14s;
  text-align: left;
}
.wum-item:hover {
  background: rgba(42, 40, 37, 0.06);
}
.wum-item.danger {
  color: #dc2626;
}
.wum-item.danger:hover {
  background: rgba(220, 38, 38, 0.08);
}
.wum-item svg {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  color: rgba(42, 40, 37, 0.4);
}
.wum-item:hover svg {
  color: rgba(42, 40, 37, 0.8);
}
.wum-item.danger svg {
  color: #dc2626;
}
.wum-llm-badge {
  margin-left: auto;
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid rgba(42, 40, 37, 0.2);
  color: rgba(42, 40, 37, 0.65);
  background: rgba(42, 40, 37, 0.04);
}
.wum-llm-badge.is-custom {
  color: #0891b2;
  border-color: rgba(8, 145, 178, 0.35);
  background: rgba(8, 145, 178, 0.08);
  font-weight: 600;
}
.wum-divider {
  height: 1px;
  background: rgba(42, 40, 37, 0.08);
  margin: 4px 0;
}

/* —— 下拉动画 —— */
.wum-dropdown-enter-active,
.wum-dropdown-leave-active {
  transition: opacity 0.15s, transform 0.15s;
}
.wum-dropdown-enter-from,
.wum-dropdown-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* —— 修改密码弹窗（复用全局样式） —— */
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
  background: var(--bg, #faf9f6);
  border: 1px solid var(--ink, #1a1a1a);
  box-shadow: 8px 8px 0 var(--ink, #1a1a1a);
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
  color: var(--ink, #1a1a1a);
  margin: 0;
}
.modal-close {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line, #e8e8ea);
  background: var(--bg, #faf9f6);
  color: var(--ink, #1a1a1a);
  cursor: pointer;
  font-size: 14px;
  font-family: var(--font-mono, monospace);
  transition: 0.18s;
}
.modal-close:hover {
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
}
.modal-body {
  margin-bottom: 20px;
}
.form-group {
  margin-bottom: 16px;
}
.form-label {
  display: block;
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted, #aaa);
  margin-bottom: 8px;
  font-weight: 700;
}
.input-paper {
  width: 100%;
  background: transparent;
  border: 1px solid var(--line, #e8e8ea);
  border-radius: 4px;
  padding: 12px 14px;
  color: var(--ink, #1a1a1a);
  font-family: var(--font-body, sans-serif);
  font-size: 14px;
  outline: none;
  transition: border-color 0.2s, background 0.2s;
  box-sizing: border-box;
}
.input-paper:focus {
  border-color: var(--accent, #0891b2);
  background: #fffaf2;
}
.input-paper::placeholder {
  color: var(--muted, #aaa);
}
.error-message {
  color: var(--accent, #dc2626);
  font-family: var(--font-mono, monospace);
  font-size: 12px;
  margin-top: 4px;
}
.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.modal-foot .btn {
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  font-weight: 700;
  padding: 8px 16px;
  border-radius: 999px;
  border: 1px solid var(--ink, #1a1a1a);
  cursor: pointer;
  transition: 0.18s;
}
.modal-foot .btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.modal-foot .btn-ghost-line {
  background: var(--bg, #fff);
  color: var(--ink, #1a1a1a);
}
.modal-foot .btn-ghost-line:hover {
  background: var(--line, #e8e8ea);
}
.modal-foot .btn-primary {
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
}
.modal-foot .btn-primary:hover:not(:disabled) {
  background: var(--accent, #0891b2);
  border-color: var(--accent, #0891b2);
}
.modal-foot .arrow {
  font-family: var(--font-display, serif);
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

/* ============================================================
   2026-09-08：反馈与联系按钮 + 弹窗
   ============================================================ */

/* —— 顶部反馈与联系按钮 —— */
.wum-contact {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border: 1px solid rgba(42, 40, 37, 0.22);
  border-radius: 999px;
  background: rgba(252, 249, 242, 0.7);
  color: rgba(42, 40, 37, 0.78);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  cursor: pointer;
  transition: background 0.18s, color 0.18s, border-color 0.18s,
              box-shadow 0.18s, transform 0.18s;
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
.wum-contact svg {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}
.wum-contact:hover {
  background: rgba(42, 40, 37, 0.92);
  color: rgba(252, 249, 242, 1);
  border-color: rgba(42, 40, 37, 0.92);
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(20, 22, 28, 0.18);
}
.wum-contact:active { transform: translateY(0); }
@media (max-width: 520px) {
  .wum-contact-text { display: none; }
  .wum-contact {
    width: 36px;
    padding: 0;
    justify-content: center;
  }
}

/* —— 反馈与联系 弹窗容器 —— */
.modal-contact {
  max-width: 540px;
}

/* —— 弹窗正文 —— */
.contact-lead {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 14px;
  line-height: 1.75;
  color: rgba(42, 40, 37, 0.85);
  margin: 0 0 18px;
}
.contact-lead strong {
  color: var(--ink, #1a1a1a);
  font-weight: 700;
}
.contact-reward {
  font-weight: 600;
  color: #d97706;
  background: rgba(217, 119, 6, 0.08);
  padding: 0 4px;
  border-radius: 3px;
}

/* —— 两个动作入口 —— */
.contact-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 18px;
}
.contact-action {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 14px 16px;
  width: 100%;
  border: 1px solid var(--line, #e8e8ea);
  border-radius: 10px;
  background: rgba(252, 249, 242, 0.65);
  font-family: 'Noto Sans SC', sans-serif;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.18s, background 0.18s, transform 0.18s;
}
.contact-action:hover {
  border-color: rgba(42, 40, 37, 0.45);
  background: rgba(252, 249, 242, 0.95);
  transform: translateY(-1px);
}
.contact-action-icon {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: rgba(8, 145, 178, 0.1);
  color: var(--accent, #0891b2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.contact-action-icon svg {
  width: 18px;
  height: 18px;
}
.contact-action-body {
  flex: 1;
  min-width: 0;
}
.contact-action-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  margin-bottom: 2px;
}
.contact-action-sub {
  font-size: 12px;
  color: var(--muted, #aaa);
}
.contact-action-arrow {
  color: var(--muted, #aaa);
  font-size: 18px;
  flex-shrink: 0;
  transition: transform 0.18s, color 0.18s;
}
.contact-action:hover .contact-action-arrow {
  transform: translateX(3px);
  color: var(--ink, #1a1a1a);
}

/* —— 分隔线 —— */
.contact-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 4px 0 14px;
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted, #aaa);
  font-weight: 700;
}
.contact-divider::before,
.contact-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: rgba(42, 40, 37, 0.08);
}

/* —— 联系方式列表 —— */
.contact-channels {
  list-style: none;
  padding: 0;
  margin: 0 0 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.contact-channel {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--line, #e8e8ea);
  border-radius: 8px;
  background: rgba(252, 249, 242, 0.6);
  transition: border-color 0.18s, background 0.18s;
}
.contact-channel:hover {
  border-color: rgba(42, 40, 37, 0.35);
  background: rgba(252, 249, 242, 0.9);
}
.contact-channel-icon {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: rgba(42, 40, 37, 0.06);
  color: rgba(42, 40, 37, 0.75);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.contact-channel-icon svg {
  width: 16px;
  height: 16px;
}
.contact-channel-body {
  flex: 1;
  min-width: 0;
}
.contact-channel-label {
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted, #aaa);
  margin-bottom: 3px;
  font-weight: 700;
}
.contact-channel-value {
  background: transparent;
  border: none;
  padding: 0;
  font-family: var(--font-mono, 'DM Mono', monospace);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  cursor: pointer;
  text-align: left;
  transition: color 0.15s;
  word-break: break-all;
}
.contact-channel-value:hover {
  color: var(--accent, #0891b2);
  text-decoration: underline;
  text-underline-offset: 3px;
}

.contact-foot {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: var(--muted, #aaa);
  line-height: 1.7;
  margin: 0;
  padding: 10px 12px;
  background: rgba(42, 40, 37, 0.04);
  border-radius: 6px;
  border-left: 3px solid var(--accent, #0891b2);
}
</style>
