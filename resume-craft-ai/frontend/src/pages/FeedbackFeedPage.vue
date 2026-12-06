<script setup lang="ts">
/**
 * FeedbackFeedPage — 用户反馈圈（2026-09-08）
 *
 * 两个 tab：
 *  - 反馈圈：拉取 /feedbacks/feed（公开，仅展示已回复反馈，邮箱已由后端做 * 加密）
 *  - 我的反馈：拉取 /feedbacks/mine（看自己提交的所有反馈 + 状态 + 回复）
 *
 * 进入页面的入口：
 *  - WallUserMenu 「反馈与联系」→ "查看反馈圈" 按钮 → /workspace/feedbacks
 *  - 顶部分页：tab 切换
 */
import { ref, onMounted, onBeforeUnmount, computed } from 'vue'
import axios from 'axios'
import { useRouter } from 'vue-router'
import { toast } from '@/utils/toast'
import FeedbackSubmitModal from '@/components/FeedbackSubmitModal.vue'

type Tab = 'feed' | 'mine'

interface FeedItem {
  id: string
  masked_email: string
  content: string
  images: string[]
  reply: string | null
  reward: string | null
  created_at: string
  replied_at: string | null
}

interface MyItem {
  id: string
  content: string
  images: string[]
  status: string
  reply: string | null
  reward: string | null
  created_at: string
  replied_at: string | null
}

const router = useRouter()
const tab = ref<Tab>('feed')
const loading = ref(false)
// 手动刷新按钮的旋转状态（静默轮询不触发它）
const refreshing = ref(false)

const feedItems = ref<FeedItem[]>([])
const myItems = ref<MyItem[]>([])

const showSubmitModal = ref(false)

// 自动轮询间隔：30s（页面隐藏时暂停，回到页面立即刷新一次）
const POLL_INTERVAL = 30_000
let pollTimer: number | null = null

const isEmpty = computed(() => {
  if (loading.value) return false
  if (tab.value === 'feed') return feedItems.value.length === 0
  return myItems.value.length === 0
})

onMounted(() => {
  fetchAll()
  startPolling()
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onBeforeUnmount(() => {
  stopPolling()
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

/**
 * silent = true 时不显示全屏 loading、不弹错误 toast（用于后台自动轮询），
 * 避免列表闪烁和频繁报错打扰用户。
 */
async function fetchAll(silent = false) {
  if (!silent) loading.value = true
  try {
    await Promise.all([fetchFeed(silent), fetchMine(silent)])
  } finally {
    if (!silent) loading.value = false
  }
}

async function fetchFeed(silent = false) {
  try {
    const res = await axios.get('/api/v1/feedbacks/feed', { params: { limit: 100 } })
    feedItems.value = res.data.items || []
  } catch (e: any) {
    if (!silent) toast.error(e?.response?.data?.message || '加载反馈圈失败')
  }
}

async function fetchMine(silent = false) {
  try {
    const res = await axios.get('/api/v1/feedbacks/mine')
    myItems.value = res.data.items || []
  } catch (e: any) {
    if (!silent) toast.error(e?.response?.data?.message || '加载我的反馈失败')
  }
}

// === 手动刷新（按钮触发，按钮图标旋转反馈） ===
async function manualRefresh() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await Promise.all([fetchFeed(), fetchMine()])
  } finally {
    refreshing.value = false
  }
}

// === 自动轮询 ===
function startPolling() {
  stopPolling()
  pollTimer = window.setInterval(() => {
    if (document.hidden) return
    fetchAll(true)
  }, POLL_INTERVAL)
}
function stopPolling() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}
function onVisibilityChange() {
  // 从后台切回页面时立即静默刷新一次，保证内容最新
  if (!document.hidden) fetchAll(true)
}

function switchTab(t: Tab) {
  tab.value = t
}

// 返回按钮已移除（2026-09-08）：反馈圈改在新标签页打开，
// 用户直接在浏览器标签栏操作，页面内不再提供返回按钮。

// === 时间格式化 ===
function formatDate(dateStr: string) {
  if (!dateStr) return ''
  const d = new Date(dateStr)
  const now = new Date()
  const diffMs = now.getTime() - d.getTime()
  const diffMin = Math.floor(diffMs / 60000)
  const diffHr = Math.floor(diffMin / 60)
  const diffDay = Math.floor(diffHr / 24)

  if (diffMin < 1) return '刚刚'
  if (diffMin < 60) return `${diffMin} 分钟前`
  if (diffHr < 24) return `${diffHr} 小时前`
  if (diffDay < 7) return `${diffDay} 天前`
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatExact(dateStr: string) {
  if (!dateStr) return ''
  return new Date(dateStr).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function getStatusLabel(status: string) {
  return status === 'REPLIED' ? '已回复' : '待处理'
}

function getStatusClass(status: string) {
  return status === 'REPLIED' ? 'status-replied' : 'status-pending'
}

// === 提交反馈弹窗 ===
function openSubmit() {
  showSubmitModal.value = true
}
function closeSubmit() {
  showSubmitModal.value = false
}
async function onSubmitted() {
  showSubmitModal.value = false
  // 切到「我的反馈」tab 看看
  tab.value = 'mine'
  await fetchMine()
}
</script>

<template>
  <div class="feed-page">
    <!-- 顶部标题（去掉返回按钮 2026-09-08） -->
    <header class="feed-header">
      <h1 class="feed-title">反馈圈</h1>
      <div class="header-actions">
        <button
          type="button"
          class="refresh-btn"
          :class="{ spinning: refreshing }"
          :disabled="refreshing"
          title="刷新"
          aria-label="刷新"
          @click="manualRefresh"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <polyline points="23 4 23 10 17 10" />
            <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
          </svg>
        </button>
        <button type="button" class="submit-btn" @click="openSubmit">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          <span>提供反馈</span>
        </button>
      </div>
    </header>

    <!-- Tab 切换 -->
    <div class="feed-tabs">
      <button
        type="button"
        class="feed-tab"
        :class="{ active: tab === 'feed' }"
        @click="switchTab('feed')"
      >
        反馈圈
        <span class="feed-tab-count">{{ feedItems.length }}</span>
      </button>
      <button
        type="button"
        class="feed-tab"
        :class="{ active: tab === 'mine' }"
        @click="switchTab('mine')"
      >
        我的反馈
        <span class="feed-tab-count">{{ myItems.length }}</span>
      </button>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="feed-loading">
      <div class="feed-loading-spinner"></div>
      <span>加载中…</span>
    </div>

    <!-- 空态 -->
    <div v-else-if="isEmpty" class="feed-empty">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
      </svg>
      <p v-if="tab === 'feed'">暂无已回复的反馈，期待你的分享</p>
      <p v-else>你还没有提交过反馈</p>
      <button v-if="tab === 'mine'" type="button" class="feed-empty-btn" @click="openSubmit">写一条反馈</button>
    </div>

    <!-- 反馈圈列表 -->
    <ul v-else-if="tab === 'feed'" class="feed-list">
      <li v-for="item in feedItems" :key="item.id" class="feed-card">
        <div class="feed-card-head">
          <div class="feed-author">
            <span class="feed-avatar">{{ item.masked_email[0]?.toUpperCase() || '·' }}</span>
            <div class="feed-author-meta">
              <span class="feed-author-email">{{ item.masked_email }}</span>
              <span class="feed-time">{{ formatDate(item.created_at) }}</span>
            </div>
          </div>
        </div>
        <div class="feed-content">{{ item.content }}</div>
        <div v-if="item.images?.length" class="feed-images">
          <a
            v-for="(url, idx) in item.images"
            :key="url + idx"
            :href="url"
            target="_blank"
            rel="noopener noreferrer"
            class="feed-image"
          >
            <img :src="url" :alt="'图片' + (idx + 1)" />
          </a>
        </div>

        <!-- 官方回复 -->
        <div v-if="item.reply" class="feed-reply">
          <div class="feed-reply-badge">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
              <circle cx="12" cy="7" r="4" />
            </svg>
            <span>官方回复</span>
          </div>
          <div class="feed-reply-content">{{ item.reply }}</div>
          <div v-if="item.reward" class="feed-reply-reward">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="20 12 20 22 4 22 4 12" />
              <rect x="2" y="7" width="20" height="5" />
              <line x1="12" y1="22" x2="12" y2="7" />
              <path d="M12 7H7.5a2.5 2.5 0 0 1 0-5C11 2 12 7 12 7z" />
              <path d="M12 7h4.5a2.5 2.5 0 0 0 0-5C13 2 12 7 12 7z" />
            </svg>
            <strong>反馈奖励：</strong>{{ item.reward }}
          </div>
        </div>
      </li>
    </ul>

    <!-- 我的反馈列表 -->
    <ul v-else class="feed-list">
      <li v-for="item in myItems" :key="item.id" class="feed-card">
        <div class="feed-card-head">
          <div class="feed-status-row">
            <span :class="['feed-status', getStatusClass(item.status)]">{{ getStatusLabel(item.status) }}</span>
            <span class="feed-time" :title="formatExact(item.created_at)">{{ formatDate(item.created_at) }}</span>
          </div>
        </div>
        <div class="feed-content">{{ item.content }}</div>
        <div v-if="item.images?.length" class="feed-images">
          <a
            v-for="(url, idx) in item.images"
            :key="url + idx"
            :href="url"
            target="_blank"
            rel="noopener noreferrer"
            class="feed-image"
          >
            <img :src="url" :alt="'图片' + (idx + 1)" />
          </a>
        </div>

        <!-- 官方回复 -->
        <div v-if="item.reply || item.reward" class="feed-reply">
          <div v-if="item.reply" class="feed-reply-badge">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
              <circle cx="12" cy="7" r="4" />
            </svg>
            <span>官方回复</span>
          </div>
          <div v-if="item.reply" class="feed-reply-content">{{ item.reply }}</div>
          <div v-if="item.reward" class="feed-reply-reward">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="20 12 20 22 4 22 4 12" />
              <rect x="2" y="7" width="20" height="5" />
              <line x1="12" y1="22" x2="12" y2="7" />
              <path d="M12 7H7.5a2.5 2.5 0 0 1 0-5C11 2 12 7 12 7z" />
              <path d="M12 7h4.5a2.5 2.5 0 0 0 0-5C13 2 12 7 12 7z" />
            </svg>
            <strong>反馈奖励：</strong>{{ item.reward }}
          </div>
        </div>

        <div v-else-if="item.status === 'PENDING'" class="feed-pending-hint">
          管理员正在处理中，请耐心等待
        </div>
      </li>
    </ul>

    <!-- 提供反馈弹窗（独立全屏） -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="showSubmitModal" class="modal-mask" @click.self="closeSubmit">
          <div class="modal modal-submit">
            <div class="modal-head">
              <h3 class="modal-title font-display">提供反馈</h3>
              <button class="modal-close" aria-label="关闭" @click="closeSubmit">✕</button>
            </div>
            <div class="modal-body">
              <FeedbackSubmitModal @submitted="onSubmitted" @close="closeSubmit" />
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.feed-page {
  /* 2026-09-08：去掉背景色，改为透明背景，跟随系统/上层容器 */
  max-width: 760px;
  margin: 0 auto;
  padding: 32px 24px 64px;
  min-height: 100vh;
}

/* === 顶部 === */
.feed-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24px;
}
/* 2026-09-08：去掉 .back-btn（页面不再有返回按钮） */
.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
/* 刷新按钮：描边圆形，与 submit-btn 风格统一；刷新中图标旋转 */
.refresh-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: transparent;
  color: var(--ink, #1a1a1a);
  border: 1px solid var(--line, #e8e8ea);
  cursor: pointer;
  transition: 0.18s;
}
.refresh-btn svg {
  width: 15px;
  height: 15px;
  transition: transform 0.3s;
}
.refresh-btn:hover {
  border-color: var(--accent, #0891b2);
  color: var(--accent, #0891b2);
  transform: rotate(60deg);
}
.refresh-btn:disabled {
  cursor: default;
  opacity: 0.6;
}
.refresh-btn.spinning svg {
  animation: spin 0.8s linear infinite;
}
.submit-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: 0.18s;
  border: 1px solid var(--ink, #1a1a1a);
}
.submit-btn svg {
  width: 14px;
  height: 14px;
}
.submit-btn:hover {
  background: var(--accent, #0891b2);
  border-color: var(--accent, #0891b2);
}

.feed-title {
  font-family: var(--font-display, serif);
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink, #1a1a1a);
  margin: 0;
}

/* === Tabs === */
.feed-tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--line, #e8e8ea);
  margin-bottom: 24px;
}
.feed-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  border: none;
  background: transparent;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 14px;
  font-weight: 500;
  color: var(--muted, #aaa);
  cursor: pointer;
  position: relative;
  transition: color 0.18s;
}
.feed-tab:hover {
  color: var(--ink, #1a1a1a);
}
.feed-tab.active {
  color: var(--ink, #1a1a1a);
}
.feed-tab.active::after {
  content: '';
  position: absolute;
  bottom: -1px;
  left: 0;
  right: 0;
  height: 2px;
  background: var(--ink, #1a1a1a);
}
.feed-tab-count {
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  background: rgba(42, 40, 37, 0.08);
  color: var(--muted, #aaa);
}
.feed-tab.active .feed-tab-count {
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
}

/* === Loading === */
.feed-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 60px 0;
  color: var(--muted, #aaa);
  font-size: 13px;
}
.feed-loading-spinner {
  width: 18px;
  height: 18px;
  border: 2px solid rgba(42, 40, 37, 0.15);
  border-top-color: var(--ink, #1a1a1a);
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}

/* === Empty === */
.feed-empty {
  text-align: center;
  padding: 60px 20px;
  color: var(--muted, #aaa);
}
.feed-empty svg {
  width: 56px;
  height: 56px;
  opacity: 0.4;
  margin-bottom: 12px;
}
.feed-empty p {
  margin: 0 0 16px;
  font-size: 14px;
}
.feed-empty-btn {
  display: inline-flex;
  align-items: center;
  height: 38px;
  padding: 0 18px;
  border-radius: 999px;
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
  font-size: 13px;
  font-weight: 500;
  border: none;
  cursor: pointer;
  transition: 0.18s;
}
.feed-empty-btn:hover {
  background: var(--accent, #0891b2);
}

/* === 反馈卡片（竖直时间线布局，2026-09-08）===
   - 每个 .feed-card 左侧预留 36px 给「圆形节点 + 竖线」
   - 第一个节点的竖线只画下半段，最后一个只画上半段，中间连成一条线
   - 卡片本体无背景色（默认透明），边框 + 阴影 + 圆角仍在 */
.feed-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
}
.feed-list > .feed-card {
  position: relative;
  padding: 16px 20px;
  margin-left: 36px;
  margin-bottom: 14px;
  /* 2026-09-08：卡片背景设为透明，去掉白底 */
  background: transparent;
  border: 1px solid var(--line, #e8e8ea);
  border-radius: 12px;
  box-shadow: none;
}
/* 节点：圆形，定位在卡片左侧外 */
.feed-list > .feed-card::before {
  content: '';
  position: absolute;
  top: 26px;
  left: -28px;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--ink, #1a1a1a);
  border: 3px solid var(--bg-card, #fff);
  box-shadow: 0 0 0 2px var(--ink, #1a1a1a);
  z-index: 2;
}
/* 竖线：连到下一个节点；最后一个节点不画下半段 */
.feed-list > .feed-card::after {
  content: '';
  position: absolute;
  top: 40px;
  bottom: -14px;
  left: -23px;
  width: 4px;
  background: var(--line, #e8e8ea);
  border-radius: 2px;
}
.feed-list > .feed-card:last-child::after {
  display: none;
}
/* 第一个节点不画上半段（已在 ::after 里通过 bottom:-14px 处理；
   这里用 top 重置让它从节点中央开始画） */
.feed-list > .feed-card:first-child::after {
  top: 33px;
}
.feed-card-head {
  margin-bottom: 10px;
}
.feed-author {
  display: flex;
  align-items: center;
  gap: 10px;
}
.feed-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: rgba(42, 40, 37, 0.9);
  color: rgba(252, 249, 242, 1);
  font-family: var(--font-mono, monospace);
  font-weight: 700;
  font-size: 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.feed-author-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.feed-author-email {
  font-family: var(--font-mono, monospace);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  word-break: break-all;
}
.feed-time {
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  color: var(--muted, #aaa);
}
.feed-status-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.feed-status {
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
}
.feed-status.status-pending {
  background: rgba(217, 119, 6, 0.12);
  color: #b45309;
}
.feed-status.status-replied {
  background: rgba(34, 197, 94, 0.12);
  color: #16a34a;
}
.feed-content {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 14px;
  line-height: 1.75;
  color: var(--ink, #1a1a1a);
  margin-bottom: 12px;
  white-space: pre-wrap;
  word-break: break-word;
}
.feed-images {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}
.feed-image {
  display: block;
  aspect-ratio: 1 / 1;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--line, #e8e8ea);
  background: #f0f0f0;
  transition: transform 0.18s;
}
.feed-image:hover {
  transform: scale(1.02);
}
.feed-image img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

/* === 官方回复 === */
.feed-reply {
  margin-top: 14px;
  padding: 14px 16px;
  border-radius: 10px;
  background: linear-gradient(135deg, rgba(8, 145, 178, 0.04), rgba(8, 145, 178, 0.01));
  border-left: 3px solid var(--accent, #0891b2);
}
.feed-reply-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono, monospace);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  color: var(--accent, #0891b2);
  margin-bottom: 8px;
}
.feed-reply-badge svg {
  width: 12px;
  height: 12px;
}
.feed-reply-content {
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  line-height: 1.7;
  color: rgba(42, 40, 37, 0.85);
  white-space: pre-wrap;
  word-break: break-word;
}
.feed-reply-reward {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed rgba(8, 145, 178, 0.2);
  display: flex;
  align-items: center;
  gap: 6px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  color: #b45309;
}
.feed-reply-reward svg {
  width: 14px;
  height: 14px;
  color: #d97706;
}
.feed-reply-reward strong {
  color: #d97706;
}

.feed-pending-hint {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 6px;
  background: rgba(217, 119, 6, 0.08);
  color: #b45309;
  font-size: 12px;
  text-align: center;
}

/* === 提交反馈弹窗 === */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, 0.6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.modal {
  width: 100%;
  max-width: 540px;
  padding: 28px;
  background: var(--bg, #faf9f6);
  border: 1px solid var(--ink, #1a1a1a);
  box-shadow: 8px 8px 0 var(--ink, #1a1a1a);
}
.modal-submit {
  max-width: 580px;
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
  letter-spacing: -0.02em;
  color: var(--ink, #1a1a1a);
  margin: 0;
}
.modal-close {
  width: 32px;
  height: 32px;
  border: 1px solid var(--line, #e8e8ea);
  background: var(--bg, #faf9f6);
  color: var(--ink, #1a1a1a);
  cursor: pointer;
  font-size: 14px;
  font-family: var(--font-mono, monospace);
  transition: 0.18s;
}
.modal-close:hover {
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
}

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

@media (max-width: 640px) {
  .feed-page {
    padding: 16px 12px 48px;
  }
  .feed-title {
    font-size: 18px;
  }
  /* 2026-09-08：去掉 .back-btn span（页面无返回按钮了） */
  .submit-btn span {
    display: none;
  }
}
</style>
