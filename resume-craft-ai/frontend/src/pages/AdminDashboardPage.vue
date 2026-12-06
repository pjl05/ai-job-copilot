<script setup lang="ts">
import { ref, onMounted } from 'vue'
import adminAxios from '@/utils/adminAxios'

interface WeekGrowthItem {
  date: string
  count: number
}

interface Stats {
  users: { total: number; today_new: number; active: number; week_growth: WeekGrowthItem[] }
  usage: { total_resumes: number; total_matchings: number; total_guides: number }
  invite_codes: { used: number; unused: number; disabled: number }
}

const loading = ref(true)
const stats = ref<Stats>({
  users: { total: 0, today_new: 0, active: 0, week_growth: [] },
  usage: { total_resumes: 0, total_matchings: 0, total_guides: 0 },
  invite_codes: { used: 0, unused: 0, disabled: 0 },
})

onMounted(async () => {
  try {
    const res = await adminAxios.get('/admin/statistics')
    stats.value = res.data
  } catch (err) {
    console.error('Failed to fetch statistics:', err)
  } finally {
    loading.value = false
  }
})

function getWeekGrowthChart() {
  if (!stats.value.users.week_growth.length) return ''
  const max = Math.max(...stats.value.users.week_growth.map(d => d.count))
  return stats.value.users.week_growth.map(d => {
    const height = max ? (d.count / max) * 100 : 0
    return `<div style="flex:1; display:flex; flex-direction:column; align-items:center; gap:8px;">
      <div style="width:24px; background:rgba(230,74,31,0.12); border-radius:4px; height:80px; display:flex; flex-direction:column-reverse; overflow:hidden;">
        <div style="width:100%; background:var(--accent); border-radius:4px; transition:height 0.5s;" style="height:${height}%;"></div>
      </div>
      <span style="font-family:var(--font-mono); font-size:10px; color:var(--muted);">${d.date.slice(5)}</span>
    </div>`
  }).join('')
}

function getInviteCodePercent(type: 'used' | 'unused' | 'disabled') {
  const total = stats.value.invite_codes.used + stats.value.invite_codes.unused + stats.value.invite_codes.disabled
  if (!total) return 0
  return ((stats.value.invite_codes[type] / total) * 100).toFixed(1)
}
</script>

<template>
  <div class="dashboard">
    <div class="page-header">
      <h1 class="page-title">数据概览</h1>
      <p class="page-subtitle">系统运行数据总览</p>
    </div>

    <div v-if="loading" class="loading">
      <div class="loading-spinner"></div>
      <span>加载中...</span>
    </div>

    <div v-else class="stats-grid">
      <div class="stat-card">
        <div class="stat-icon users">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path>
            <circle cx="9" cy="7" r="4"></circle>
            <path d="M23 21v-2a4 4 0 0 0-3-3.87"></path>
            <path d="M16 3.13a4 4 0 0 1 0 7.75"></path>
          </svg>
        </div>
        <div class="stat-info">
          <div class="stat-value">{{ stats.users.total }}</div>
          <div class="stat-label">总用户数</div>
          <div class="stat-change positive">+{{ stats.users.today_new }} 今日新增</div>
        </div>
      </div>

      <div class="stat-card">
        <div class="stat-icon active">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path>
            <polyline points="22 4 12 14.01 9 11.01"></polyline>
          </svg>
        </div>
        <div class="stat-info">
          <div class="stat-value">{{ stats.users.active }}</div>
          <div class="stat-label">活跃用户</div>
          <div class="stat-change">{{ ((stats.users.active / stats.users.total) * 100).toFixed(1) }}% 占比</div>
        </div>
      </div>

      <div class="stat-card">
        <div class="stat-icon resume">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
            <polyline points="14 2 14 8 20 8"></polyline>
            <line x1="16" y1="13" x2="8" y2="13"></line>
            <line x1="16" y1="17" x2="8" y2="17"></line>
            <polyline points="10 9 9 9 8 9"></polyline>
          </svg>
        </div>
        <div class="stat-info">
          <div class="stat-value">{{ stats.usage.total_resumes }}</div>
          <div class="stat-label">简历解析</div>
          <div class="stat-change">累计解析次数</div>
        </div>
      </div>

      <div class="stat-card">
        <div class="stat-icon matching">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"></path>
          </svg>
        </div>
        <div class="stat-info">
          <div class="stat-value">{{ stats.usage.total_matchings }}</div>
          <div class="stat-label">职位匹配</div>
          <div class="stat-change">累计匹配次数</div>
        </div>
      </div>
    </div>

    <div class="charts-row">
      <div class="chart-card">
        <h3 class="chart-title">用户增长趋势（近7天）</h3>
        <div class="bar-chart" v-html="getWeekGrowthChart()"></div>
      </div>

      <div class="chart-card">
        <h3 class="chart-title">邀请码使用统计</h3>
        <div class="invite-stats">
          <div class="invite-item">
            <div class="invite-dot used"></div>
            <span class="invite-label">已使用</span>
            <span class="invite-count">{{ stats.invite_codes.used }}</span>
            <span class="invite-percent">{{ getInviteCodePercent('used') }}%</span>
          </div>
          <div class="invite-item">
            <div class="invite-dot unused"></div>
            <span class="invite-label">未使用</span>
            <span class="invite-count">{{ stats.invite_codes.unused }}</span>
            <span class="invite-percent">{{ getInviteCodePercent('unused') }}%</span>
          </div>
          <div class="invite-item">
            <div class="invite-dot disabled"></div>
            <span class="invite-label">已禁用</span>
            <span class="invite-count">{{ stats.invite_codes.disabled }}</span>
            <span class="invite-percent">{{ getInviteCodePercent('disabled') }}%</span>
          </div>
        </div>
      </div>
    </div>

    <div class="charts-row">
      <div class="chart-card full">
        <h3 class="chart-title">功能使用统计</h3>
        <div class="usage-stats">
          <div class="usage-item">
            <div class="usage-bar">
              <div class="usage-fill resume" :style="{ width: stats.usage.total_resumes ? `${(stats.usage.total_resumes / (stats.usage.total_resumes + stats.usage.total_matchings + stats.usage.total_guides)) * 100}%` : '0%' }"></div>
            </div>
            <div class="usage-info">
              <span class="usage-label">简历解析</span>
              <span class="usage-count">{{ stats.usage.total_resumes }}</span>
            </div>
          </div>
          <div class="usage-item">
            <div class="usage-bar">
              <div class="usage-fill matching" :style="{ width: stats.usage.total_matchings ? `${(stats.usage.total_matchings / (stats.usage.total_resumes + stats.usage.total_matchings + stats.usage.total_guides)) * 100}%` : '0%' }"></div>
            </div>
            <div class="usage-info">
              <span class="usage-label">职位匹配</span>
              <span class="usage-count">{{ stats.usage.total_matchings }}</span>
            </div>
          </div>
          <div class="usage-item">
            <div class="usage-bar">
              <div class="usage-fill guide" :style="{ width: stats.usage.total_guides ? `${(stats.usage.total_guides / (stats.usage.total_resumes + stats.usage.total_matchings + stats.usage.total_guides)) * 100}%` : '0%' }"></div>
            </div>
            <div class="usage-info">
              <span class="usage-label">面试指南</span>
              <span class="usage-count">{{ stats.usage.total_guides }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dashboard {
  max-width: 1400px;
}

.page-header {
  margin-bottom: 32px;
}

.page-title {
  font-family: var(--font-display);
  font-size: 36px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: 0 0 8px;
}

.page-subtitle {
  font-size: 14px;
  color: var(--muted);
  margin: 0;
}

.loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 60px;
  gap: 16px;
}

.loading-spinner {
  width: 40px;
  height: 40px;
  border: 3px solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 24px;
  margin-bottom: 32px;
}

.stat-card {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  padding: 24px;
  display: flex;
  align-items: center;
  gap: 20px;
  box-shadow: 8px 8px 0 var(--ink);
}

.stat-icon {
  width: 56px;
  height: 56px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.stat-icon.users { background: rgba(230, 74, 31, 0.12); color: var(--accent); }
.stat-icon.active { background: rgba(14, 124, 102, 0.12); color: var(--teal); }
.stat-icon.resume { background: rgba(184, 144, 72, 0.12); color: var(--gold); }
.stat-icon.matching { background: rgba(10, 14, 26, 0.12); color: var(--ink); }

.stat-icon svg {
  width: 24px;
  height: 24px;
}

.stat-info {
  flex: 1;
}

.stat-value {
  font-family: var(--font-display);
  font-size: 36px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1;
  margin-bottom: 4px;
}

.stat-label {
  font-size: 14px;
  color: var(--muted);
  margin-bottom: 4px;
}

.stat-change {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
}

.stat-change.positive {
  color: var(--teal);
}

.charts-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(400px, 1fr));
  gap: 24px;
  margin-bottom: 24px;
}

.charts-row .full {
  grid-column: 1 / -1;
}

.chart-card {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  padding: 24px;
  box-shadow: 8px 8px 0 var(--ink);
}

.chart-title {
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 20px;
}

.bar-chart {
  display: flex;
  gap: 8px;
  align-items: flex-end;
  height: 120px;
}

.invite-stats {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.invite-item {
  display: flex;
  align-items: center;
  gap: 12px;
}

.invite-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  flex-shrink: 0;
}

.invite-dot.used { background: var(--teal); }
.invite-dot.unused { background: var(--gold); }
.invite-dot.disabled { background: var(--muted); }

.invite-label {
  font-size: 14px;
  color: var(--ink);
  flex: 1;
}

.invite-count {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  margin-right: 8px;
}

.invite-percent {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}

.usage-stats {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.usage-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.usage-bar {
  height: 12px;
  background: var(--bg-deep);
  border-radius: 6px;
  overflow: hidden;
}

.usage-fill {
  height: 100%;
  border-radius: 6px;
  transition: width 0.5s ease;
}

.usage-fill.resume { background: var(--gold); }
.usage-fill.matching { background: var(--accent); }
.usage-fill.guide { background: var(--teal); }

.usage-info {
  display: flex;
  justify-content: space-between;
}

.usage-label {
  font-size: 14px;
  color: var(--ink);
}

.usage-count {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}
</style>