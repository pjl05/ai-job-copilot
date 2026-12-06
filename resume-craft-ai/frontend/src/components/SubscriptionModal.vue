<script setup lang="ts">
/**
 * SubscriptionModal — 订阅服务弹窗
 *
 * 2026-09-03：
 *   - 4 个付费套餐（trial / 9 / 19 / 99），从后端 GET /api/v1/subscription/plans 拉取
 *   - 1 元当天体验档（trial）每位用户仅可购买 1 次（后端按 has_used_trial_plan 守护）；
 *     已购买过 trial 档的用户，弹窗对该用户隐藏 trial 档
 *   - 订单号简化为后 6 位数字（前端校验纯数字 / 6 位，后端兜底取末 6 位）
 *
 * 套餐展示字段从后端返回，前端不再硬编码。每张卡片含：
 *   - 套餐标题 / 价格 / 副标题
 *   - 付款后私信开通（统一说明）
 *   - 包含权益（配额明细）
 *   - 9.9 永久服务额外带「意见激励」备注；trial 档带「成本说明」备注
 *   - 扫码联系 / 付款二维码
 *
 * 暴露事件：
 *   - close：关闭弹窗
 */
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import axios from 'axios'
import { useAuthStore } from '@/stores/auth'

const emit = defineEmits<{
  (e: 'close'): void
}>()

export interface SubscriptionPlan {
  /** 套餐代号（trial / 9 / 19 / 99） */
  code: string
  /** 套餐标题 */
  planName: string
  /** 副标题 */
  subtitle: string
  /** 价格文本，如「¥9.9 / 7 天」 */
  price: string
  /** 卡片强调色 */
  accent: string
  /** 是否推荐（高亮徽标） */
  recommended?: boolean
  /** 通用文案（顺序展示） */
  serviceItems: string[]
  /** 包含权益（配额明细） */
  quotaItems: string[]
  /** 备注（trial 档带成本说明；99 档带意见激励） */
  rewardNote?: string
  /** 二维码图片地址 */
  qrCodeUrl: string
  /** 2026-09-13：trial 档已使用 → 置灰 + 禁止开通（不再隐藏卡片） */
  disabled?: boolean
}

interface PlansResponse {
  email: string
  has_account: boolean
  used_trial: boolean
  current_plan: string
  plan_expires: string | null
  plans: SubscriptionPlan[]
}

const maskRef = ref<HTMLElement | null>(null)
const auth = useAuthStore()

// ====== 套餐列表（从后端拉；已用 trial 档带 disabled 标记置灰）======
const plans = ref<SubscriptionPlan[]>([])
const plansLoading = ref(false)
const plansError = ref<string | null>(null)
const currentPlan = ref<string>('free')

async function loadPlans() {
  const email = auth.user?.email?.trim()
  if (!email) {
    // 未登录用户：直接从 catalog 拉一份兜底（后端 list_available_plans
    // 在 user is None 时也会返回全部套餐，但前端传 email=空字符串时
    // FastAPI Query 校验会 422；为保险起见这里给个空回退）
    plans.value = []
    plansError.value = '请先登录后查看订阅套餐'
    return
  }
  plansLoading.value = true
  plansError.value = null
  try {
    const res = await axios.get<PlansResponse>(
      '/api/v1/subscription/plans',
      { params: { email }, timeout: 10000 }
    )
    plans.value = res.data.plans || []
    currentPlan.value = res.data.current_plan || 'free'
  } catch (err: any) {
    plansError.value = '套餐列表加载失败，请稍后重试'
  } finally {
    plansLoading.value = false
  }
}

// ====== 状态机：step1 套餐列表 / step2 开通表单 / step3 开通成功 ======
type Step = 'list' | 'form' | 'success'
const step = ref<Step>('list')
const activePlan = ref<SubscriptionPlan | null>(null)

// 开通表单
const submitEmail = ref('')
const submitOrderNo = ref('')
const submitPlanCode = ref<string>('') // 与 activePlan.code 同步
const submitting = ref(false)
const alertMsg = ref<{ type: 'ok' | 'err'; text: string } | null>(null)
const successInfo = ref<{ plan: string; orderId: string; expires: string | null } | null>(null)

function openForm(plan: SubscriptionPlan) {
  // 2026-09-13：已使用 trial 档的卡片不可进入开通表单（按钮已禁用，此处兜底）
  if (plan.disabled) return
  activePlan.value = plan
  submitPlanCode.value = plan.code
  // 邮箱优先用当前登录用户的；表单上展示但允许改（支持帮家人开通的边缘场景）
  submitEmail.value = auth.user?.email?.trim() || ''
  submitOrderNo.value = ''
  alertMsg.value = null
  step.value = 'form'
}

function backToList() {
  step.value = 'list'
  alertMsg.value = null
  activePlan.value = null
}

function close() {
  emit('close')
}

/** 点击遮罩关闭 */
function onMaskClick(e: MouseEvent) {
  if (e.target === maskRef.value) close()
}

/** ESC 关闭 */
function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    if (step.value === 'list') close()
    else if (step.value === 'form') backToList()
    // step3 不响应 ESC，强制用户点「我已了解」
  }
}

/** 订单号校验：取数字末 6 位。用于前端 onInput 即时规范化。 */
function normalizeOrderNo(raw: string): string {
  const digits = (raw || '').replace(/\D/g, '')
  return digits.slice(-6)
}

function onOrderNoInput(e: Event) {
  const target = e.target as HTMLInputElement
  const normalized = normalizeOrderNo(target.value)
  // 2026-09-03 bugfix：之前只在 normalized !== target.value 时才赋值，
  // 导致纯数字输入（如直接输入 123456）时 submitOrderNo 永远为空，
  // submitActivate 在 !orderNo 处直接 return，按钮「无反应」。
  // 修复：无论是否需要修正 input 框，都要同步更新 submitOrderNo。
  if (target.value !== normalized) {
    target.value = normalized
  }
  submitOrderNo.value = normalized
}

async function submitActivate() {
  alertMsg.value = null
  const email = submitEmail.value.trim()
  const orderNo = normalizeOrderNo(submitOrderNo.value)
  // 2026-09-03 bugfix：原本 !email || !orderNo 时直接 return（静默失败），
  // 现在给出明确错误提示，避免用户「点了没反应」无法定位原因。
  if (!email) {
    alertMsg.value = { type: 'err', text: '请填写 FResume 注册邮箱' }
    return
  }
  if (!orderNo) {
    alertMsg.value = { type: 'err', text: '请填写订单号末 6 位数字' }
    return
  }
  submitting.value = true
  try {
    const res = await axios.post(
      '/api/v1/subscription/submit',
      {
        email,
        plan: submitPlanCode.value,
        order_no: orderNo,
      },
      { timeout: 15000 }
    )
    successInfo.value = {
      plan: res.data.plan,
      orderId: res.data.order_id,
      expires: res.data.plan_expires,
    }
    // 成功后立即刷新套餐列表（trial 档会被隐藏）
    await loadPlans()
    // 2026-09-13：同步刷新 authStore 用户信息（plan/plan_expires/is_trial），
    // 使头像菜单「当前订阅」立即显示最新档位，无需重新登录。
    try {
      await auth.refreshUser()
    } catch {
      // 刷新失败不阻塞开通成功流程
    }
    step.value = 'success'
  } catch (err: any) {
    const body = err.response?.data ?? {}
    const code: string = body.code || ''
    const map: Record<string, string> = {
      email_not_registered: '该邮箱尚未在 FResume 注册，请先注册账号后再开通',
      duplicate_order_no: `订单号已被使用（${body.message || ''}）`,
      trial_already_used: '1 元体验档每位用户仅可购买 1 次',
      already_subscribed_same_plan: '您已是当前档位用户，无需重复开通',
      invalid_plan: '套餐档位错误',
      invalid_order_no: '订单号格式不正确（请填写订单号末 6 位数字）',
      account_disabled: '账号已被禁用，无法开通',
    }
    alertMsg.value = {
      type: 'err',
      text: map[code] || body.message || `提交失败（HTTP ${err.response?.status || '?'}）`,
    }
  } finally {
    submitting.value = false
  }
}

function fmtDate(iso: string | null) {
  if (!iso) return '永久有效'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

// step3 成功页：根据 successInfo.plan 解析对应套餐的展示名
const activeSuccessPlanName = computed(() => {
  if (!successInfo.value) return ''
  const found = plans.value.find(p => p.code === successInfo.value!.plan)
  return found ? found.planName : successInfo.value!.plan
})

// 2026-09-13：表单 select 展示全部套餐；已用 trial 以禁用选项呈现（不再过滤掉）

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  void loadPlans()
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="sub-modal">
      <div ref="maskRef" class="sub-mask" @click="onMaskClick">
        <div class="sub-modal" role="dialog" aria-modal="true" aria-labelledby="sub-modal-title">
          <!-- ====== step1 套餐列表 ====== -->
          <template v-if="step === 'list'">
            <header class="sub-head">
              <div class="sub-head-left">
                <span class="sub-head-mark">⚡</span>
                <h2 id="sub-modal-title" class="sub-head-title">订阅服务</h2>
                <span class="sub-head-sub">扫码付款后点击开通此套餐</span>
              </div>
              <button type="button" class="sub-close" aria-label="关闭" @click="close">✕</button>
            </header>

            <div class="sub-body">
              <div v-if="plansError" class="sub-plans-error">
                {{ plansError }}
                <button type="button" class="sub-plans-retry" @click="loadPlans">重试</button>
              </div>
              <div v-else-if="plansLoading && plans.length === 0" class="sub-plans-loading">
                套餐加载中…
              </div>
              <div v-else class="sub-grid">
                <article
                  v-for="p in plans"
                  :key="p.code"
                  class="sub-card"
                  :class="{ 'sub-card--featured': p.recommended, 'sub-card--disabled': p.disabled }"
                  :style="{ '--accent': p.accent }"
                >
                  <span v-if="p.disabled" class="sub-badge sub-badge--used">已使用</span>
                  <span v-else-if="p.recommended" class="sub-badge">强烈推荐</span>

                  <header class="sub-card-head">
                    <h3 class="sub-card-name">{{ p.planName }}</h3>
                    <div class="sub-card-price">{{ p.price }}</div>
                    <p class="sub-card-subtitle">{{ p.subtitle }}</p>
                  </header>

                  <ul v-if="p.serviceItems.length" class="sub-card-list">
                    <li v-for="(s, i) in p.serviceItems" :key="`s-${i}`" class="sub-card-item">
                      <span class="sub-card-dot"></span>
                      <span>{{ s }}</span>
                    </li>
                  </ul>

                  <p v-if="p.rewardNote" class="sub-card-reward">
                    {{ p.rewardNote }}
                  </p>

                  <div class="sub-card-quota">
                    <div class="sub-card-quota-label">包含权益</div>
                    <ul class="sub-card-quota-list">
                      <li v-for="(q, i) in p.quotaItems" :key="`q-${i}`">{{ q }}</li>
                    </ul>
                  </div>

                  <div v-if="p.qrCodeUrl" class="sub-card-qr">
                    <div class="sub-card-qr-img">
                      <img :src="p.qrCodeUrl" :alt="`${p.planName} 付款二维码`" />
                    </div>
                    <span class="sub-card-qr-caption">扫码联系 / 付款</span>
                  </div>
                  <div v-else class="sub-card-qr">
                    <span class="sub-card-qr-caption">开源自部署模式（未配置收款二维码）</span>
                  </div>

                  <!-- 开通按钮：已使用 trial 档禁用（置灰卡片不可订阅） -->
                  <button
                    type="button"
                    class="sub-card-activate"
                    :style="{ '--accent': p.accent }"
                    :disabled="p.disabled"
                    @click="openForm(p)"
                  >
                    {{ p.disabled ? '体验档已使用 · 不可重复开通' : '核对订单号并开通' }}
                  </button>
                </article>
              </div>
            </div>

            <footer class="sub-foot">
              <span class="sub-foot-hint">扫码付款 → 填写邮箱 + 订单号 → 立即开通</span>
              <button type="button" class="sub-foot-ok" @click="close">关闭</button>
            </footer>
          </template>

          <!-- ====== step2 开通表单 ====== -->
          <template v-else-if="step === 'form' && activePlan">
            <header class="sub-head">
              <div class="sub-head-left">
                <span class="sub-head-mark">⚡</span>
                <h2 class="sub-head-title">开通 · {{ activePlan.planName }}</h2>
                <span class="sub-head-sub">{{ activePlan.price }}</span>
              </div>
              <button type="button" class="sub-close" aria-label="关闭" @click="close">✕</button>
            </header>

            <div class="sub-body sub-form-body">
              <div v-if="alertMsg" class="sub-alert" :class="`sub-alert--${alertMsg.type}`">
                {{ alertMsg.text }}
              </div>

              <div class="sub-form-plan-tag" :style="{ '--accent': activePlan.accent }">
                <span>已选套餐</span>
                <strong>{{ activePlan.planName }} · {{ activePlan.price }}</strong>
              </div>

              <form class="sub-form" @submit.prevent="submitActivate">
                <div class="sub-form-row">
                  <p class="sub-form-label">套餐档位</p>
                  <select v-model="submitPlanCode" class="sub-form-select" required>
                    <option
                      v-for="p in plans"
                      :key="p.code"
                      :value="p.code"
                      :disabled="p.disabled"
                    >
                      {{ p.planName }} · {{ p.price }}{{ p.disabled ? '（已使用）' : '' }}
                    </option>
                  </select>
                </div>

                <div class="sub-form-row">
                  <p class="sub-form-label">FResume 注册邮箱</p>
                  <input
                    v-model="submitEmail"
                    type="email"
                    class="sub-form-input"
                    placeholder="you@example.com"
                    required
                    autocomplete="email"
                  />
                  <p class="sub-form-hint">邮箱必须已在 FResume 注册，未注册的邮箱会被拒。</p>
                </div>

                <div class="sub-form-row">
                  <p class="sub-form-label">闲鱼订单号（末 6 位数字）</p>
                  <input
                    :value="submitOrderNo"
                    @input="onOrderNoInput"
                    type="text"
                    inputmode="numeric"
                    pattern="\d{6}"
                    class="sub-form-input"
                    placeholder="例如 123456"
                    required
                    minlength="6"
                    maxlength="6"
                  />
                  <p class="sub-form-hint">只填订单号末尾的 6 位数字即可。</p>
                </div>

                <div class="sub-form-actions">
                  <button
                    type="button"
                    class="sub-form-btn sub-form-btn--ghost"
                    @click="backToList"
                  >
                    ← 返回套餐列表
                  </button>
                  <button
                    type="submit"
                    class="sub-form-btn sub-form-btn--primary"
                    :disabled="submitting"
                  >
                    {{ submitting ? '提交中...' : '立即开通' }}
                  </button>
                </div>
              </form>
            </div>
          </template>

          <!-- ====== step3 开通成功 ====== -->
          <template v-else-if="step === 'success' && successInfo">
            <header class="sub-head">
              <div class="sub-head-left">
                <span class="sub-head-mark">✅</span>
                <h2 class="sub-head-title">开通成功</h2>
                <span class="sub-head-sub">套餐已立即生效</span>
              </div>
              <button type="button" class="sub-close" aria-label="关闭" @click="close">✕</button>
            </header>

            <div class="sub-body sub-success-body">
              <div class="sub-success-icon">🎉</div>
              <h3 class="sub-success-title">
                已开通 {{ activeSuccessPlanName }}
              </h3>
              <p class="sub-success-line">
                到期时间：<strong>{{ fmtDate(successInfo.expires) }}</strong>
              </p>
              <p class="sub-success-line">
                工单号：<code>{{ successInfo.orderId }}</code>
              </p>
              <p class="sub-success-tip">
                请刷新页面或重新登录后即可使用套餐权益。
              </p>
              <div class="sub-form-actions">
                <button
                  type="button"
                  class="sub-form-btn sub-form-btn--ghost"
                  @click="backToList"
                >
                  返回套餐列表
                </button>
                <button
                  type="button"
                  class="sub-form-btn sub-form-btn--primary"
                  @click="close"
                >
                  我已了解
                </button>
              </div>
            </div>
          </template>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.sub-mask {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px 20px;
  background: rgba(10, 14, 26, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  overflow-y: auto;
}

.sub-modal {
  width: 100%;
  /* 2026-09-03：4 张套餐卡片一行展示，弹窗宽度 960 → 1100 让卡片更舒展 */
  max-width: 1100px;
  max-height: calc(100vh - 64px);
  display: flex;
  flex-direction: column;
  background: rgba(252, 249, 242, 0.99);
  border: 1px solid rgba(42, 40, 37, 0.92);
  border-radius: 16px;
  box-shadow:
    0 22px 60px rgba(0, 0, 0, 0.28),
    8px 8px 0 rgba(42, 40, 37, 0.92);
  overflow: hidden;
}

/* —— 顶部 —— */
.sub-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 20px 26px 16px;
  border-bottom: 1px solid rgba(42, 40, 37, 0.1);
  background: linear-gradient(180deg, rgba(252, 249, 242, 0.6), rgba(252, 249, 242, 0));
}
.sub-head-left {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-width: 0;
}
.sub-head-mark {
  font-size: 22px;
  line-height: 1;
}
.sub-head-title {
  margin: 0;
  font-family: 'Noto Serif SC', serif;
  font-size: 22px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.92);
  letter-spacing: 0.04em;
}
.sub-head-sub {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  color: rgba(42, 40, 37, 0.5);
  letter-spacing: 0.04em;
}
.sub-close {
  flex-shrink: 0;
  width: 32px;
  height: 32px;
  border: 1px solid rgba(42, 40, 37, 0.2);
  border-radius: 50%;
  background: transparent;
  color: rgba(42, 40, 37, 0.6);
  font-size: 14px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.sub-close:hover {
  background: rgba(42, 40, 37, 0.92);
  color: rgba(252, 249, 242, 1);
  border-color: rgba(42, 40, 37, 0.92);
}

/* —— 套餐网格 —— */
.sub-body {
  flex: 1;
  overflow-y: auto;
  padding: 22px 26px 18px;
}
.sub-grid {
  display: grid;
  /* 2026-09-03：订阅套餐固定一行 4 张卡片，不再 3+1 换行。
     小屏幕下缩小卡片宽度（min-width: 0）保证四列同时显示。 */
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.sub-plans-loading,
.sub-plans-error {
  padding: 32px 12px;
  text-align: center;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  color: rgba(42, 40, 37, 0.55);
}
.sub-plans-error {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  color: #c52121;
}
.sub-plans-retry {
  padding: 4px 14px;
  border-radius: 999px;
  border: 1px solid rgba(42, 40, 37, 0.25);
  background: #fff;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.78);
  cursor: pointer;
}
.sub-plans-retry:hover {
  background: rgba(42, 40, 37, 0.04);
}

/* —— 单张套餐卡 —— */
.sub-card {
  position: relative;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border: 1px solid rgba(42, 40, 37, 0.18);
  border-radius: 12px;
  padding: 16px 16px 14px;
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
  --accent: #0891b2;
}
.sub-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 4px;
  background: var(--accent);
  border-radius: 12px 12px 0 0;
}
.sub-card:hover {
  transform: translateY(-3px);
  box-shadow: 0 10px 24px rgba(20, 22, 28, 0.12);
  border-color: var(--accent);
}
.sub-card--featured {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent), 0 10px 24px rgba(20, 22, 28, 0.12);
}
/* —— 2026-09-13：已使用 trial 档卡片置灰（不可订阅） —— */
.sub-card--disabled {
  filter: grayscale(1);
  opacity: 0.55;
  background: rgba(42, 40, 37, 0.04);
  cursor: not-allowed;
}
.sub-card--disabled:hover {
  transform: none;
  box-shadow: none;
  border-color: rgba(42, 40, 37, 0.18);
}
.sub-card--disabled::before {
  background: rgba(42, 40, 37, 0.3);
}
.sub-badge--used {
  background: rgba(42, 40, 37, 0.55);
}
.sub-badge {
  position: absolute;
  top: 12px;
  right: 12px;
  padding: 3px 8px;
  background: var(--accent);
  color: #fff;
  font-family: 'DM Mono', monospace;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  border-radius: 999px;
}

.sub-card-head {
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px dashed rgba(42, 40, 37, 0.15);
}
.sub-card-name {
  margin: 0 0 6px;
  font-family: 'Noto Serif SC', serif;
  font-size: 16px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.92);
  letter-spacing: 0.02em;
  line-height: 1.3;
}
.sub-card-price {
  font-family: 'DM Mono', monospace;
  font-size: 14px;
  font-weight: 700;
  color: var(--accent);
  letter-spacing: 0.02em;
}
.sub-card-subtitle {
  margin: 6px 0 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  line-height: 1.5;
  color: rgba(42, 40, 37, 0.55);
}

.sub-card-list {
  list-style: none;
  margin: 0 0 12px;
  padding: 0;
}
.sub-card-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12.5px;
  line-height: 1.6;
  color: rgba(42, 40, 37, 0.82);
}
.sub-card-dot {
  flex-shrink: 0;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent);
  margin-top: 8px;
}

.sub-card-reward {
  margin: 0 0 12px;
  padding: 8px 10px;
  background: rgba(220, 38, 38, 0.06);
  border-left: 3px solid var(--accent);
  border-radius: 4px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--accent);
  font-weight: 600;
}

.sub-card-quota {
  margin-bottom: 14px;
  padding: 10px 12px;
  background: rgba(42, 40, 37, 0.04);
  border-radius: 8px;
  border: 1px solid rgba(42, 40, 37, 0.08);
}
.sub-card-quota-label {
  font-family: 'DM Mono', monospace;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--accent);
  margin-bottom: 4px;
}
.sub-card-quota-list {
  list-style: none;
  margin: 0;
  padding: 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  line-height: 1.7;
  color: rgba(42, 40, 37, 0.7);
}
.sub-card-quota-list li {
  padding-left: 10px;
  position: relative;
}
.sub-card-quota-list li::before {
  content: '·';
  position: absolute;
  left: 0;
  color: var(--accent);
  font-weight: 700;
}

/* —— 二维码 —— */
.sub-card-qr {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}
.sub-card-qr-img {
  width: 160px;
  height: 160px;
  border-radius: 6px;
  overflow: hidden;
  border: 1px solid rgba(42, 40, 37, 0.12);
  background: #fff;
}
.sub-card-qr-img img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
.sub-card-qr-placeholder {
  width: 100%;
  aspect-ratio: 1 / 1;
  border: 2px dashed rgba(42, 40, 37, 0.25);
  border-radius: 8px;
  background: repeating-linear-gradient(
    45deg,
    rgba(42, 40, 37, 0.04),
    rgba(42, 40, 37, 0.04) 10px,
    rgba(42, 40, 37, 0.07) 10px,
    rgba(42, 40, 37, 0.07) 20px
  );
  display: flex;
  align-items: center;
  justify-content: center;
}
.sub-card-qr-placeholder-inner {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 12px;
  text-align: center;
}
.sub-card-qr-icon {
  font-size: 26px;
  opacity: 0.6;
}
.sub-card-qr-text {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.6);
}
.sub-card-qr-hint {
  font-family: 'DM Mono', monospace;
  font-size: 10px;
  color: rgba(42, 40, 37, 0.4);
  letter-spacing: 0.06em;
}
.sub-card-qr-caption {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11px;
  color: rgba(42, 40, 37, 0.5);
  letter-spacing: 0.04em;
}

/* —— 开通按钮（卡片底部） —— */
.sub-card-activate {
  display: block;
  width: 100%;
  margin-top: 10px;
  padding: 10px 14px;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 8px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.06em;
  cursor: pointer;
  transition: filter 0.15s, transform 0.1s;
}
.sub-card-activate:hover { filter: brightness(1.08); }
.sub-card-activate:active { transform: translateY(1px); }
/* 2026-09-13：已使用 trial 档 → 开通按钮禁用态 */
.sub-card-activate:disabled {
  background: rgba(42, 40, 37, 0.25);
  cursor: not-allowed;
  filter: none;
}
.sub-card-activate:disabled:hover { filter: none; }

/* —— step2 / step3 通用 —— */
.sub-form-body,
.sub-success-body {
  padding: 28px 32px;
}
.sub-alert {
  padding: 10px 14px;
  border-radius: 6px;
  margin-bottom: 16px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  line-height: 1.6;
}
.sub-alert--ok  { background: rgba(30, 122, 77, 0.1);  color: #1e7a4d; border-left: 3px solid #1e7a4d; }
.sub-alert--err { background: rgba(197, 33, 33, 0.08); color: #c52121; border-left: 3px solid #c52121; }

.sub-form-plan-tag {
  --accent: #0891b2;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  margin-bottom: 20px;
  background: rgba(0, 0, 0, 0.03);
  border-left: 3px solid var(--accent);
  border-radius: 4px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
}
.sub-form-plan-tag strong { color: var(--accent); }

.sub-form-row { margin-bottom: 18px; }
.sub-form-label {
  font-family: 'DM Mono', monospace;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: rgba(42, 40, 37, 0.55);
  margin: 0 0 6px;
}
.sub-form-input,
.sub-form-select {
  width: 100%;
  padding: 11px 13px;
  border: 1px solid rgba(42, 40, 37, 0.18);
  border-radius: 6px;
  background: #fff;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 14px;
  color: rgba(42, 40, 37, 0.92);
  outline: none;
  transition: border-color 0.15s, background 0.15s;
  box-sizing: border-box;
}
.sub-form-input:focus,
.sub-form-select:focus {
  border-color: rgba(220, 38, 38, 0.6);
  background: #fffaf2;
}
.sub-form-hint {
  margin: 6px 0 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.5);
  line-height: 1.5;
}

.sub-form-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-top: 22px;
}
.sub-form-btn {
  padding: 10px 22px;
  border-radius: 6px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  cursor: pointer;
  border: 1px solid transparent;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.sub-form-btn--ghost {
  background: transparent;
  color: rgba(42, 40, 37, 0.7);
  border-color: rgba(42, 40, 37, 0.25);
}
.sub-form-btn--ghost:hover {
  background: rgba(42, 40, 37, 0.05);
  color: rgba(42, 40, 37, 0.92);
}
.sub-form-btn--primary {
  background: rgba(42, 40, 37, 0.92);
  color: #fff;
}
.sub-form-btn--primary:hover:not(:disabled) {
  background: rgba(220, 38, 38, 0.95);
}
.sub-form-btn--primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* —— 成功页 —— */
.sub-success-body { text-align: center; }
.sub-success-icon {
  font-size: 56px;
  line-height: 1;
  margin-bottom: 12px;
}
.sub-success-title {
  margin: 0 0 18px;
  font-family: 'Noto Serif SC', serif;
  font-size: 20px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.92);
}
.sub-success-line {
  margin: 6px 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13.5px;
  color: rgba(42, 40, 37, 0.78);
}
.sub-success-line strong { color: #1e7a4d; }
.sub-success-line code {
  font-family: 'DM Mono', monospace;
  font-size: 12px;
  background: rgba(42, 40, 37, 0.06);
  padding: 2px 8px;
  border-radius: 4px;
}
.sub-success-tip {
  margin: 18px 0 0;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.5);
}
.sub-success-body .sub-form-actions {
  justify-content: center;
  gap: 16px;
}

/* —— 底部 —— */
.sub-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 26px 16px;
  border-top: 1px solid rgba(42, 40, 37, 0.1);
  background: rgba(42, 40, 37, 0.02);
}
.sub-foot-hint {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.55);
}
.sub-foot-ok {
  padding: 8px 22px;
  background: rgba(42, 40, 37, 0.92);
  color: rgba(252, 249, 242, 1);
  border: none;
  border-radius: 999px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  cursor: pointer;
  transition: background 0.15s, transform 0.15s;
}
.sub-foot-ok:hover {
  background: rgba(220, 38, 38, 0.95);
  transform: translateY(-1px);
}
.sub-foot-ok:active { transform: translateY(0); }

/* —— 出现动画 —— */
.sub-modal-enter-active,
.sub-modal-leave-active {
  transition: opacity 0.22s ease;
}
.sub-modal-enter-active .sub-modal,
.sub-modal-leave-active .sub-modal {
  transition: transform 0.26s cubic-bezier(0.34, 1.4, 0.64, 1), opacity 0.22s ease;
}
.sub-modal-enter-from,
.sub-modal-leave-to {
  opacity: 0;
}
.sub-modal-enter-from .sub-modal,
.sub-modal-leave-to .sub-modal {
  opacity: 0;
  transform: translateY(12px) scale(0.96);
}

/* —— 响应式 —— */
@media (max-width: 880px) {
  .sub-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 600px) {
  .sub-grid {
    grid-template-columns: 1fr;
  }
  .sub-head-title { font-size: 18px; }
  .sub-head-sub { display: none; }
}
@media (max-width: 480px) {
  .sub-mask { padding: 16px 12px; }
  .sub-head, .sub-body, .sub-foot { padding-left: 16px; padding-right: 16px; }
}
</style>
