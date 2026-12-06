<script setup lang="ts">
/**
 * SubscriptionUsageModal — 当前订阅使用情况弹窗（2026-09-14）
 *
 * 从 WallUserMenu「当前订阅」卡片的「查看使用情况」入口打开。
 * 数据来自 GET /api/v1/subscription/usage（登录态）：
 *   - 付费档：各功能当日 used/limit（每日北京时间 0:00 重置）+ LLM 全局配额
 *   - free / 过期用户：累计额度（mode='total'），匹配类 limit=0 表示不可用
 */
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import axios from 'axios'

const emit = defineEmits<{
  (e: 'close'): void
}>()

interface FeatureUsage {
  kind: string
  used: number
  limit: number
}
interface UsageResponse {
  plan: string
  plan_expires: string | null
  mode: 'daily' | 'total'
  features: FeatureUsage[]
  llm: { used: number; limit: number }
}

const loading = ref(true)
const loadError = ref<string | null>(null)
const usage = ref<UsageResponse | null>(null)

// kind → 中文展示名
const KIND_LABELS: Record<string, string> = {
  resume_upload: '简历上传',
  guided_generate: '从 0 生成简历',
  matching_jd: '岗位匹配',
  analysis_message: '简历分析对话',
}

const PLAN_LABELS: Record<string, string> = {
  free: '免费档',
  trial: '当天体验',
  '9': '体验周卡',
  '19': '标准月卡',
  '99': '永久档',
}

const planLabel = computed(() => {
  const p = usage.value?.plan || 'free'
  return PLAN_LABELS[p] || p
})

/** 到期文案：99 → 永久有效；其余显示日期 */
const expiresText = computed(() => {
  const exp = usage.value?.plan_expires
  if (!exp) {
    return usage.value?.plan === '99' ? '永久有效' : '—'
  }
  const d = new Date(exp)
  if (isNaN(d.getTime())) return exp
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
})

/** 展示用功能列表：把 LLM 全局调用也并入列表尾部 */
const displayItems = computed(() => {
  if (!usage.value) return []
  const items = usage.value.features.map(f => ({
    kind: f.kind,
    label: KIND_LABELS[f.kind] || f.kind,
    used: f.used,
    limit: f.limit,
  }))
  items.push({
    kind: 'llm',
    label: 'AI 调用（全部功能）',
    used: usage.value.llm.used,
    limit: usage.value.llm.limit,
  })
  return items
})

function pct(used: number, limit: number): number {
  if (limit <= 0) return 100
  return Math.min(100, Math.round((used / limit) * 100))
}

/** 每行右侧状态文案 */
function statusText(item: { used: number; limit: number }): string {
  if (item.limit <= 0) return '不可用'
  const remaining = Math.max(0, item.limit - item.used)
  return remaining > 0 ? `还剩 ${remaining} 次` : '已用完'
}

async function loadUsage() {
  loading.value = true
  loadError.value = null
  try {
    const res = await axios.get<UsageResponse>('/api/v1/subscription/usage', {
      timeout: 10000,
    })
    usage.value = res.data
  } catch {
    loadError.value = '使用情况加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function close() {
  emit('close')
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') close()
}

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  void loadUsage()
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="usage-modal">
      <div class="usage-mask" @click.self="close">
        <div class="usage-modal" role="dialog" aria-modal="true" aria-labelledby="usage-modal-title">
          <header class="usage-head">
            <div class="usage-head-left">
              <h2 id="usage-modal-title" class="usage-head-title">使用情况</h2>
              <span class="usage-head-plan" :class="`usage-head-plan--${usage?.plan || 'free'}`">
                {{ planLabel }}
              </span>
            </div>
            <button type="button" class="usage-close" aria-label="关闭" @click="close">✕</button>
          </header>

          <div class="usage-body">
            <div class="usage-plan-meta">
              <span>到期时间：{{ expiresText }}</span>
              <span class="usage-plan-mode">
                {{ usage?.mode === 'daily' ? '每日额度 · 北京时间 0:00 重置' : '累计额度（用完即止）' }}
              </span>
            </div>

            <div v-if="loading" class="usage-loading">加载中…</div>
            <div v-else-if="loadError" class="usage-error">
              {{ loadError }}
              <button type="button" class="usage-retry" @click="loadUsage">重试</button>
            </div>

            <ul v-else class="usage-list">
              <li v-for="item in displayItems" :key="item.kind" class="usage-item">
                <div class="usage-item-head">
                  <span class="usage-item-label">{{ item.label }}</span>
                  <span
                    class="usage-item-status"
                    :class="{
                      'usage-item-status--full': item.limit > 0 && item.used >= item.limit,
                      'usage-item-status--disabled': item.limit <= 0,
                    }"
                  >
                    {{ statusText(item) }}
                  </span>
                </div>
                <div class="usage-bar" :class="{ 'usage-bar--disabled': item.limit <= 0 }">
                  <div
                    class="usage-bar-fill"
                    :class="{ 'usage-bar-fill--full': item.limit > 0 && item.used >= item.limit }"
                    :style="{ width: pct(item.used, item.limit) + '%' }"
                  ></div>
                </div>
                <div class="usage-item-nums">
                  已使用 <strong>{{ item.used }}</strong> / {{ item.limit > 0 ? item.limit : '—' }}
                </div>
              </li>
            </ul>
          </div>

          <footer class="usage-foot">
            <span class="usage-foot-hint">额度不足？升级套餐获取更多额度</span>
            <button type="button" class="usage-foot-ok" @click="close">知道了</button>
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.usage-mask {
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
.usage-modal {
  width: 100%;
  max-width: 480px;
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

.usage-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 22px;
  border-bottom: 1px solid rgba(42, 40, 37, 0.1);
}
.usage-head-left {
  display: flex;
  align-items: center;
  gap: 10px;
}
.usage-head-mark {
  font-size: 16px;
}
.usage-head-title {
  margin: 0;
  font-family: 'Noto Serif SC', serif;
  font-size: 18px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.92);
  letter-spacing: 0.02em;
}
.usage-head-plan {
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid currentColor;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11px;
  font-weight: 700;
  white-space: nowrap;
}
.usage-head-plan--free {
  color: rgba(42, 40, 37, 0.7);
  background: rgba(42, 40, 37, 0.05);
}
.usage-head-plan--trial {
  color: #f97316;
  background: rgba(249, 115, 22, 0.08);
}
.usage-head-plan--9 {
  color: #6b7280;
  background: rgba(107, 114, 128, 0.08);
}
.usage-head-plan--19 {
  color: #0891b2;
  background: rgba(8, 145, 178, 0.08);
}
.usage-head-plan--99 {
  color: #dc2626;
  background: rgba(220, 38, 38, 0.08);
}
.usage-close {
  width: 30px;
  height: 30px;
  border: 1px solid rgba(42, 40, 37, 0.2);
  background: transparent;
  color: rgba(42, 40, 37, 0.7);
  cursor: pointer;
  font-size: 13px;
  transition: 0.15s;
}
.usage-close:hover {
  background: rgba(42, 40, 37, 0.9);
  color: rgba(252, 249, 242, 1);
}

.usage-body {
  padding: 18px 22px;
  overflow-y: auto;
}
.usage-plan-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 14px;
  margin-bottom: 16px;
  border: 1px solid rgba(42, 40, 37, 0.12);
  border-radius: 8px;
  background: rgba(252, 249, 242, 0.6);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.75);
}
.usage-plan-mode {
  font-family: 'DM Mono', monospace;
  font-size: 10.5px;
  color: rgba(42, 40, 37, 0.55);
}

.usage-loading,
.usage-error {
  padding: 28px 0;
  text-align: center;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  color: rgba(42, 40, 37, 0.6);
}
.usage-error {
  color: #dc2626;
}
.usage-retry {
  margin-left: 8px;
  padding: 3px 10px;
  border: 1px solid rgba(42, 40, 37, 0.5);
  border-radius: 999px;
  background: transparent;
  color: rgba(42, 40, 37, 0.8);
  font-size: 11px;
  cursor: pointer;
}
.usage-retry:hover {
  background: rgba(42, 40, 37, 0.9);
  color: rgba(252, 249, 242, 1);
}

.usage-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.usage-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.usage-item-label {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.88);
}
.usage-item-status {
  font-family: 'DM Mono', monospace;
  font-size: 11px;
  color: rgba(42, 40, 37, 0.6);
}
.usage-item-status--full {
  color: #dc2626;
  font-weight: 700;
}
.usage-item-status--disabled {
  color: rgba(42, 40, 37, 0.4);
}

.usage-bar {
  height: 8px;
  border-radius: 999px;
  background: rgba(42, 40, 37, 0.08);
  overflow: hidden;
}
.usage-bar--disabled {
  opacity: 0.5;
}
.usage-bar-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #0891b2, #22d3ee);
  transition: width 0.4s ease;
}
.usage-bar-fill--full {
  background: linear-gradient(90deg, #dc2626, #f87171);
}

.usage-item-nums {
  margin-top: 5px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.55);
}
.usage-item-nums strong {
  color: rgba(42, 40, 37, 0.9);
  font-weight: 700;
}

.usage-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 22px;
  border-top: 1px solid rgba(42, 40, 37, 0.1);
}
.usage-foot-hint {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.5);
}
.usage-foot-ok {
  padding: 7px 18px;
  border: 1px solid rgba(42, 40, 37, 0.9);
  background: rgba(42, 40, 37, 0.92);
  color: rgba(252, 249, 242, 1);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 12px;
  font-weight: 600;
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s, transform 0.15s;
}
.usage-foot-ok:hover {
  background: #0891b2;
  border-color: #0891b2;
  transform: translateY(-1px);
}

.usage-modal-enter-active,
.usage-modal-leave-active {
  transition: opacity 0.2s;
}
.usage-modal-enter-active .usage-modal,
.usage-modal-leave-active .usage-modal {
  transition: transform 0.22s cubic-bezier(0.2, 0.7, 0.2, 1), opacity 0.22s;
}
.usage-modal-enter-from,
.usage-modal-leave-to {
  opacity: 0;
}
.usage-modal-enter-from .usage-modal,
.usage-modal-leave-to .usage-modal {
  transform: translateY(10px) scale(0.98);
  opacity: 0;
}
</style>
