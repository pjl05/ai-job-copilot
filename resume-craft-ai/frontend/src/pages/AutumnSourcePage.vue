<script setup lang="ts">
/**
 * 秋招信息源 · 公开展示页
 * --------------------------------------------------------------
 * 企业名录式卡片墙：统一底色的公司名展示块 + 官网直达。
 *
 * 数据来源：管理员维护（company + url + job_category）。
 * 排序：按录入顺序（后端保证）。
 * 互动：仅"展示 + 点击跳转"，不做收藏。
 */
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'
import TopBar from '../components/TopBar.vue'
import { toast } from '@/utils/toast'

interface AutumnSourceItem {
  id: string
  company: string
  url: string
  job_category: string | null
}

interface ListResponse {
  items: AutumnSourceItem[]
  total: number
  page: number
  page_size: number
}

// ===== 列表状态 =====
const loading = ref(false)
const errorMsg = ref('')
const items = ref<AutumnSourceItem[]>([])
const total = ref(0)

// ===== 分类筛选（前端本地过滤） =====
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
    const res = await axios.get<ListResponse>('/api/v1/autumn-source', {
      params: { page: 1, page_size: 200 },
    })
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

const hasItems = computed(() => filteredItems.value.length > 0)

onMounted(() => {
  fetchList()
})
</script>

<template>
  <div class="as-wrap">
    <TopBar :show-account="true" />

    <main class="autumn-main">
      <!-- ===== Hero ===== -->
      <section class="hero reveal">
        <div class="hero-left">
          <div class="live-dot">LIVE · 秋招进行中</div>
          <h1 class="headline font-display">
            秋招<em>信息源</em>
          </h1>
          <p class="hero-sub">
            27 届秋招企业官网名录。点击公司名卡片，直达官方校招入口。
          </p>
        </div>
        <div class="hero-right">
          <div class="stat-card sticker sticker-sm">
            <div class="stat-label mono-tag">收录企业</div>
            <div class="stat-num font-display">{{ total }}</div>
          </div>
        </div>
      </section>

      <!-- ===== 分类筛选条 ===== -->
      <section class="filter-bar reveal">
        <div class="filter-group">
          <span class="filter-title mono-tag">行业分类</span>
          <div class="filter-chips">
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
        </div>
      </section>

      <!-- ===== 卡片墙 ===== -->
      <section class="card-wall">
        <!-- 加载中 -->
        <div v-if="loading" class="state-block">
          <div class="state-text mono-tag">加载中…</div>
        </div>

        <!-- 错误 -->
        <div v-else-if="errorMsg" class="state-block">
          <div class="state-text mono-tag mono-tag-accent">{{ errorMsg }}</div>
          <button class="btn btn-ghost" @click="fetchList">重试</button>
        </div>

        <!-- 空态 -->
        <div v-else-if="!hasItems" class="state-block">
          <div class="state-text mono-tag">暂无符合条件的企业</div>
        </div>

        <!-- 响应式卡片网格 -->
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
              <div class="card-head">
                <span
                  v-if="item.job_category"
                  class="meta-tag mono-tag"
                >{{ item.job_category }}</span>
                <span class="card-arrow">官网直达 →</span>
              </div>
            </div>
          </article>
        </div>
      </section>
    </main>
  </div>
</template>

<style scoped>
/* ===== 根容器：与 dash-wrap / cj-wrap 保持一致，确保 TopBar 位置统一 ===== */
.as-wrap {
  max-width: var(--container);
  margin: 0 auto;
  padding: 28px 40px 80px;
  position: relative;
}
@media (max-width: 760px) {
  .as-wrap {
    padding: 18px 20px 60px;
  }
}

.autumn-main {
  padding-top: 12px;
}

/* ===== Hero ===== */
.hero {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 40px;
  align-items: end;
  padding-bottom: 32px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 32px;
}
.hero-left {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.hero-sub {
  font-family: var(--font-body);
  font-size: 16px;
  color: var(--muted);
  max-width: 560px;
  line-height: 1.7;
  margin: 0;
}
.hero-right {
  display: flex;
  gap: 16px;
}
.stat-card {
  background: var(--bg);
  padding: 18px 22px;
  min-width: 120px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.stat-num {
  font-size: 36px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1;
  letter-spacing: -0.02em;
}

@media (max-width: 880px) {
  .hero {
    grid-template-columns: 1fr;
    gap: 24px;
    align-items: start;
  }
  .hero-right {
    justify-content: flex-start;
  }
}

/* ===== 筛选条 ===== */
.filter-bar {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-bottom: 32px;
  padding: 18px 0;
  border-bottom: 1px dashed var(--line);
}
.filter-group {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
.filter-title {
  min-width: 64px;
  flex-shrink: 0;
}
.filter-chips {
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
.card-wall {
  min-height: 200px;
}
.card-grid {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 20px;
}
@media (max-width: 1200px) {
  .card-grid {
    grid-template-columns: repeat(4, 1fr);
  }
}
@media (max-width: 960px) {
  .card-grid {
    grid-template-columns: repeat(3, 1fr);
  }
}
@media (max-width: 680px) {
  .card-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 460px) {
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
  height: 108px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px 16px;
  background: var(--bg-deep);
  border-bottom: 1px solid var(--ink);
  overflow: hidden;
  transition: background 0.22s ease;
}
.block-company {
  font-size: 19px;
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
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.meta-tag {
  padding: 3px 8px;
  border: 1px solid rgba(230, 74, 31, 0.25);
  border-radius: 3px;
  background: var(--accent-soft);
  color: var(--accent);
  white-space: nowrap;
}
.card-arrow {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.14em;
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
  padding: 60px 20px;
  text-align: center;
}
.state-text {
  font-size: 12px;
}
</style>
