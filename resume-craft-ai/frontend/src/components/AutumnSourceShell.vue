<script setup lang="ts">
/**
 * AutumnSourceShell — 秋招信息源 · 内嵌壳组件
 * --------------------------------------------------------------
 * 被 DeliveryCenterPanel（投递专区）以标签页形式复用的企业名录。
 * 与公开页 AutumnSourcePage 保持同一视觉语言：
 *   统一底色公司名展示块 + 官网直达，无截图、无截止倒计时。
 *
 * 数据：GET /api/v1/autumn-source（company + url + job_category）。
 * 分类筛选在前端本地完成。
 */
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'

interface AutumnSourceItem {
  id: string
  company: string
  url: string
  job_category: string | null
}

const loading = ref(false)
const errorMsg = ref('')
const items = ref<AutumnSourceItem[]>([])
const total = ref(0)

// ===== 分类筛选（本地过滤） =====
const activeCategory = ref('全部')
const categories = computed(() => {
  const set = new Set<string>()
  for (const it of items.value) {
    if (it.job_category) set.add(it.job_category)
  }
  return Array.from(set)
})
const filteredItems = computed(() =>
  activeCategory.value === '全部'
    ? items.value
    : items.value.filter((it) => it.job_category === activeCategory.value)
)

// ===== 数据加载 =====
async function fetchList() {
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await axios.get<{ items: AutumnSourceItem[]; total: number }>(
      '/api/v1/autumn-source',
      { params: { page: 1, page_size: 200 } },
    )
    items.value = res.data.items || []
    total.value = res.data.total || 0
  } catch (e: any) {
    errorMsg.value = e.response?.data?.message || '加载失败，请稍后重试'
    items.value = []
  } finally {
    loading.value = false
  }
}

// ===== 交互 =====
function openUrl(url: string) {
  if (!url) return
  window.open(url, '_blank', 'noopener,noreferrer')
}

onMounted(() => {
  fetchList()
})
</script>

<template>
  <div class="as-shell">
    <!-- ===== 顶部条 ===== -->
    <div class="shell-head">
      <div class="head-info">
        <div class="head-title font-display">秋招信息源</div>
        <div class="head-desc mono-tag">27 届秋招企业官网名录 · 共 {{ total }} 家 · 点击卡片直达官网</div>
      </div>
      <button class="btn btn-ghost btn-refresh" @click="fetchList">刷新</button>
    </div>

    <!-- ===== 分类筛选 ===== -->
    <div class="filter-bar">
      <button
        type="button"
        class="chip"
        :class="{ active: activeCategory === '全部' }"
        @click="activeCategory = '全部'"
      >
        全部
      </button>
      <button
        v-for="c in categories"
        :key="c"
        type="button"
        class="chip"
        :class="{ active: activeCategory === c }"
        @click="activeCategory = c"
      >
        {{ c }}
      </button>
    </div>

    <!-- ===== 卡片墙 ===== -->
    <div v-if="loading" class="state-block">
      <div class="state-text mono-tag">加载中…</div>
    </div>
    <div v-else-if="errorMsg" class="state-block">
      <div class="state-text mono-tag mono-tag-accent">{{ errorMsg }}</div>
      <button class="btn btn-ghost" @click="fetchList">重试</button>
    </div>
    <div v-else-if="filteredItems.length === 0" class="state-block">
      <div class="state-text mono-tag">暂无符合条件的企业</div>
    </div>
    <div v-else class="card-grid">
      <article
        v-for="item in filteredItems"
        :key="item.id"
        class="card sticker sticker-sm"
        @click="openUrl(item.url)"
        role="link"
        tabindex="0"
        @keydown.enter="openUrl(item.url)"
      >
        <!-- 公司名展示区（原截图区，统一底色） -->
        <div class="card-name-block">
          <span class="block-company font-display">{{ item.company }}</span>
        </div>

        <!-- 信息区 -->
        <div class="card-body">
          <span
            v-if="item.job_category"
            class="meta-tag mono-tag"
          >{{ item.job_category }}</span>
          <span class="card-arrow">官网直达 →</span>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.as-shell {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

/* ===== 顶部条 ===== */
.shell-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}
.head-info {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.head-title {
  font-size: 24px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: -0.02em;
}
.head-desc {
  color: var(--muted);
}
.btn-refresh {
  padding: 8px 16px;
  font-size: 12px;
}

/* ===== 分类筛选 ===== */
.filter-bar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.chip {
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
  padding: 6px 14px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--muted);
  cursor: pointer;
  transition: all 0.18s;
}
.chip:hover {
  color: var(--ink);
  border-color: var(--ink);
}
.chip.active {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}

/* ===== 卡片墙 ===== */
.card-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
}
@media (max-width: 1100px) {
  .card-grid {
    grid-template-columns: repeat(3, 1fr);
  }
}
@media (max-width: 820px) {
  .card-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 480px) {
  .card-grid {
    grid-template-columns: 1fr;
  }
}

.card {
  display: flex;
  flex-direction: column;
  background: var(--bg);
  cursor: pointer;
  outline: none;
}
.card:focus-visible {
  box-shadow: 8px 8px 0 var(--accent);
}

/* 公司名展示区（统一底色 · 纸色，悬浮转橙） */
.card-name-block {
  height: 96px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px 14px;
  background: var(--bg-deep);
  border-bottom: 1px solid var(--ink);
  overflow: hidden;
  transition: background 0.22s ease;
}
.block-company {
  font-size: 17px;
  font-weight: 600;
  color: var(--ink);
  text-align: center;
  line-height: 1.3;
  letter-spacing: -0.01em;
  word-break: break-all;
  transition: color 0.22s ease;
}
.card:hover .card-name-block {
  background: var(--accent);
}
.card:hover .block-company {
  color: #fff8f0;
}

/* 信息区 */
.card-body {
  padding: 10px 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.meta-tag {
  padding: 2px 8px;
  border: 1px solid rgba(230, 74, 31, 0.25);
  border-radius: 3px;
  background: var(--accent-soft);
  color: var(--accent);
  white-space: nowrap;
}
.card-arrow {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: var(--ink);
  text-transform: uppercase;
  white-space: nowrap;
}
.card:hover .card-arrow {
  color: var(--accent);
}

/* ===== 状态块 ===== */
.state-block {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  padding: 50px 20px;
  text-align: center;
}
.state-text {
  font-size: 12px;
}
</style>
