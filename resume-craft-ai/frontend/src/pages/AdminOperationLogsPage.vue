<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import adminAxios from '@/utils/adminAxios'

interface LogItem {
  id: string
  user_id: string | null
  user_email: string | null
  operation_type: string
  detail: string | null
  ip_address: string | null
  user_agent: string | null
  path: string | null
  created_at: string
}

const TYPE_LABELS: Record<string, string> = {
  LOGIN: '登录',
  LOGOUT: '登出',
  REGISTER: '注册',
  DEMO_LOGIN: '测试账号登录',
  UPLOAD_RESUME: '上传简历',
  PARSE_RESUME: '解析简历',
  JOB_MATCHING: '岗位匹配',
  INTERVIEW_GUIDE: '面试指南',
  CHAT: '对话',
  UPDATE_PROFILE: '更新资料',
  CHANGE_PASSWORD: '修改密码',
  ADMIN_VIEW_USER: '管理员查看用户',
}

const loading = ref(false)
const items = ref<LogItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const allTypes = ref<string[]>([])

// filters
const fUserId = ref('')
const fType = ref('')
const fDateFrom = ref('')
const fDateTo = ref('')

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

function typeLabel(t: string) {
  return TYPE_LABELS[t] || t
}

async function loadTypes() {
  try {
    const res = await adminAxios.get('/admin/operation-logs/types')
    allTypes.value = res.data.items || []
  } catch (err) {
    console.error('Failed to load types:', err)
  }
}

async function loadLogs() {
  loading.value = true
  try {
    const params: Record<string, string | number> = {
      page: page.value,
      page_size: pageSize.value,
    }
    if (fUserId.value.trim()) params.user_id = fUserId.value.trim()
    if (fType.value) params.operation_type = fType.value
    if (fDateFrom.value) params.date_from = `${fDateFrom.value}T00:00:00`
    if (fDateTo.value) {
      // Treat date_to as inclusive end-of-day: pass next-day 00:00:00
      // so the backend's `created_at < date_to` covers the whole day.
      const d = new Date(fDateTo.value)
      d.setDate(d.getDate() + 1)
      params.date_to = d.toISOString().slice(0, 10) + 'T00:00:00'
    }
    const res = await adminAxios.get('/admin/operation-logs', { params })
    items.value = res.data.items || []
    total.value = res.data.total || 0
  } catch (err) {
    console.error('Failed to load logs:', err)
    items.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  loadLogs()
}

function resetFilters() {
  fUserId.value = ''
  fType.value = ''
  fDateFrom.value = ''
  fDateTo.value = ''
  page.value = 1
  loadLogs()
}

function goPage(p: number) {
  if (p < 1 || p > totalPages.value || p === page.value) return
  page.value = p
  loadLogs()
}

function fmtTime(iso: string) {
  // 2026-07-17T12:34:56 -> 07-17 12:34
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}-${dd} ${hh}:${mi}`
}

onMounted(async () => {
  await loadTypes()
  await loadLogs()
})
</script>

<template>
  <div class="page">
    <div class="page-header">
      <h1 class="page-title">操作日志</h1>
      <p class="page-subtitle">用户关键业务操作审计记录</p>
    </div>

    <div class="filter-bar">
      <div class="filter-item">
        <label>用户 ID</label>
        <input v-model="fUserId" type="text" placeholder="用户 ID 或 anonymous" @keyup.enter="applyFilters" />
      </div>
      <div class="filter-item">
        <label>操作类型</label>
        <select v-model="fType">
          <option value="">全部</option>
          <option v-for="t in allTypes" :key="t" :value="t">{{ typeLabel(t) }}</option>
        </select>
      </div>
      <div class="filter-item">
        <label>开始日期</label>
        <input v-model="fDateFrom" type="date" />
      </div>
      <div class="filter-item">
        <label>结束日期</label>
        <input v-model="fDateTo" type="date" />
      </div>
      <div class="filter-actions">
        <button class="btn primary" @click="applyFilters">查询</button>
        <button class="btn" @click="resetFilters">重置</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中...</div>

    <div v-else class="table-wrap">
      <table class="log-table">
        <thead>
          <tr>
            <th class="col-time">时间</th>
            <th class="col-user">用户</th>
            <th class="col-type">操作类型</th>
            <th class="col-ip">IP</th>
            <th class="col-path">路径</th>
            <th class="col-detail">详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="items.length === 0">
            <td colspan="6" class="empty">暂无日志记录</td>
          </tr>
          <tr v-for="row in items" :key="row.id">
            <td class="col-time mono">{{ fmtTime(row.created_at) }}</td>
            <td class="col-user">
              <span v-if="row.user_email">{{ row.user_email }}</span>
              <span v-else-if="row.user_id" class="mono">{{ row.user_id }}</span>
              <span v-else class="muted">匿名</span>
            </td>
            <td class="col-type"><span class="tag">{{ typeLabel(row.operation_type) }}</span></td>
            <td class="col-ip mono">{{ row.ip_address || '—' }}</td>
            <td class="col-path mono">{{ row.path || '—' }}</td>
            <td class="col-detail">{{ row.detail || '—' }}</td>
          </tr>
        </tbody>
      </table>

      <div class="pagination">
        <span class="total">共 {{ total }} 条</span>
        <button class="btn small" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <span class="page-info">{{ page }} / {{ totalPages }}</span>
        <button class="btn small" :disabled="page >= totalPages" @click="goPage(page + 1)">下一页</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page {
  max-width: 1200px;
}

.page-header {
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

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: flex-end;
  padding: 16px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 6px 6px 0 var(--ink);
  margin-bottom: 16px;
}

.filter-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.filter-item label {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--muted);
}

.filter-item input,
.filter-item select {
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 8px 10px;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 13px;
  outline: none;
  min-width: 140px;
}

.filter-item input:focus,
.filter-item select:focus {
  border-color: var(--accent);
}

.filter-actions {
  display: flex;
  gap: 8px;
  margin-left: auto;
}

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

.btn.primary {
  background: var(--ink);
  color: var(--bg);
}

.btn.primary:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
}

.btn.small {
  padding: 6px 12px;
  font-size: 11px;
}

.btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.loading {
  padding: 48px;
  text-align: center;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 13px;
}

.table-wrap {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 6px 6px 0 var(--ink);
  overflow: hidden;
}

.log-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.log-table th {
  text-align: left;
  padding: 12px 14px;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--muted);
  border-bottom: 1px solid var(--line);
  background: rgba(0, 0, 0, 0.02);
}

.log-table td {
  padding: 10px 14px;
  border-bottom: 1px solid var(--line);
  color: var(--ink);
  vertical-align: top;
}

.log-table tbody tr:hover {
  background: rgba(230, 74, 31, 0.04);
}

.col-time { white-space: nowrap; }
.col-user { min-width: 140px; }
.col-type { white-space: nowrap; }
.col-ip { white-space: nowrap; }
.col-path { white-space: nowrap; max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
.col-detail { max-width: 280px; color: var(--muted); }

.mono { font-family: var(--font-mono); font-size: 12px; }
.muted { color: var(--muted); }

.tag {
  display: inline-block;
  padding: 2px 8px;
  background: rgba(230, 74, 31, 0.1);
  color: var(--accent);
  border-radius: 3px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 500;
}

.empty {
  text-align: center;
  color: var(--muted);
  padding: 48px !important;
}

.pagination {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-top: 1px solid var(--line);
  background: rgba(0, 0, 0, 0.02);
}

.pagination .total {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  margin-right: auto;
}

.page-info {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
}
</style>
