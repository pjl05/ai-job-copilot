<script setup lang="ts">
/**
 * AdminFeedbacksPage — 管理员反馈管理（2026-09-08）
 *
 * 功能：
 *   - 列出所有用户反馈（支持状态筛选 / 关键词搜索）
 *   - 点击行打开详情 / 回复弹窗：
 *       * 完整内容 + 图片预览
 *       * 填写「作者回复」+「反馈奖励」
 *       * 提交后状态自动切换到 REPLIED
 *   - 支持删除单条反馈
 */
import { ref, onMounted } from 'vue'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'

interface Feedback {
  id: string
  user_id: string
  user_email: string
  content: string
  images: string[]
  status: string
  reply: string | null
  reward: string | null
  created_at: string
  replied_at: string | null
}

const loading = ref(true)
const items = ref<Feedback[]>([])
const statusFilter = ref<string>('')
const searchQuery = ref('')

// 回复弹窗
const showReplyModal = ref(false)
const editing = ref<Feedback | null>(null)
const replyText = ref('')
const rewardText = ref('')
const replyError = ref('')
const saving = ref(false)

// 详情弹窗
const showDetailModal = ref(false)
const detail = ref<Feedback | null>(null)

async function fetchList() {
  loading.value = true
  try {
    const params = new URLSearchParams()
    if (statusFilter.value) params.set('status_filter', statusFilter.value)
    params.set('limit', '500')
    const res = await adminAxios.get(`/admin/feedbacks?${params.toString()}`)
    let rows: Feedback[] = res.data.items || []
    if (searchQuery.value.trim()) {
      const kw = searchQuery.value.trim().toLowerCase()
      rows = rows.filter(
        (r) =>
          (r.user_email || '').toLowerCase().includes(kw) ||
          (r.content || '').toLowerCase().includes(kw),
      )
    }
    items.value = rows
  } catch (err: any) {
    toast.error(err?.response?.data?.message || '加载反馈列表失败')
  } finally {
    loading.value = false
  }
}

onMounted(fetchList)

function handleSearch() {
  fetchList()
}

function handleFilterChange() {
  fetchList()
}

function getStatusLabel(status: string) {
  return status === 'REPLIED' ? '已回复' : '待处理'
}

function getStatusClass(status: string) {
  return status === 'REPLIED' ? 'status-replied' : 'status-pending'
}

function formatDate(dateStr: string) {
  if (!dateStr) return '-'
  return new Date(dateStr).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// === 详情弹窗 ===
function openDetail(fb: Feedback) {
  detail.value = fb
  showDetailModal.value = true
}
function closeDetail() {
  showDetailModal.value = false
  detail.value = null
}

// === 回复弹窗 ===
function openReply(fb: Feedback) {
  editing.value = fb
  replyText.value = fb.reply || ''
  rewardText.value = fb.reward || ''
  replyError.value = ''
  showReplyModal.value = true
}
function closeReply() {
  showReplyModal.value = false
  editing.value = null
}

async function saveReply() {
  if (!editing.value) return
  replyError.value = ''
  if (!replyText.value.trim() && !rewardText.value.trim()) {
    replyError.value = '回复内容与奖励至少填写一项'
    return
  }
  saving.value = true
  try {
    await adminAxios.put(`/admin/feedbacks/${editing.value.id}/reply`, {
      reply: replyText.value.trim() || null,
      reward: rewardText.value.trim() || null,
    })
    toast.success('已保存回复')
    closeReply()
    fetchList()
  } catch (err: any) {
    replyError.value = err?.response?.data?.message || '保存失败，请稍后再试'
  } finally {
    saving.value = false
  }
}

async function deleteFeedback(fb: Feedback) {
  if (!confirm(`确定要删除用户 ${fb.user_email} 的反馈吗？此操作不可恢复。`)) return
  try {
    await adminAxios.delete(`/admin/feedbacks/${fb.id}`)
    toast.success('已删除')
    fetchList()
  } catch (err: any) {
    toast.error(err?.response?.data?.message || '删除失败')
  }
}
</script>

<template>
  <div class="admin-feedbacks">
    <!-- 顶部 -->
    <div class="page-header">
      <div class="header-left">
        <h1 class="page-title">反馈管理</h1>
        <p class="page-subtitle">查看用户反馈、填写回复与奖励</p>
      </div>
      <button class="refresh-btn" @click="fetchList">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="23 4 23 10 17 10" />
          <polyline points="1 20 1 14 7 14" />
          <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
        </svg>
        <span>刷新</span>
      </button>
    </div>

    <!-- 筛选 -->
    <div class="search-bar">
      <div class="search-group">
        <svg class="search-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="11" cy="11" r="8" />
          <line x1="21" y1="21" x2="16.65" y2="16.65" />
        </svg>
        <input
          v-model="searchQuery"
          type="text"
          placeholder="搜索邮箱或内容..."
          class="search-input"
          @keyup.enter="handleSearch"
        />
        <button class="search-btn" @click="handleSearch">搜索</button>
      </div>
      <select v-model="statusFilter" class="filter-select" @change="handleFilterChange">
        <option value="">全部状态</option>
        <option value="PENDING">待处理</option>
        <option value="REPLIED">已回复</option>
      </select>
    </div>

    <!-- 列表 -->
    <div class="table-wrapper">
      <div v-if="loading" class="table-loading">
        <div class="loading-spinner"></div>
      </div>

      <table v-else class="feedbacks-table">
        <thead>
          <tr>
            <th>用户</th>
            <th>反馈内容</th>
            <th>图片</th>
            <th>状态</th>
            <th>奖励</th>
            <th>提交时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="fb in items" :key="fb.id">
            <td class="email-col">{{ fb.user_email }}</td>
            <td class="content-col">
              <div class="content-preview">{{ fb.content }}</div>
            </td>
            <td class="image-count">
              <span v-if="fb.images?.length">{{ fb.images.length }} 张</span>
              <span v-else>-</span>
            </td>
            <td class="status-col">
              <span :class="['status-badge', getStatusClass(fb.status)]">{{ getStatusLabel(fb.status) }}</span>
            </td>
            <td class="reward-col">
              <span v-if="fb.reward" class="reward-text">{{ fb.reward }}</span>
              <span v-else>-</span>
            </td>
            <td class="date-col">{{ formatDate(fb.created_at) }}</td>
            <td class="action-col">
              <div class="action-group">
                <button class="action-btn" @click="openDetail(fb)">查看</button>
                <button class="action-btn primary" @click="openReply(fb)">
                  {{ fb.status === 'REPLIED' ? '编辑回复' : '回复' }}
                </button>
                <button class="action-btn danger" @click="deleteFeedback(fb)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <div v-if="items.length === 0 && !loading" class="empty-state">
        <p>暂无反馈数据</p>
      </div>
    </div>

    <!-- 详情弹窗 -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="showDetailModal && detail" class="modal-mask" @click.self="closeDetail">
          <div class="modal modal-detail">
            <div class="modal-head">
              <h3 class="modal-title">反馈详情</h3>
              <button class="modal-close" @click="closeDetail">✕</button>
            </div>
            <div class="modal-body">
              <div class="detail-meta">
                <span class="detail-email">{{ detail.user_email }}</span>
                <span :class="['status-badge', getStatusClass(detail.status)]">
                  {{ getStatusLabel(detail.status) }}
                </span>
                <span class="detail-time">{{ formatDate(detail.created_at) }}</span>
              </div>
              <div class="detail-content">{{ detail.content }}</div>
              <div v-if="detail.images?.length" class="detail-images">
                <a
                  v-for="(url, idx) in detail.images"
                  :key="url + idx"
                  :href="url"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="detail-image"
                >
                  <img :src="url" :alt="'图片' + (idx + 1)" />
                </a>
              </div>

              <div v-if="detail.reply || detail.reward" class="detail-reply">
                <div class="detail-reply-label">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
                    <circle cx="12" cy="7" r="4" />
                  </svg>
                  <span>当前回复</span>
                </div>
                <div v-if="detail.reply" class="detail-reply-content">{{ detail.reply }}</div>
                <div v-if="detail.reward" class="detail-reply-reward">
                  <strong>反馈奖励：</strong>{{ detail.reward }}
                </div>
                <div v-if="detail.replied_at" class="detail-reply-time">
                  回复于 {{ formatDate(detail.replied_at) }}
                </div>
              </div>
            </div>
            <div class="modal-foot">
              <button class="modal-btn cancel" @click="closeDetail">关闭</button>
              <button class="modal-btn confirm" @click="openReply(detail); closeDetail()">
                {{ detail.status === 'REPLIED' ? '编辑回复' : '回复' }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- 回复弹窗 -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="showReplyModal && editing" class="modal-mask" @click.self="closeReply">
          <div class="modal modal-reply">
            <div class="modal-head">
              <h3 class="modal-title">
                {{ editing.status === 'REPLIED' ? '编辑回复' : '回复反馈' }}
              </h3>
              <button class="modal-close" @click="closeReply">✕</button>
            </div>
            <div class="modal-body">
              <div class="reply-meta">
                <span class="reply-meta-email">{{ editing.user_email }}</span>
                <span class="reply-meta-time">{{ formatDate(editing.created_at) }}</span>
              </div>
              <div class="reply-original">{{ editing.content }}</div>

              <div class="form-group">
                <label class="form-label">作者回复</label>
                <textarea
                  v-model="replyText"
                  rows="4"
                  class="input-paper"
                  placeholder="写下对用户的回复..."
                  maxlength="4000"
                  :disabled="saving"
                ></textarea>
              </div>

              <div class="form-group">
                <label class="form-label">反馈奖励</label>
                <input
                  v-model="rewardText"
                  type="text"
                  class="input-paper"
                  placeholder="例如：100 额度 / 永久会员名额 / 小礼品..."
                  maxlength="255"
                  :disabled="saving"
                />
              </div>

              <p v-if="replyError" class="error-message">{{ replyError }}</p>

              <p class="reply-hint">
                提交后状态会自动切换到「已回复」，并记录回复时间。
              </p>
            </div>
            <div class="modal-foot">
              <button class="modal-btn cancel" :disabled="saving" @click="closeReply">取消</button>
              <button class="modal-btn confirm" :disabled="saving" @click="saveReply">
                {{ saving ? '保存中…' : '保存回复' }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.admin-feedbacks {
  background: var(--bg);
}

/* —— 顶部 —— */
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24px;
}
.header-left {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.page-title {
  font-family: var(--font-display);
  font-size: 28px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: 0;
}
.page-subtitle {
  font-size: 13px;
  color: var(--muted);
  margin: 0;
}
.refresh-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border: 1px solid var(--ink);
  border-radius: 6px;
  background: transparent;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: 0.18s;
}
.refresh-btn svg {
  width: 14px;
  height: 14px;
}
.refresh-btn:hover {
  background: var(--ink);
  color: var(--bg);
}

/* —— 搜索 —— */
.search-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
  flex-wrap: wrap;
}
.search-group {
  position: relative;
  flex: 1;
  min-width: 240px;
  display: flex;
  align-items: center;
}
.search-icon {
  position: absolute;
  left: 12px;
  width: 16px;
  height: 16px;
  color: var(--muted);
  pointer-events: none;
}
.search-input {
  width: 100%;
  height: 36px;
  padding: 0 80px 0 36px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--bg);
  font-family: var(--font-body);
  font-size: 13px;
  outline: none;
  transition: border-color 0.18s;
  box-sizing: border-box;
}
.search-input:focus {
  border-color: var(--accent);
}
.search-btn {
  position: absolute;
  right: 4px;
  top: 4px;
  bottom: 4px;
  padding: 0 12px;
  border: none;
  background: var(--ink);
  color: var(--bg);
  font-size: 12px;
  font-weight: 500;
  border-radius: 4px;
  cursor: pointer;
}
.filter-select {
  height: 36px;
  padding: 0 12px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 13px;
  outline: none;
  cursor: pointer;
}

/* —— 表格 —— */
.table-wrapper {
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
  position: relative;
}
.table-loading {
  padding: 60px 0;
  display: flex;
  justify-content: center;
}
.loading-spinner {
  width: 28px;
  height: 28px;
  border: 3px solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}

.feedbacks-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--font-body);
}
.feedbacks-table th,
.feedbacks-table td {
  padding: 14px 16px;
  text-align: left;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
  vertical-align: top;
}
.feedbacks-table th {
  background: var(--bg);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 700;
}
.feedbacks-table tbody tr:hover {
  background: rgba(8, 145, 178, 0.03);
}
.email-col {
  font-family: var(--font-mono);
  font-size: 12px;
  white-space: nowrap;
}
.content-col {
  max-width: 320px;
}
.content-preview {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 13px;
  line-height: 1.6;
}
.image-count {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}
.status-badge {
  display: inline-block;
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
}
.status-badge.status-pending {
  background: rgba(217, 119, 6, 0.12);
  color: #b45309;
}
.status-badge.status-replied {
  background: rgba(34, 197, 94, 0.12);
  color: #16a34a;
}
.reward-text {
  color: #d97706;
  font-weight: 600;
  font-size: 12px;
}
.date-col {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
.action-col {
  white-space: nowrap;
}
.action-group {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.action-btn {
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: transparent;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: 0.18s;
}
.action-btn:hover {
  background: var(--line);
}
.action-btn.primary {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--bg);
}
.action-btn.primary:hover {
  background: var(--accent);
  border-color: var(--accent);
}
.action-btn.danger {
  color: #dc2626;
  border-color: rgba(220, 38, 38, 0.3);
}
.action-btn.danger:hover {
  background: rgba(220, 38, 38, 0.08);
}
.empty-state {
  padding: 60px 0;
  text-align: center;
  color: var(--muted);
  font-size: 14px;
}

/* —— 详情弹窗 —— */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 200;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.modal {
  width: 100%;
  max-width: 560px;
  max-height: 90vh;
  overflow-y: auto;
  padding: 28px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 8px;
  box-shadow: 14px 14px 0 var(--ink);
}
.modal-detail {
  max-width: 600px;
}
.modal-reply {
  max-width: 600px;
}
.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}
.modal-title {
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
}
.modal-close {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-family: var(--font-mono);
  transition: all 0.2s;
}
.modal-close:hover {
  background: var(--ink);
  color: var(--bg);
}
.modal-body {
  margin-bottom: 20px;
}
.modal-foot {
  display: flex;
  gap: 12px;
  justify-content: flex-end;
}
.modal-btn {
  height: 36px;
  padding: 0 18px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.2s;
}
.modal-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.modal-btn.cancel {
  background: transparent;
  color: var(--ink);
}
.modal-btn.cancel:hover:not(:disabled) {
  background: var(--line);
}
.modal-btn.confirm {
  background: var(--ink);
  color: var(--bg);
}
.modal-btn.confirm:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
}

/* —— 详情内容 —— */
.detail-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.detail-email {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
}
.detail-time {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  margin-left: auto;
}
.detail-content {
  font-size: 14px;
  line-height: 1.75;
  color: var(--ink);
  margin-bottom: 14px;
  white-space: pre-wrap;
  word-break: break-word;
}
.detail-images {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
  gap: 8px;
  margin-bottom: 14px;
}
.detail-image {
  display: block;
  aspect-ratio: 1 / 1;
  border-radius: 6px;
  overflow: hidden;
  border: 1px solid var(--line);
  background: #f0f0f0;
}
.detail-image img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.detail-reply {
  margin-top: 16px;
  padding: 14px 16px;
  border-radius: 8px;
  background: rgba(8, 145, 178, 0.04);
  border-left: 3px solid var(--accent);
}
.detail-reply-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  color: var(--accent);
  margin-bottom: 8px;
}
.detail-reply-label svg {
  width: 12px;
  height: 12px;
}
.detail-reply-content {
  font-size: 13px;
  line-height: 1.7;
  color: var(--ink);
  white-space: pre-wrap;
  word-break: break-word;
  margin-bottom: 8px;
}
.detail-reply-reward {
  font-size: 13px;
  color: #d97706;
  font-weight: 500;
  margin-top: 6px;
}
.detail-reply-time {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  margin-top: 8px;
}

/* —— 回复弹窗 —— */
.reply-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--line);
  font-family: var(--font-mono);
  font-size: 12px;
}
.reply-meta-email {
  font-weight: 600;
  color: var(--ink);
}
.reply-meta-time {
  color: var(--muted);
  margin-left: auto;
}
.reply-original {
  padding: 12px 14px;
  background: rgba(42, 40, 37, 0.04);
  border-radius: 6px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--ink);
  white-space: pre-wrap;
  word-break: break-word;
  margin-bottom: 16px;
}
.form-group {
  margin-bottom: 14px;
}
.form-label {
  display: block;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 700;
  margin-bottom: 8px;
}
.input-paper {
  width: 100%;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 12px 14px;
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 13px;
  outline: none;
  transition: border-color 0.2s, background 0.2s;
  box-sizing: border-box;
  resize: vertical;
}
.input-paper:focus {
  border-color: var(--accent);
  background: #FFFAF2;
}
.error-message {
  color: var(--accent);
  font-size: 13px;
  font-family: var(--font-mono);
  margin-bottom: 8px;
}
.reply-hint {
  font-size: 12px;
  color: var(--muted);
  background: rgba(8, 145, 178, 0.04);
  padding: 8px 12px;
  border-radius: 4px;
  margin: 0;
}

/* 弹窗动效 */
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
</style>
