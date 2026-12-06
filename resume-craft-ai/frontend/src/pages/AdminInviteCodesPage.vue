<script setup lang="ts">
import { ref, onMounted } from 'vue'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'

const loading = ref(true)
const searchQuery = ref('')
const statusFilter = ref('')
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const inviteCodes = ref<any[]>([])
const showGenerateModal = ref(false)
const generateCount = ref(1)
const generateNote = ref('')
const generateError = ref('')
const generating = ref(false)

async function fetchInviteCodes() {
  loading.value = true
  try {
    const params = new URLSearchParams()
    params.set('page', page.value.toString())
    params.set('page_size', pageSize.value.toString())
    if (searchQuery.value) params.set('search', searchQuery.value)
    if (statusFilter.value) params.set('status_filter', statusFilter.value)
    const res = await adminAxios.get(`/admin/invite-codes?${params.toString()}`)
    inviteCodes.value = res.data.items
    total.value = res.data.total
  } catch (err) {
    console.error('Failed to fetch invite codes:', err)
  } finally {
    loading.value = false
  }
}

onMounted(fetchInviteCodes)

function handleSearch() {
  page.value = 1
  fetchInviteCodes()
}

function handleStatusChange() {
  page.value = 1
  fetchInviteCodes()
}

function handlePageChange(newPage: number) {
  page.value = newPage
  fetchInviteCodes()
}

function openGenerateModal() {
  showGenerateModal.value = true
  generateCount.value = 1
  generateNote.value = ''
  generateError.value = ''
}

function closeGenerateModal() {
  showGenerateModal.value = false
}

async function generateCodes() {
  generateError.value = ''
  const count = Number(generateCount.value)
  if (!Number.isFinite(count) || count < 1 || count > 100) {
    generateError.value = '数量必须在 1-100 之间'
    return
  }
  generating.value = true
  try {
    const res = await adminAxios.post('/admin/invite-codes', {
      count,
      note: generateNote.value || undefined,
    })
    const generatedCount = res.data?.items?.length ?? count
    closeGenerateModal()
    fetchInviteCodes()
    toast.success(`成功生成 ${generatedCount} 个邀请码`)
  } catch (err: any) {
    generateError.value = err.response?.data?.message || '生成失败'
  } finally {
    generating.value = false
  }
}

async function updateCodeStatus(codeId: string, status: string) {
  try {
    await adminAxios.put(`/admin/invite-codes/${codeId}/status`, { status })
    fetchInviteCodes()
  } catch (err) {
    console.error('Failed to update status:', err)
  }
}

function formatDate(dateStr: string) {
  if (!dateStr) return '-'
  const date = new Date(dateStr)
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function getStatusText(status: string) {
  const map: Record<string, string> = {
    UNUSED: '未使用',
    USED: '已使用',
    DISABLED: '已禁用',
  }
  return map[status] || status
}

function getStatusClass(status: string) {
  const map: Record<string, string> = {
    UNUSED: 'status-unused',
    USED: 'status-used',
    DISABLED: 'status-disabled',
  }
  return map[status] || ''
}
</script>

<template>
  <div class="invite-codes-page">
    <div class="page-header">
      <div class="header-left">
        <h1 class="page-title">邀请码管理</h1>
        <p class="page-subtitle">管理系统邀请码</p>
      </div>
      <button class="generate-btn" @click="openGenerateModal">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <line x1="12" y1="5" x2="12" y2="19"></line>
          <line x1="5" y1="12" x2="19" y2="12"></line>
        </svg>
        <span>生成邀请码</span>
      </button>
    </div>

    <div class="search-bar">
      <div class="search-group">
        <svg class="search-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="11" cy="11" r="8"></circle>
          <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
        </svg>
        <input
          v-model="searchQuery"
          type="text"
          placeholder="搜索邀请码..."
          class="search-input"
          @keyup.enter="handleSearch"
        />
        <button class="search-btn" @click="handleSearch">搜索</button>
      </div>
      <select v-model="statusFilter" class="status-select" @change="handleStatusChange">
        <option value="">全部状态</option>
        <option value="UNUSED">未使用</option>
        <option value="USED">已使用</option>
        <option value="DISABLED">已禁用</option>
      </select>
    </div>

    <div class="codes-table-wrapper">
      <div v-if="loading" class="table-loading">
        <div class="loading-spinner"></div>
      </div>

      <table v-else class="codes-table">
        <thead>
          <tr>
            <th>邀请码</th>
            <th>状态</th>
            <th>使用用户</th>
            <th>使用时间</th>
            <th>备注</th>
            <th>创建时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="code in inviteCodes" :key="code.id">
            <td class="code-col font-mono">{{ code.code }}</td>
            <td class="status-col">
              <span :class="['status-badge', getStatusClass(code.status)]">{{ getStatusText(code.status) }}</span>
            </td>
            <td class="user-col">{{ code.used_by_user_id || '-' }}</td>
            <td class="date-col">{{ formatDate(code.used_at) }}</td>
            <td class="note-col">{{ code.note || '-' }}</td>
            <td class="date-col">{{ formatDate(code.created_at) }}</td>
            <td class="action-col">
              <div class="action-group">
                <button 
                  v-if="code.status === 'UNUSED'" 
                  class="action-btn" 
                  @click="updateCodeStatus(code.id, 'DISABLED')"
                >
                  禁用
                </button>
                <button 
                  v-if="code.status === 'DISABLED'" 
                  class="action-btn enable" 
                  @click="updateCodeStatus(code.id, 'UNUSED')"
                >
                  启用
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <div v-if="inviteCodes.length === 0 && !loading" class="empty-state">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1 7.78 0l-.54.53"></path>
          <path d="m12.5 7.5 4.5 4.5"></path>
        </svg>
        <p>暂无邀请码数据</p>
      </div>
    </div>

    <div class="pagination">
      <button class="page-btn" :disabled="page <= 1" @click="handlePageChange(page - 1)">上一页</button>
      <span class="page-info">第 {{ page }} 页 / 共 {{ Math.ceil(total / pageSize) }} 页</span>
      <button class="page-btn" :disabled="page >= Math.ceil(total / pageSize)" @click="handlePageChange(page + 1)">下一页</button>
    </div>

    <Teleport to="body">
      <div v-if="showGenerateModal" class="modal-mask" @click="closeGenerateModal">
        <div class="modal" @click.stop>
          <div class="modal-header">
            <h3>生成邀请码</h3>
            <button class="modal-close" @click="closeGenerateModal">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <line x1="18" y1="6" x2="6" y2="18"></line>
                <line x1="6" y1="6" x2="18" y2="18"></line>
              </svg>
            </button>
          </div>
          <div class="modal-body">
            <div class="form-group">
              <label class="form-label">生成数量</label>
              <input
                v-model.number="generateCount"
                type="number"
                class="input-paper"
                min="1"
                max="100"
                placeholder="1-100"
              />
            </div>
            <div class="form-group">
              <label class="form-label">备注（可选）</label>
              <input
                v-model="generateNote"
                type="text"
                class="input-paper"
                placeholder="添加备注信息"
              />
            </div>
            <div v-if="generateError" class="error-message">{{ generateError }}</div>
          </div>
          <div class="modal-footer">
            <button class="modal-btn cancel" @click="closeGenerateModal">取消</button>
            <button class="modal-btn confirm" :disabled="generating" @click="generateCodes">{{ generating ? '生成中...' : '确认生成' }}</button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.invite-codes-page {
  max-width: 1400px;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24px;
}

.header-left {
  flex: 1;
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

.generate-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 20px;
  background: var(--accent);
  color: var(--bg);
  border: 1px solid var(--accent);
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  cursor: pointer;
  transition: all 0.2s;
}

.generate-btn:hover {
  background: var(--bg);
  color: var(--accent);
}

.generate-btn svg {
  width: 16px;
  height: 16px;
}

.search-bar {
  display: flex;
  gap: 16px;
  margin-bottom: 24px;
  align-items: center;
  flex-wrap: wrap;
}

.search-group {
  flex: 1;
  max-width: 400px;
  display: flex;
  align-items: center;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 4px;
  overflow: hidden;
}

.search-icon {
  width: 18px;
  height: 18px;
  margin-left: 14px;
  color: var(--muted);
}

.search-input {
  flex: 1;
  padding: 12px 14px;
  border: none;
  background: transparent;
  font-family: var(--font-body);
  font-size: 14px;
  outline: none;
}

.search-input::placeholder {
  color: var(--muted);
}

.search-btn {
  padding: 12px 20px;
  background: var(--ink);
  color: var(--bg);
  border: none;
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.18em;
  cursor: pointer;
  transition: background 0.2s;
}

.search-btn:hover {
  background: var(--accent);
}

.status-select {
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--bg);
  font-family: var(--font-body);
  font-size: 14px;
  color: var(--ink);
  outline: none;
  cursor: pointer;
}

.codes-table-wrapper {
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  overflow: hidden;
  box-shadow: 8px 8px 0 var(--ink);
}

.table-loading {
  padding: 60px;
  display: flex;
  justify-content: center;
}

.loading-spinner {
  width: 32px;
  height: 32px;
  border: 3px solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.codes-table {
  width: 100%;
  border-collapse: collapse;
}

.codes-table th,
.codes-table td {
  padding: 14px;
  text-align: left;
  border-bottom: 1px solid var(--line);
}

.codes-table th {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
  background: var(--bg-deep);
}

.codes-table tbody tr:hover {
  background: var(--bg-deep);
}

.code-col {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}

.status-col {
  width: 100px;
}

.status-badge {
  display: inline-block;
  padding: 4px 12px;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.status-unused {
  background: rgba(184, 144, 72, 0.12);
  color: var(--gold);
}

.status-used {
  background: rgba(14, 124, 102, 0.12);
  color: var(--teal);
}

.status-disabled {
  background: rgba(230, 74, 31, 0.12);
  color: var(--accent);
}

.user-col {
  font-size: 13px;
  color: var(--muted);
}

.note-col {
  font-size: 13px;
  color: var(--ink);
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.date-col {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  width: 160px;
}

.action-col {
  width: 100px;
}

.action-group {
  display: flex;
  gap: 8px;
}

.action-btn {
  padding: 6px 12px;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.2s;
  color: var(--accent);
  border-color: var(--accent);
}

.action-btn:hover {
  background: var(--accent);
  color: var(--bg);
}

.action-btn.enable {
  color: var(--teal);
  border-color: var(--teal);
}

.action-btn.enable:hover {
  background: var(--teal);
  color: var(--bg);
}

.empty-state {
  padding: 60px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  color: var(--muted);
}

.empty-state svg {
  width: 48px;
  height: 48px;
}

.pagination {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 16px;
  margin-top: 24px;
}

.page-btn {
  padding: 8px 16px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 12px;
  cursor: pointer;
  transition: all 0.2s;
}

.page-btn:hover:not(:disabled) {
  background: var(--ink);
  color: var(--bg);
}

.page-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.page-info {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}

.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  z-index: 200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}

.modal {
  width: 100%;
  max-width: 420px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 12px 12px 0 var(--ink);
}

.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 20px 24px;
  border-bottom: 1px solid var(--line);
}

.modal-header h3 {
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
}

.modal-close {
  width: 28px;
  height: 28px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.modal-close:hover {
  background: var(--ink);
  color: var(--bg);
}

.modal-close svg {
  width: 14px;
  height: 14px;
}

.modal-body {
  padding: 24px;
}

.form-group {
  margin-bottom: 16px;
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

.error-message {
  color: var(--accent);
  font-size: 12px;
  margin-top: 8px;
}

.modal-footer {
  display: flex;
  gap: 12px;
  padding: 20px 24px;
  border-top: 1px solid var(--line);
  justify-content: flex-end;
}

.modal-btn {
  padding: 10px 20px;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  cursor: pointer;
  transition: all 0.2s;
}

.modal-btn.cancel {
  border: 1px solid var(--line);
  background: transparent;
  color: var(--ink);
}

.modal-btn.cancel:hover {
  background: var(--bg-deep);
}

.modal-btn.confirm {
  border: 1px solid var(--ink);
  background: var(--ink);
  color: var(--bg);
}

.modal-btn.confirm:hover {
  background: var(--accent);
  border-color: var(--accent);
}
</style>