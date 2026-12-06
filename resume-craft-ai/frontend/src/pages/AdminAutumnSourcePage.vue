<script setup lang="ts">
/**
 * 秋招信息源 · 管理后台
 * --------------------------------------------------------------
 * 2 个 Tab：
 *   1. 企业管理 —— 公司名录（company + url + job_category）增删改查
 *   2. 黑名单管理 —— 阻止某些来源再次被爬取（保留）
 *
 * 0006 重构后：无截图上传、无截止日期、无审核状态流转，
 * 录入即展示。批量数据请跑 back/sql/0006_autumn_source_simplify.sql。
 */
import { onMounted, ref } from 'vue'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'

// ===== 类型 =====
interface AdminItem {
  id: string
  company: string
  url: string
  job_category: string | null
  created_at: string
  updated_at: string
}

interface AdminListResponse {
  items: AdminItem[]
  total: number
  page: number
  page_size: number
}

interface BlacklistItem {
  id: string
  crawl_source: string
  reason: string | null
  created_at: string
}

interface FormState {
  company: string
  url: string
  job_category: string
}

// ===== Tab 状态 =====
const tabs = [
  { key: 'items', label: '企业管理' },
  { key: 'blacklist', label: '黑名单管理' },
]
const activeTab = ref('items')

function switchTab(key: string) {
  activeTab.value = key
  if (key === 'blacklist' && blacklistItems.value.length === 0) {
    fetchBlacklist()
  }
}

// ===== 列表状态 =====
const items = ref<AdminItem[]>([])
const totalCount = ref(0)
const loading = ref(false)
const search = ref('')
const page = ref(1)
const PAGE_SIZE = 20

async function fetchList() {
  loading.value = true
  try {
    const res = await adminAxios.get<AdminListResponse>('/admin/autumn-source', {
      params: {
        page: page.value,
        page_size: PAGE_SIZE,
        search: search.value.trim() || undefined,
      },
    })
    items.value = res.data.items || []
    totalCount.value = res.data.total || 0
  } catch (e: any) {
    toast.error(e.response?.data?.message || '加载列表失败')
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  fetchList()
}

async function goPage(p: number) {
  const totalPages = Math.max(1, Math.ceil(totalCount.value / PAGE_SIZE))
  if (p < 1 || p > totalPages) return
  page.value = p
  fetchList()
}

const totalPages = () => Math.max(1, Math.ceil(totalCount.value / PAGE_SIZE))

// ===== 删除 =====
async function deleteItem(item: AdminItem) {
  if (!confirm(`确认永久删除「${item.company}」？此操作不可恢复。`)) return
  try {
    await adminAxios.delete(`/admin/autumn-source/${item.id}`)
    toast.success('已删除')
    fetchList()
  } catch (e: any) {
    toast.error(e.response?.data?.message || '删除失败')
  }
}

// ===== 弹窗：录入 / 编辑 =====
const showModal = ref(false)
const saving = ref(false)
const editingId = ref<string | null>(null)
const form = ref<FormState>({
  company: '',
  url: '',
  job_category: '',
})

function openCreateModal() {
  editingId.value = null
  form.value = { company: '', url: '', job_category: '' }
  showModal.value = true
}

function openEditModal(item: AdminItem) {
  editingId.value = item.id
  form.value = {
    company: item.company || '',
    url: item.url || '',
    job_category: item.job_category || '',
  }
  showModal.value = true
}

function closeModal() {
  if (saving.value) return
  showModal.value = false
}

async function saveItem() {
  if (!form.value.company.trim()) {
    toast.error('请填写公司名')
    return
  }
  if (!form.value.url.trim()) {
    toast.error('请填写官网地址')
    return
  }
  saving.value = true
  try {
    const payload = {
      company: form.value.company.trim(),
      url: form.value.url.trim(),
      job_category: form.value.job_category.trim() || null,
    }
    if (editingId.value) {
      await adminAxios.put(`/admin/autumn-source/${editingId.value}`, payload)
      toast.success('已保存')
    } else {
      await adminAxios.post('/admin/autumn-source', payload)
      toast.success('已录入')
    }
    showModal.value = false
    fetchList()
  } catch (e: any) {
    toast.error(e.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

// ===== 黑名单 =====
const blacklistItems = ref<BlacklistItem[]>([])
const blacklistLoading = ref(false)
const newBlacklistSource = ref('')
const newBlacklistReason = ref('')

async function fetchBlacklist() {
  blacklistLoading.value = true
  try {
    const res = await adminAxios.get<{ items: BlacklistItem[] }>(
      '/admin/autumn-source/blacklist',
    )
    blacklistItems.value = res.data.items || []
  } catch (e: any) {
    toast.error(e.response?.data?.message || '加载黑名单失败')
  } finally {
    blacklistLoading.value = false
  }
}

async function addBlacklist() {
  const src = newBlacklistSource.value.trim()
  if (!src) {
    toast.error('请填写来源 URL')
    return
  }
  try {
    await adminAxios.post('/admin/autumn-source/blacklist', {
      crawl_source: src,
      reason: newBlacklistReason.value.trim() || null,
    })
    toast.success('已加入黑名单')
    newBlacklistSource.value = ''
    newBlacklistReason.value = ''
    fetchBlacklist()
  } catch (e: any) {
    toast.error(e.response?.data?.message || '添加失败')
  }
}

async function removeBlacklist(item: BlacklistItem) {
  if (!confirm(`确认从黑名单移除「${item.crawl_source}」？`)) return
  try {
    await adminAxios.delete(`/admin/autumn-source/blacklist/${item.id}`)
    toast.success('已移除')
    fetchBlacklist()
  } catch (e: any) {
    toast.error(e.response?.data?.message || '移除失败')
  }
}

// ===== 渲染辅助 =====
function formatDate(dt: string | null): string {
  if (!dt) return '—'
  const d = new Date(dt)
  if (isNaN(d.getTime())) return '—'
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const showList = () => activeTab.value !== 'blacklist'
const showBlacklist = () => activeTab.value === 'blacklist'

onMounted(() => {
  fetchList()
})
</script>

<template>
  <div class="admin-autumn-page">
    <!-- ===== 页头 ===== -->
    <header class="page-head">
      <div class="head-left">
        <h1 class="page-title font-display">秋招信息源</h1>
        <span class="page-sub mono-tag">27 届秋招 · 企业名录管理</span>
      </div>
      <button class="btn btn-primary" @click="openCreateModal">
        + 手动录入
      </button>
    </header>

    <!-- ===== Tab 切换 ===== -->
    <nav class="tabs">
      <button
        v-for="t in tabs"
        :key="t.key"
        class="tab-btn"
        :class="{ active: activeTab === t.key }"
        @click="switchTab(t.key)"
      >
        {{ t.label }}
      </button>
    </nav>

    <!-- ===== 企业列表 ===== -->
    <section v-if="showList()" class="list-section">
      <!-- 工具条 -->
      <div class="toolbar">
        <input
          v-model="search"
          class="input-paper search-input"
          placeholder="搜索公司名 / URL"
          @keydown.enter="onSearch"
        />
        <button class="btn btn-ghost" @click="onSearch">搜索</button>
        <button class="btn btn-ghost" @click="fetchList">刷新</button>
      </div>

      <!-- 状态 -->
      <div v-if="loading" class="state-block">
        <div class="state-text mono-tag">加载中…</div>
      </div>
      <div v-else-if="items.length === 0" class="state-block">
        <div class="state-text mono-tag">暂无数据</div>
      </div>

      <!-- 列表表格 -->
      <div v-else class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th class="col-company">公司</th>
              <th class="col-url">官网地址</th>
              <th class="col-cat">分类</th>
              <th class="col-time">录入时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td class="col-company">
                <div class="company-name">{{ item.company }}</div>
              </td>
              <td class="col-url">
                <a
                  :href="item.url"
                  target="_blank"
                  rel="noopener"
                  class="company-url mono-tag"
                >{{ item.url }}</a>
              </td>
              <td class="col-cat">{{ item.job_category || '—' }}</td>
              <td class="col-time">{{ formatDate(item.created_at) }}</td>
              <td class="col-actions">
                <div class="action-group">
                  <button class="action-btn edit" @click="openEditModal(item)">编辑</button>
                  <button class="action-btn delete" @click="deleteItem(item)">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 分页 -->
      <div v-if="!loading && totalCount > PAGE_SIZE" class="pager">
        <button class="btn btn-ghost" :disabled="page <= 1" @click="goPage(page - 1)">
          上一页
        </button>
        <span class="pager-info mono-tag">{{ page }} / {{ totalPages() }} · 共 {{ totalCount }} 条</span>
        <button
          class="btn btn-ghost"
          :disabled="page >= totalPages()"
          @click="goPage(page + 1)"
        >
          下一页
        </button>
      </div>
    </section>

    <!-- ===== 黑名单管理 ===== -->
    <section v-if="showBlacklist()" class="blacklist-section">
      <div class="blacklist-add">
        <div class="form-row">
          <input
            v-model="newBlacklistSource"
            class="input-paper"
            placeholder="来源 URL（如 https://example.com/jobs）"
          />
          <input
            v-model="newBlacklistReason"
            class="input-paper reason-input"
            placeholder="原因（可选）"
          />
          <button class="btn btn-primary" @click="addBlacklist">加入</button>
        </div>
      </div>

      <div v-if="blacklistLoading" class="state-block">
        <div class="state-text mono-tag">加载中…</div>
      </div>
      <div v-else-if="blacklistItems.length === 0" class="state-block">
        <div class="state-text mono-tag">黑名单为空</div>
      </div>
      <div v-else class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>来源 URL</th>
              <th>原因</th>
              <th>添加时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="b in blacklistItems" :key="b.id">
              <td class="bl-source">{{ b.crawl_source }}</td>
              <td class="bl-reason">{{ b.reason || '—' }}</td>
              <td class="bl-time">{{ formatDate(b.created_at) }}</td>
              <td>
                <button class="action-btn delete" @click="removeBlacklist(b)">移除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ===== 录入/编辑弹窗 ===== -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="showModal" class="modal-mask" @click.self="closeModal">
          <div class="modal">
            <div class="modal-head">
              <h3 class="modal-title font-display">
                {{ editingId ? '编辑条目' : '手动录入' }}
              </h3>
              <button class="modal-close" aria-label="关闭" @click="closeModal">✕</button>
            </div>

            <div class="modal-body">
              <div class="form-group">
                <label class="form-label">公司名 <span class="required">*</span></label>
                <input v-model="form.company" class="input-paper" placeholder="如：字节跳动" />
              </div>

              <div class="form-group">
                <label class="form-label">官网地址 <span class="required">*</span></label>
                <input v-model="form.url" class="input-paper" placeholder="https://jobs.bytedance.com" />
              </div>

              <div class="form-group">
                <label class="form-label">行业分类</label>
                <input
                  v-model="form.job_category"
                  class="input-paper"
                  placeholder="如：互联网 / 半导体硬件 / 央企能源 / 金融 / 消费外企"
                />
              </div>
            </div>

            <div class="modal-foot">
              <button class="btn btn-ghost" :disabled="saving" @click="closeModal">取消</button>
              <button class="btn btn-primary" :disabled="saving" @click="saveItem">
                {{ saving ? '保存中…' : '保存' }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.admin-autumn-page {
  padding: 8px 0 60px;
}

/* ===== 页头 ===== */
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  padding-bottom: 24px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 24px;
  flex-wrap: wrap;
}
.head-left {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.page-title {
  font-size: 32px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
  letter-spacing: -0.02em;
}
.page-sub {
  color: var(--muted);
}

/* ===== Tab ===== */
.tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 24px;
  flex-wrap: wrap;
}
.tab-btn {
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 500;
  padding: 10px 18px;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--muted);
  cursor: pointer;
  transition: all 0.18s;
  margin-bottom: -1px;
}
.tab-btn:hover {
  color: var(--ink);
}
.tab-btn.active {
  color: var(--ink);
  border-bottom-color: var(--accent);
  font-weight: 600;
}

/* ===== 工具条 ===== */
.toolbar {
  display: flex;
  gap: 10px;
  margin-bottom: 20px;
  flex-wrap: wrap;
}
.search-input {
  flex: 1;
  min-width: 240px;
}
.toolbar .btn {
  padding: 10px 18px;
  font-size: 13px;
}

/* ===== 状态块 ===== */
.state-block {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  padding: 60px 20px;
  text-align: center;
}
.state-text {
  font-size: 12px;
}

/* ===== 数据表 ===== */
.table-wrap {
  overflow-x: auto;
  background: var(--bg);
  border: 1px solid var(--ink);
  box-shadow: 8px 8px 0 var(--ink);
}
.data-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--font-body);
  font-size: 13px;
}
.data-table thead {
  background: var(--ink);
  color: var(--bg);
}
.data-table th {
  padding: 12px 14px;
  text-align: left;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  white-space: nowrap;
}
.data-table td {
  padding: 12px 14px;
  border-top: 1px solid var(--line);
  vertical-align: middle;
  color: var(--ink);
}
.data-table tbody tr:hover {
  background: var(--bg-deep);
}

.col-company {
  min-width: 140px;
}
.company-name {
  font-weight: 600;
  color: var(--ink);
}
.col-url {
  max-width: 320px;
}
.company-url {
  font-size: 11px;
  color: var(--accent);
  word-break: break-all;
}
.company-url:hover {
  text-decoration: underline;
}
.col-cat,
.col-time {
  white-space: nowrap;
  color: var(--muted);
}

.col-actions {
  white-space: nowrap;
}
.action-group {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.action-btn {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  padding: 5px 10px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--muted);
  border-radius: 3px;
  cursor: pointer;
  transition: all 0.18s;
}
.action-btn:hover {
  color: var(--ink);
  border-color: var(--ink);
}
.action-btn.edit:hover {
  background: var(--ink);
  color: var(--bg);
}
.action-btn.delete {
  color: var(--accent);
  border-color: var(--accent-soft);
}
.action-btn.delete:hover {
  background: var(--accent);
  color: var(--bg);
  border-color: var(--accent);
}

/* ===== 分页 ===== */
.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 16px;
  margin-top: 20px;
}
.pager .btn {
  padding: 8px 16px;
  font-size: 12px;
}
.pager .btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.pager-info {
  color: var(--muted);
}

/* ===== 黑名单 ===== */
.blacklist-add {
  margin-bottom: 20px;
  padding: 16px;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 4px;
}
.form-row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.form-row .input-paper {
  flex: 1;
  min-width: 200px;
}
.reason-input {
  max-width: 260px;
}
.bl-source {
  font-family: var(--font-mono);
  font-size: 12px;
  word-break: break-all;
}
.bl-reason {
  color: var(--muted);
}
.bl-time {
  white-space: nowrap;
  color: var(--muted);
}

/* ===== 弹窗 ===== */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, 0.6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 40px 24px;
  overflow-y: auto;
}
.modal {
  width: 100%;
  max-width: 560px;
  padding: 28px 28px 24px;
  background: var(--bg);
  border: 1px solid var(--ink);
  box-shadow: 8px 8px 0 var(--ink);
}
.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}
.modal-title {
  font-size: 22px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
  letter-spacing: -0.02em;
}
.modal-close {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
  font-size: 14px;
  font-family: var(--font-mono);
  transition: 0.18s;
}
.modal-close:hover {
  background: var(--ink);
  color: var(--bg);
}
.modal-body {
  margin-bottom: 20px;
  max-height: 60vh;
  overflow-y: auto;
  padding-right: 4px;
}
.form-group {
  margin-bottom: 16px;
}
.form-label {
  display: block;
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 8px;
  font-weight: 700;
}
.required {
  color: var(--accent);
}

.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.modal-foot .btn {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  padding: 10px 18px;
}
.modal-foot .btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.modal-foot .btn-ghost {
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--ink);
}
.modal-foot .btn-ghost:hover {
  background: var(--line);
}
.modal-foot .btn-primary {
  background: var(--ink);
  color: var(--bg);
  border: 1px solid var(--ink);
}
.modal-foot .btn-primary:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
}

/* ===== 弹窗动画 ===== */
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
