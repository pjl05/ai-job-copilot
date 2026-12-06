<script setup lang="ts">
/**
 * AdminSubscriptionOrdersPage — 用户套餐管理（2026-08-28，无审核版本）
 *
 * 业务模型（订阅流程已无审核）：
 *   - 用户在订阅页提交订单号 → 后端 submit_order 立即写入 users.plan
 *   - admin 在本页核对订单，发现假订单 → 点「重置为 free」回退
 *
 * 数据来源：
 *   GET  /api/v1/subscription/admin/users?plan=9
 *   POST /api/v1/subscription/admin/users/:user_id/reset-plan
 */
import { computed, onMounted, ref } from 'vue'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'

interface SubscribedUser {
  id: string
  email: string
  plan: string
  plan_expires: string | null
  plan_activated_at: string | null
  is_active: boolean
}

const users = ref<SubscribedUser[]>([])
const loading = ref(false)
const planFilter = ref<string>('') // '' / 9 / 19 / 29 / 49 / 99

const PLAN_LABELS: Record<string, string> = {
  '9': '体验周卡 (¥9.9 / 7天)',
  '19': '标准月卡 (¥19.9 / 30天)',
  '99': '9.9 永久服务 (¥9.9 / 永久)',
}
function planLabel(plan: string) {
  return PLAN_LABELS[plan] || plan
}

function fmtDate(iso: string | null) {
  if (!iso) return '-'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function fetchUsers() {
  loading.value = true
  try {
    const params: Record<string, string> = {}
    if (planFilter.value) params.plan = planFilter.value
    const res = await adminAxios.get<SubscribedUser[]>(
      '/subscription/admin/users',
      { params }
    )
    users.value = res.data
  } catch (err: any) {
    toast.error('加载用户列表失败：' + (err.response?.data?.message || err.message))
  } finally {
    loading.value = false
  }
}

async function handleReset(user: SubscribedUser) {
  if (!confirm(`确认重置该用户的套餐为 free？\n\n邮箱：${user.email}\n当前档位：${planLabel(user.plan)}\n\n（用于发现假订单时回退；操作不可撤销，需要用户重新提交订单号才能再次开通）`)) {
    return
  }
  try {
    await adminAxios.post(`/subscription/admin/users/${user.id}/reset-plan`)
    toast.success('套餐已重置为 free')
    await fetchUsers()
  } catch (err: any) {
    toast.error('操作失败：' + (err.response?.data?.message || err.message))
  }
}

const total = computed(() => users.value.length)

onMounted(fetchUsers)
</script>

<template>
  <div class="sub-admin">
    <header class="page-head">
      <h1 class="page-title">用户套餐管理</h1>
      <p class="page-sub">
        核对已开通用户的订单，发现假订单可在此手动重置为 free。
        <strong style="color: var(--accent);">操作不可撤销</strong>，用户需重新提交订单号才能再次开通。
      </p>
    </header>

    <div class="filter-bar">
      <label class="filter-label">档位筛选：</label>
      <select v-model="planFilter" class="filter-select" @change="fetchUsers">
        <option value="">全部档位</option>
        <option value="9">体验周卡 (¥9.9)</option>
        <option value="19">标准月卡 (¥19.9)</option>
        <option value="99">9.9 永久服务 (¥9.9)</option>
      </select>
      <button class="refresh-btn" @click="fetchUsers">刷新</button>
      <span class="total-text">共 <strong>{{ total }}</strong> 个用户</span>
    </div>

    <div v-if="loading" class="loading">加载中...</div>

    <div v-else-if="users.length === 0" class="empty">
      暂无已开通套餐的用户
    </div>

    <table v-else class="user-table">
      <thead>
        <tr>
          <th>开通时间</th>
          <th>邮箱</th>
          <th>档位</th>
          <th>到期时间</th>
          <th>账号状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="u in users" :key="u.id">
          <td>{{ fmtDate(u.plan_activated_at) }}</td>
          <td class="cell-email">{{ u.email }}</td>
          <td>
            <span class="plan-badge">{{ planLabel(u.plan) }}</span>
          </td>
          <td>
            {{ fmtDate(u.plan_expires) }}
          </td>
          <td>
            <span :class="u.is_active ? 'status-active' : 'status-disabled'">
              {{ u.is_active ? '正常' : '已禁用' }}
            </span>
          </td>
          <td class="cell-action">
            <button class="btn-reset" @click="handleReset(u)">重置为 free</button>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.sub-admin {
  max-width: 1100px;
}

.page-head {
  margin-bottom: 24px;
}
.page-title {
  font-family: var(--font-display);
  font-size: 28px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 8px;
}
.page-sub {
  font-family: var(--font-body);
  font-size: 14px;
  color: var(--muted);
  margin: 0;
  line-height: 1.6;
}

.filter-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
}
.filter-label {
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
}
.filter-select {
  padding: 8px 12px;
  border: 1px solid var(--line);
  border-radius: 4px;
  font-family: var(--font-body);
  font-size: 14px;
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
}
.refresh-btn {
  padding: 8px 16px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  cursor: pointer;
  transition: all 0.18s;
}
.refresh-btn:hover {
  background: var(--ink);
  color: var(--bg);
}
.total-text {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}
.total-text strong { color: var(--ink); font-size: 14px; }

.loading,
.empty {
  padding: 48px 0;
  text-align: center;
  font-family: var(--font-body);
  color: var(--muted);
}

.user-table {
  width: 100%;
  border-collapse: collapse;
  background: var(--bg);
  border: 1px solid var(--line);
}
.user-table th,
.user-table td {
  padding: 12px;
  text-align: left;
  border-bottom: 1px solid var(--line);
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--ink);
}
.user-table th {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  background: var(--bg-deep);
  font-weight: 700;
}
.user-table tbody tr:hover {
  background: var(--bg-deep);
}
.cell-email { font-weight: 600; }
.cell-action { white-space: nowrap; }

.plan-badge {
  display: inline-block;
  padding: 3px 10px;
  background: var(--accent);
  color: var(--paper);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  border-radius: 999px;
}

.status-active { color: var(--ok); font-family: var(--font-mono); font-size: 12px; }
.status-disabled { color: var(--muted); font-family: var(--font-mono); font-size: 12px; }

.muted { color: var(--muted); font-family: var(--font-mono); font-size: 12px; }

.btn-reset {
  padding: 6px 14px;
  border: 1px solid var(--accent);
  border-radius: 4px;
  background: var(--bg);
  color: var(--accent);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.18s;
}
.btn-reset:hover {
  background: var(--accent);
  color: var(--paper);
}
</style>