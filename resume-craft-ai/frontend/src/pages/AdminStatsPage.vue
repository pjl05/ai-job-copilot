<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue'
import adminAxios from '@/utils/adminAxios'

interface TodayStats {
  page_views: number
  demo_logins: number
  demo_unique_users: number
}

interface DailyItem {
  date: string
  page_views: number
  demo_logins: number
  demo_unique_users: number
}

const today = ref<TodayStats>({ page_views: 0, demo_logins: 0, demo_unique_users: 0 })
const daily = ref<DailyItem[]>([])
const loadingToday = ref(false)
const loadingDaily = ref(false)
const lastUpdated = ref('')
let timer: number | undefined

const CHART_W = 800
const CHART_H = 200
const CHART_PAD = 20  // top padding so peaks don't clip

function buildPath(items: DailyItem[], key: 'page_views' | 'demo_logins' | 'demo_unique_users') {
  if (items.length === 0) return ''
  const max = Math.max(1, ...items.map(it => it[key]))
  const usableH = CHART_H - CHART_PAD
  const stepX = items.length > 1 ? CHART_W / (items.length - 1) : 0
  return items.map((it, i) => {
    const x = i * stepX
    const y = usableH - (it[key] / max) * usableH
    return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}

function buildArea(items: DailyItem[], key: 'page_views' | 'demo_logins' | 'demo_unique_users') {
  if (items.length === 0) return ''
  const max = Math.max(1, ...items.map(it => it[key]))
  const usableH = CHART_H - CHART_PAD
  const stepX = items.length > 1 ? CHART_W / (items.length - 1) : 0
  const top = items.map((it, i) => {
    const x = i * stepX
    const y = usableH - (it[key] / max) * usableH
    return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
  return `${top} L${CHART_W.toFixed(1)},${usableH.toFixed(1)} L0,${usableH.toFixed(1)} Z`
}

const pageViewsPath = computed(() => buildPath(daily.value, 'page_views'))
const pageViewsArea = computed(() => buildArea(daily.value, 'page_views'))
const demoLoginsPath = computed(() => buildPath(daily.value, 'demo_logins'))
const demoLoginsArea = computed(() => buildArea(daily.value, 'demo_logins'))

const xLabels = computed(() => {
  if (daily.value.length === 0) return []
  const out: { x: number; label: string }[] = []
  const step = Math.ceil(daily.value.length / 6)
  daily.value.forEach((it, i) => {
    if (i % step === 0 || i === daily.value.length - 1) {
      const x = daily.value.length > 1 ? (i * CHART_W) / (daily.value.length - 1) : 0
      out.push({ x, label: it.date.slice(5) })
    }
  })
  return out
})

async function loadToday() {
  loadingToday.value = true
  try {
    const res = await adminAxios.get('/admin/stats/today')
    today.value = res.data
    lastUpdated.value = new Date().toLocaleTimeString()
  } catch (err) {
    console.error('Failed to load today stats:', err)
  } finally {
    loadingToday.value = false
  }
}

async function loadDaily() {
  loadingDaily.value = true
  try {
    const res = await adminAxios.get('/admin/stats/daily', { params: { days: 30 } })
    daily.value = res.data.items || []
  } catch (err) {
    console.error('Failed to load daily stats:', err)
    daily.value = []
  } finally {
    loadingDaily.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadToday(), loadDaily()])
  // Auto-refresh today's real-time numbers every 30s.
  timer = window.setInterval(loadToday, 30000)
})

onUnmounted(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1 class="page-title">访问统计</h1>
        <p class="page-subtitle">项目打开次数 / 测试账号使用情况</p>
      </div>
      <div class="header-right">
        <span v-if="lastUpdated" class="updated mono">更新于 {{ lastUpdated }}</span>
        <button class="btn small" :disabled="loadingToday" @click="loadToday">刷新</button>
      </div>
    </div>

    <div class="cards">
      <div class="card">
        <div class="card-label">今日访问数</div>
        <div class="card-value">{{ today.page_views }}</div>
        <div class="card-hint">项目被打开的次数（实时）</div>
      </div>
      <div class="card">
        <div class="card-label">今日测试账号登录</div>
        <div class="card-value">{{ today.demo_logins }}</div>
        <div class="card-hint">共享 demo 账号被使用的次数</div>
      </div>
      <div class="card">
        <div class="card-label">今日去重 demo 用户</div>
        <div class="card-value">{{ today.demo_unique_users }}</div>
        <div class="card-hint">不同账号登录 demo 的人数</div>
      </div>
    </div>

    <div class="chart-card">
      <div class="chart-header">
        <h2 class="chart-title">访问数 · 30 天趋势</h2>
        <span class="chart-legend"><i class="dot accent"></i> 每日访问数</span>
      </div>
      <div v-if="loadingDaily" class="loading">加载中...</div>
      <div v-else class="chart-wrap">
        <svg :viewBox="`0 0 ${CHART_W} ${CHART_H}`" preserveAspectRatio="none" class="chart-svg">
          <path :d="pageViewsArea" fill="var(--accent)" fill-opacity="0.1" />
          <path :d="pageViewsPath" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
        </svg>
        <div class="x-axis">
          <span v-for="(l, i) in xLabels" :key="i" :style="{ left: (l.x / CHART_W * 100) + '%' }" class="mono">{{ l.label }}</span>
        </div>
      </div>
    </div>

    <div class="chart-card">
      <div class="chart-header">
        <h2 class="chart-title">测试账号登录 · 30 天趋势</h2>
        <span class="chart-legend"><i class="dot ink"></i> 每日登录次数</span>
      </div>
      <div v-if="loadingDaily" class="loading">加载中...</div>
      <div v-else class="chart-wrap">
        <svg :viewBox="`0 0 ${CHART_W} ${CHART_H}`" preserveAspectRatio="none" class="chart-svg">
          <path :d="demoLoginsArea" fill="var(--ink)" fill-opacity="0.08" />
          <path :d="demoLoginsPath" fill="none" stroke="var(--ink)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
        </svg>
        <div class="x-axis">
          <span v-for="(l, i) in xLabels" :key="i" :style="{ left: (l.x / CHART_W * 100) + '%' }" class="mono">{{ l.label }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page {
  max-width: 1200px;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  margin-bottom: 24px;
}

.page-title {
  font-family: var(--font-display);
  font-size: 28px;
  font-weight: 700;
  color: var(--ink);
  margin: 0 0 4px;
}

.page-subtitle {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  letter-spacing: 0.08em;
  margin: 0;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.updated {
  font-size: 11px;
  color: var(--muted);
}

.cards {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
  margin-bottom: 24px;
}

.card {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 6px 6px 0 var(--ink);
  padding: 20px;
}

.card-label {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 12px;
}

.card-value {
  font-family: var(--font-display);
  font-size: 40px;
  font-weight: 700;
  color: var(--accent);
  line-height: 1;
  margin-bottom: 8px;
}

.card-hint {
  font-size: 12px;
  color: var(--muted);
}

.chart-card {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 6px 6px 0 var(--ink);
  padding: 20px;
  margin-bottom: 16px;
}

.chart-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.chart-title {
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
}

.chart-legend {
  display: flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
}

.dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot.accent { background: var(--accent); }
.dot.ink { background: var(--ink); }

.loading {
  padding: 48px;
  text-align: center;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 13px;
}

.chart-wrap {
  position: relative;
}

.chart-svg {
  width: 100%;
  height: 200px;
  display: block;
}

.x-axis {
  position: relative;
  height: 20px;
  margin-top: 4px;
}

.x-axis span {
  position: absolute;
  transform: translateX(-50%);
  font-size: 10px;
  color: var(--muted);
}

.mono { font-family: var(--font-mono); }

.btn {
  padding: 8px 16px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  background: transparent;
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.12em;
  cursor: pointer;
  transition: all 0.2s;
}

.btn:hover:not(:disabled) {
  background: var(--line);
}

.btn.small {
  padding: 6px 12px;
  font-size: 11px;
}

.btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
</style>
