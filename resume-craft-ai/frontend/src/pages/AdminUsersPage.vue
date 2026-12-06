<script setup lang="ts">import { ref, onMounted } from 'vue';
import adminAxios from '@/utils/adminAxios';
import { toast } from '@/utils/toast';
const loading = ref(true);
const searchQuery = ref('');
const statusFilter = ref('');
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const users = ref<any[]>([]);
const selectedUser = ref<any>(null);
const showSidebar = ref(false);
const showPasswordModal = ref(false);
const newPassword = ref('');
const passwordError = ref('');
const batchSelected = ref<string[]>([]);
const loadingUser = ref(false);
async function fetchUsers() {
 loading.value = true;
 try {
 const params = new URLSearchParams();
 params.set('page', page.value.toString());
 params.set('page_size', pageSize.value.toString());
 if (searchQuery.value)
 params.set('search', searchQuery.value);
 if (statusFilter.value)
 params.set('status_filter', statusFilter.value);
 const res = await adminAxios.get(`/admin/users?${params.toString()}`);
 users.value = res.data.items;
 total.value = res.data.total;
 }
 catch (err) {
 console.error('Failed to fetch users:', err);
 }
 finally {
 loading.value = false;
 }
}
onMounted(fetchUsers);
function handleSearch() {
 page.value = 1;
 fetchUsers();
}
function handleStatusChange() {
 page.value = 1;
 fetchUsers();
}
function handlePageChange(newPage: number) {
 page.value = newPage;
 fetchUsers();
}
async function openUserDetail(userId: string) {
  loadingUser.value = true;
  showSidebar.value = true;
  selectedUser.value = null;
  try {
    const res = await adminAxios.get(`/admin/users/${userId}`);
    selectedUser.value = res.data;
  }
  catch (err) {
    console.error('Failed to fetch user detail:', err);
    toast.error('获取用户详情失败，请检查后端接口');
  }
  finally {
    loadingUser.value = false;
  }
}
function closeSidebar() {
 showSidebar.value = false;
 selectedUser.value = null;
}
function openPasswordModal() {
 showPasswordModal.value = true;
}
function closePasswordModal() {
 showPasswordModal.value = false;
 newPassword.value = '';
 passwordError.value = '';
}
async function updatePassword() {
 if (!newPassword.value) {
 passwordError.value = '请输入新密码';
 return;
 }
 try {
 await adminAxios.put(`/admin/users/${selectedUser.value.user.id}/password`, { new_password: newPassword.value });
    closePasswordModal();
    toast.success('密码修改成功');
 }
 catch (err: any) {
 passwordError.value = err.response?.data?.message || '修改失败';
 }
}
async function updateUserStatus(isActive: boolean) {
 try {
 await adminAxios.put(`/admin/users/${selectedUser.value.user.id}/status`, { is_active: isActive });
 selectedUser.value.user.is_active = isActive;
 }
 catch (err) {
 console.error('Failed to update status:', err);
 }
}
async function updateUserTrial(isTrial: boolean) {
 try {
 await adminAxios.put(`/admin/users/${selectedUser.value.user.id}/trial`, { is_trial: isTrial });
 selectedUser.value.user.is_trial = isTrial;
 toast.success(isTrial ? '已开启体验模式（受额度限制）' : '已解除体验模式限制');
 }
 catch (err: any) {
 toast.error(err.response?.data?.message || '操作失败');
 }
}
function toggleBatchSelect(userId: string) {
 const index = batchSelected.value.indexOf(userId);
 if (index > -1) {
 batchSelected.value.splice(index, 1);
 }
 else {
 batchSelected.value.push(userId);
 }
}
function selectAll() {
 if (batchSelected.value.length === users.value.length) {
 batchSelected.value = [];
 }
 else {
 batchSelected.value = users.value.map(u => u.id);
 }
}
function formatDate(dateStr: string) {
 if (!dateStr)
 return '-';
 const date = new Date(dateStr);
 return date.toLocaleString('zh-CN', {
 year: 'numeric',
 month: '2-digit',
 day: '2-digit',
 hour: '2-digit',
 minute: '2-digit',
 });
}
function getStatusText(status: boolean) {
 return status ? '活跃' : '禁用';
}
function getStatusClass(status: boolean) {
 return status ? 'status-active' : 'status-inactive';
}
</script>

<template>
  <div class="users-page">
    <div class="page-header">
      <div class="header-left">
        <h1 class="page-title">用户管理</h1>
        <p class="page-subtitle">管理系统用户账号</p>
      </div>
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
          placeholder="搜索邮箱..."
          class="search-input"
          @keyup.enter="handleSearch"
        />
        <button class="search-btn" @click="handleSearch">搜索</button>
      </div>
      <select v-model="statusFilter" class="status-select" @change="handleStatusChange">
        <option value="">全部状态</option>
        <option value="active">活跃</option>
        <option value="inactive">禁用</option>
      </select>
    </div>

    <div class="users-table-wrapper">
      <div v-if="loading" class="table-loading">
        <div class="loading-spinner"></div>
      </div>

      <table v-else class="users-table">
        <thead>
          <tr>
            <th class="checkbox-col">
              <input type="checkbox" @change="selectAll" :checked="batchSelected.length === users.length && users.length > 0" />
            </th>
            <th>邮箱</th>
            <th>角色</th>
            <th>状态</th>
            <th>注册时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="user in users" :key="user.id">
            <td class="checkbox-col">
              <input type="checkbox" @change="toggleBatchSelect(user.id)" :checked="batchSelected.includes(user.id)" />
            </td>
            <td class="email-col">{{ user.email }}</td>
            <td class="role-col">{{ user.role === 'ADMIN' ? '管理员' : '普通用户' }}</td>
            <td class="status-col">
              <span :class="['status-badge', getStatusClass(user.is_active)]">{{ getStatusText(user.is_active) }}</span>
            </td>
            <td class="date-col">{{ formatDate(user.created_at) }}</td>
            <td class="action-col">
              <button class="action-btn view" @click="openUserDetail(user.id)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path>
                  <circle cx="12" cy="12" r="3"></circle>
                </svg>
                <span>查看</span>
              </button>
            </td>
          </tr>
        </tbody>
      </table>

      <div v-if="users.length === 0 && !loading" class="empty-state">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path>
          <circle cx="9" cy="7" r="4"></circle>
          <path d="M23 21v-2a4 4 0 0 0-3-3.87"></path>
          <path d="M16 3.13a4 4 0 0 1 0 7.75"></path>
        </svg>
        <p>暂无用户数据</p>
      </div>
    </div>

    <div class="pagination">
      <button class="page-btn" :disabled="page <= 1" @click="handlePageChange(page - 1)">上一页</button>
      <span class="page-info">第 {{ page }} 页 / 共 {{ Math.ceil(total / pageSize) }} 页</span>
      <button class="page-btn" :disabled="page >= Math.ceil(total / pageSize)" @click="handlePageChange(page + 1)">下一页</button>
    </div>

    <Teleport to="body">
      <div v-if="showSidebar" class="sidebar-mask" @click="closeSidebar"></div>
      <div v-if="showSidebar" class="user-sidebar">
        <div class="sidebar-header">
          <h2 class="sidebar-title">用户详情</h2>
          <button class="close-btn" @click="closeSidebar">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <line x1="18" y1="6" x2="6" y2="18"></line>
              <line x1="6" y1="6" x2="18" y2="18"></line>
            </svg>
          </button>
        </div>

        <div v-if="loadingUser" class="sidebar-loading">
          <div class="loading-spinner"></div>
        </div>

        <div v-else-if="selectedUser" class="sidebar-content">
          <div class="info-section">
            <h3 class="section-title">基本信息</h3>
            <div class="info-item">
              <span class="info-label">邮箱</span>
              <span class="info-value">{{ selectedUser.user.email }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">角色</span>
              <span class="info-value">{{ selectedUser.user.role === 'ADMIN' ? '管理员' : '普通用户' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">状态</span>
              <span :class="['info-value', getStatusClass(selectedUser.user.is_active)]">{{ getStatusText(selectedUser.user.is_active) }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">体验模式</span>
              <span :class="['info-value', selectedUser.user.is_trial ? 'status-active' : '']">{{ selectedUser.user.is_trial ? '体验中（受额度限制）' : '正式用户' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">注册时间</span>
              <span class="info-value">{{ formatDate(selectedUser.user.created_at) }}</span>
            </div>
            <div class="info-actions">
              <button class="info-btn" @click="openPasswordModal">修改密码</button>
              <button 
                :class="['info-btn', selectedUser.user.is_active ? 'danger' : '']" 
                @click="updateUserStatus(!selectedUser.user.is_active)"
              >
                {{ selectedUser.user.is_active ? '禁用' : '启用' }}
              </button>
              <button class="info-btn" @click="updateUserTrial(!selectedUser.user.is_trial)">
                {{ selectedUser.user.is_trial ? '解除体验限制' : '设为体验模式' }}
              </button>
            </div>
          </div>

          <div class="info-section">
            <h3 class="section-title">数据统计</h3>
            <div class="stats-grid">
              <div class="mini-stat">
                <div class="mini-value">{{ selectedUser.stats.resume_count }}</div>
                <div class="mini-label">简历解析</div>
              </div>
              <div class="mini-stat">
                <div class="mini-value">{{ selectedUser.stats.matching_count }}</div>
                <div class="mini-label">职位匹配</div>
              </div>
              <div class="mini-stat">
                <div class="mini-value">{{ selectedUser.stats.guide_count }}</div>
                <div class="mini-label">面试指南</div>
              </div>
            </div>
          </div>

          <div class="info-section">
            <h3 class="section-title">最近简历</h3>
            <div v-if="selectedUser.recent_resumes.length === 0" class="empty-section">暂无简历</div>
            <div v-else class="list-items">
              <div v-for="resume in selectedUser.recent_resumes" :key="resume.id" class="list-item">
                <span class="item-title">{{ resume.file_name }}</span>
                <span class="item-date">{{ formatDate(resume.created_at) }}</span>
              </div>
            </div>
          </div>

          <div class="info-section">
            <h3 class="section-title">操作日志</h3>
            <div v-if="selectedUser.logs.length === 0" class="empty-section">暂无日志</div>
            <div v-else class="log-items">
              <div v-for="log in selectedUser.logs" :key="log.id" class="log-item">
                <span class="log-type">{{ log.operation_type }}</span>
                <span class="log-detail">{{ log.detail || '-' }}</span>
                <span class="log-date">{{ formatDate(log.created_at) }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Teleport>

    <Teleport to="body">
      <div v-if="showPasswordModal" class="modal-mask" @click="closePasswordModal">
        <div class="modal" @click.stop>
          <div class="modal-header">
            <h3>修改密码</h3>
            <button class="modal-close" @click="closePasswordModal">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <line x1="18" y1="6" x2="6" y2="18"></line>
                <line x1="6" y1="6" x2="18" y2="18"></line>
              </svg>
            </button>
          </div>
          <div class="modal-body">
            <div class="form-group">
              <label class="form-label">新密码</label>
              <input
                v-model="newPassword"
                type="password"
                class="input-paper"
                placeholder="请输入新密码"
              />
              <div v-if="passwordError" class="error-message">{{ passwordError }}</div>
            </div>
          </div>
          <div class="modal-footer">
            <button class="modal-btn cancel" @click="closePasswordModal">取消</button>
            <button class="modal-btn confirm" @click="updatePassword">确认修改</button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.users-page {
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

.users-table-wrapper {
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

.users-table {
  width: 100%;
  border-collapse: collapse;
}

.users-table th,
.users-table td {
  padding: 16px;
  text-align: left;
  border-bottom: 1px solid var(--line);
}

.users-table th {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
  background: var(--bg-deep);
}

.users-table tbody tr:hover {
  background: var(--bg-deep);
}

.checkbox-col {
  width: 50px;
}

.email-col {
  font-family: var(--font-mono);
  font-size: 13px;
}

.role-col {
  font-size: 13px;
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

.status-active {
  background: rgba(14, 124, 102, 0.12);
  color: var(--teal);
}

.status-inactive {
  background: rgba(230, 74, 31, 0.12);
  color: var(--accent);
}

.date-col {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  width: 180px;
}

.action-col {
  width: 120px;
}

.action-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.2s;
}

.action-btn:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}

.action-btn svg {
  width: 14px;
  height: 14px;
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

.sidebar-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  z-index: 100;
}

.user-sidebar {
  position: fixed;
  right: 0;
  top: 0;
  bottom: 0;
  width: 480px;
  background: var(--bg);
  border-left: 1px solid var(--ink);
  z-index: 101;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.sidebar-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 24px;
  border-bottom: 1px solid var(--line);
}

.sidebar-title {
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
}

.close-btn {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
}

.close-btn:hover {
  background: var(--ink);
  color: var(--bg);
}

.close-btn svg {
  width: 16px;
  height: 16px;
}

.sidebar-loading {
  flex: 1;
  display: flex;
  justify-content: center;
  align-items: center;
}

.sidebar-content {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

.info-section {
  margin-bottom: 24px;
}

.section-title {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  margin: 0 0 16px;
}

.info-item {
  display: flex;
  justify-content: space-between;
  padding: 10px 0;
  border-bottom: 1px solid var(--line-soft);
}

.info-label {
  font-size: 13px;
  color: var(--muted);
}

.info-value {
  font-size: 13px;
  color: var(--ink);
  font-weight: 500;
}

.info-value.status-active {
  color: var(--teal);
}

.info-value.status-inactive {
  color: var(--accent);
}

.info-actions {
  display: flex;
  gap: 12px;
  margin-top: 16px;
}

.info-btn {
  flex: 1;
  padding: 12px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  background: var(--ink);
  color: var(--bg);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  cursor: pointer;
  transition: all 0.2s;
}

.info-btn:hover {
  background: var(--accent);
  border-color: var(--accent);
}

.info-btn.danger {
  background: transparent;
  color: var(--accent);
  border-color: var(--accent);
}

.info-btn.danger:hover {
  background: var(--accent);
  color: var(--bg);
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}

.mini-stat {
  background: var(--bg-deep);
  border-radius: 4px;
  padding: 16px;
  text-align: center;
}

.mini-value {
  font-family: var(--font-display);
  font-size: 24px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1;
  margin-bottom: 4px;
}

.mini-label {
  font-size: 11px;
  color: var(--muted);
}

.empty-section {
  font-size: 13px;
  color: var(--muted);
  padding: 16px;
  background: var(--bg-deep);
  border-radius: 4px;
  text-align: center;
}

.list-items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.list-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 12px;
  background: var(--bg-deep);
  border-radius: 4px;
}

.item-title {
  font-size: 13px;
  color: var(--ink);
}

.item-date {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
}

.log-items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.log-item {
  display: flex;
  flex-direction: column;
  padding: 10px 12px;
  background: var(--bg-deep);
  border-radius: 4px;
  gap: 4px;
}

.log-type {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
}

.log-detail {
  font-size: 12px;
  color: var(--ink);
}

.log-date {
  font-family: var(--font-mono);
  font-size: 10px;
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