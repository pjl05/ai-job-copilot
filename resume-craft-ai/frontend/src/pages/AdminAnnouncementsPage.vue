<script setup lang="ts">
import { ref, onMounted } from 'vue'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'

const loading = ref(true)
const searchQuery = ref('')
const categoryFilter = ref('')
const statusFilter = ref('')
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const announcements = ref<any[]>([])
const showEditModal = ref(false)
const editingId = ref<string | null>(null)
const formData = ref({
  title: '',
  content: '',
  category: 'OTHER',
  status: 'DRAFT',
  publish_time: '',
})
const formError = ref('')

const categories = [
  { value: 'SYSTEM_MAINTENANCE', label: '系统维护' },
  { value: 'FEATURE_UPDATE', label: '功能更新' },
  { value: 'ACTIVITY', label: '活动公告' },
  { value: 'OTHER', label: '其他' },
]

const statuses = [
  { value: 'DRAFT', label: '草稿' },
  { value: 'PUBLISHED', label: '已发布' },
  { value: 'WITHDRAWN', label: '已撤回' },
]

async function fetchAnnouncements() {
  loading.value = true
  try {
    const params = new URLSearchParams()
    params.set('page', page.value.toString())
    params.set('page_size', pageSize.value.toString())
    if (searchQuery.value) params.set('search', searchQuery.value)
    if (categoryFilter.value) params.set('category_filter', categoryFilter.value)
    if (statusFilter.value) params.set('status_filter', statusFilter.value)
    const res = await adminAxios.get(`/admin/announcements?${params.toString()}`)
    announcements.value = res.data.items
    total.value = res.data.total
  } catch (err) {
    console.error('Failed to fetch announcements:', err)
  } finally {
    loading.value = false
  }
}

onMounted(fetchAnnouncements)

function handleSearch() {
  page.value = 1
  fetchAnnouncements()
}

function handleFilterChange() {
  page.value = 1
  fetchAnnouncements()
}

function handlePageChange(newPage: number) {
  page.value = newPage
  fetchAnnouncements()
}

function openCreateModal() {
  editingId.value = null
  formData.value = {
    title: '',
    content: '',
    category: 'OTHER',
    status: 'DRAFT',
    publish_time: '',
  }
  formError.value = ''
  showEditModal.value = true
}

function openEditModal(announcement: any) {
  editingId.value = announcement.id
  formData.value = {
    title: announcement.title,
    content: announcement.content,
    category: announcement.category,
    status: announcement.status,
    publish_time: announcement.publish_time ? announcement.publish_time.slice(0, 16) : '',
  }
  formError.value = ''
  showEditModal.value = true
}

function closeEditModal() {
  showEditModal.value = false
  editingId.value = null
  formData.value = {
    title: '',
    content: '',
    category: 'OTHER',
    status: 'DRAFT',
    publish_time: '',
  }
  formError.value = ''
}

async function saveAnnouncement() {
  if (!formData.value.title || !formData.value.content) {
    formError.value = '请填写标题和内容'
    return
  }
  try {
    const data = {
      ...formData.value,
      publish_time: formData.value.publish_time ? new Date(formData.value.publish_time).toISOString() : null,
    }
    if (editingId.value) {
      await adminAxios.put(`/admin/announcements/${editingId.value}`, data)
    } else {
      await adminAxios.post('/admin/announcements', data)
    }
    closeEditModal()
    fetchAnnouncements()
    toast.success(editingId.value ? '公告更新成功' : '公告创建成功')
  } catch (err: any) {
    formError.value = err.response?.data?.message || '操作失败'
  }
}

async function deleteAnnouncement(id: string) {
  if (!confirm('确定要删除此公告吗？')) return
  try {
    await adminAxios.delete(`/admin/announcements/${id}`)
    fetchAnnouncements()
    toast.success('删除成功')
  } catch (err) {
    console.error('Failed to delete announcement:', err)
    toast.error('删除失败')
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

function getCategoryText(category: string) {
  return categories.find(c => c.value === category)?.label || category
}

function getCategoryClass(category: string) {
  const map: Record<string, string> = {
    SYSTEM_MAINTENANCE: 'category-maintenance',
    FEATURE_UPDATE: 'category-update',
    ACTIVITY: 'category-activity',
    OTHER: 'category-other',
  }
  return map[category] || ''
}

function getStatusText(status: string) {
  return statuses.find(s => s.value === status)?.label || status
}

function getStatusClass(status: string) {
  const map: Record<string, string> = {
    DRAFT: 'status-draft',
    PUBLISHED: 'status-published',
    WITHDRAWN: 'status-withdrawn',
  }
  return map[status] || ''
}
</script>

<template>
  <div class="announcements-page">
    <div class="page-header">
      <div class="header-left">
        <h1 class="page-title">系统公告</h1>
        <p class="page-subtitle">管理系统公告内容</p>
      </div>
      <button class="create-btn" @click="openCreateModal">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <line x1="12" y1="5" x2="12" y2="19"></line>
          <line x1="5" y1="12" x2="19" y2="12"></line>
        </svg>
        <span>发布公告</span>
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
          placeholder="搜索标题..."
          class="search-input"
          @keyup.enter="handleSearch"
        />
        <button class="search-btn" @click="handleSearch">搜索</button>
      </div>
      <select v-model="categoryFilter" class="filter-select" @change="handleFilterChange">
        <option value="">全部分类</option>
        <option v-for="cat in categories" :key="cat.value" :value="cat.value">{{ cat.label }}</option>
      </select>
      <select v-model="statusFilter" class="filter-select" @change="handleFilterChange">
        <option value="">全部状态</option>
        <option v-for="stat in statuses" :key="stat.value" :value="stat.value">{{ stat.label }}</option>
      </select>
    </div>

    <div class="announcements-table-wrapper">
      <div v-if="loading" class="table-loading">
        <div class="loading-spinner"></div>
      </div>

      <table v-else class="announcements-table">
        <thead>
          <tr>
            <th>标题</th>
            <th>分类</th>
            <th>状态</th>
            <th>发布时间</th>
            <th>创建时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="announcement in announcements" :key="announcement.id">
            <td class="title-col">{{ announcement.title }}</td>
            <td class="category-col">
              <span :class="['category-badge', getCategoryClass(announcement.category)]">{{ getCategoryText(announcement.category) }}</span>
            </td>
            <td class="status-col">
              <span :class="['status-badge', getStatusClass(announcement.status)]">{{ getStatusText(announcement.status) }}</span>
            </td>
            <td class="date-col">{{ formatDate(announcement.publish_time) }}</td>
            <td class="date-col">{{ formatDate(announcement.created_at) }}</td>
            <td class="action-col">
              <div class="action-group">
                <button class="action-btn edit" @click="openEditModal(announcement)">编辑</button>
                <button class="action-btn delete" @click="deleteAnnouncement(announcement.id)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <div v-if="announcements.length === 0 && !loading" class="empty-state">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"></path>
          <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"></path>
        </svg>
        <p>暂无公告数据</p>
      </div>
    </div>

    <div class="pagination">
      <button class="page-btn" :disabled="page <= 1" @click="handlePageChange(page - 1)">上一页</button>
      <span class="page-info">第 {{ page }} 页 / 共 {{ Math.ceil(total / pageSize) }} 页</span>
      <button class="page-btn" :disabled="page >= Math.ceil(total / pageSize)" @click="handlePageChange(page + 1)">下一页</button>
    </div>

    <Teleport to="body">
      <div v-if="showEditModal" class="modal-mask" @click="closeEditModal">
        <div class="modal large" @click.stop>
          <div class="modal-header">
            <h3>{{ editingId ? '编辑公告' : '发布公告' }}</h3>
            <button class="modal-close" @click="closeEditModal">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <line x1="18" y1="6" x2="6" y2="18"></line>
                <line x1="6" y1="6" x2="18" y2="18"></line>
              </svg>
            </button>
          </div>
          <div class="modal-body">
            <div class="form-group">
              <label class="form-label">标题</label>
              <input
                v-model="formData.title"
                type="text"
                class="input-paper"
                placeholder="请输入公告标题"
              />
            </div>
            <div class="form-group">
              <label class="form-label">分类</label>
              <select v-model="formData.category" class="select-paper">
                <option v-for="cat in categories" :key="cat.value" :value="cat.value">{{ cat.label }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">状态</label>
              <select v-model="formData.status" class="select-paper">
                <option v-for="stat in statuses" :key="stat.value" :value="stat.value">{{ stat.label }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">发布时间（可选）</label>
              <input
                v-model="formData.publish_time"
                type="datetime-local"
                class="input-paper"
              />
            </div>
            <div class="form-group">
              <label class="form-label">内容</label>
              <textarea
                v-model="formData.content"
                class="textarea-paper"
                rows="8"
                placeholder="请输入公告内容"
              ></textarea>
            </div>
            <div v-if="formError" class="error-message">{{ formError }}</div>
          </div>
          <div class="modal-footer">
            <button class="modal-btn cancel" @click="closeEditModal">取消</button>
            <button class="modal-btn confirm" @click="saveAnnouncement">{{ editingId ? '保存修改' : '发布公告' }}</button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.announcements-page {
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

.create-btn {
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

.create-btn:hover {
  background: var(--bg);
  color: var(--accent);
}

.create-btn svg {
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

.filter-select {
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

.announcements-table-wrapper {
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

.announcements-table {
  width: 100%;
  border-collapse: collapse;
}

.announcements-table th,
.announcements-table td {
  padding: 14px;
  text-align: left;
  border-bottom: 1px solid var(--line);
}

.announcements-table th {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
  background: var(--bg-deep);
}

.announcements-table tbody tr:hover {
  background: var(--bg-deep);
}

.title-col {
  font-size: 14px;
  font-weight: 500;
  color: var(--ink);
  max-width: 300px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.category-col {
  width: 120px;
}

.category-badge {
  display: inline-block;
  padding: 4px 12px;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.category-maintenance {
  background: rgba(230, 74, 31, 0.12);
  color: var(--accent);
}

.category-update {
  background: rgba(14, 124, 102, 0.12);
  color: var(--teal);
}

.category-activity {
  background: rgba(184, 144, 72, 0.12);
  color: var(--gold);
}

.category-other {
  background: rgba(10, 14, 26, 0.12);
  color: var(--muted);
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

.status-draft {
  background: rgba(10, 14, 26, 0.12);
  color: var(--muted);
}

.status-published {
  background: rgba(14, 124, 102, 0.12);
  color: var(--teal);
}

.status-withdrawn {
  background: rgba(230, 74, 31, 0.12);
  color: var(--accent);
}

.date-col {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  width: 160px;
}

.action-col {
  width: 140px;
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
}

.action-btn.edit {
  color: var(--ink);
}

.action-btn.edit:hover {
  background: var(--ink);
  color: var(--bg);
}

.action-btn.delete {
  color: var(--accent);
  border-color: var(--accent);
}

.action-btn.delete:hover {
  background: var(--accent);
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
  max-width: 560px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 12px 12px 0 var(--ink);
}

.modal.large {
  max-width: 720px;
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

.select-paper {
  width: 100%;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 14px 16px;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 14px;
  outline: none;
  cursor: pointer;
}

.textarea-paper {
  width: 100%;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 14px 16px;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 14px;
  outline: none;
  resize: vertical;
  transition: border-color .2s, background .2s;
  box-sizing: border-box;
}

.textarea-paper:focus {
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