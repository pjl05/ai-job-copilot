<script setup lang="ts">
/**
 * MatchedResumeLibraryPanel — P6 个人专区「匹配简历库」Tab 内容区
 *
 * 数据流：
 *   useMatchedResumeLibrary.load() → 扁平版本列表（跨简历，带 jm 信息）
 *   前端按 job_matching_id 分组：jm_id 非 NULL 归对应组，NULL 归「未分组」
 *
 * 组标题：公司 · 岗位 + 匹配分徽章 + 组内最新生成时间
 * 组内：MatchedResumeVersionCard 列表（按 created_at DESC）
 *
 * 预览：点击卡片 → 弹窗展示版本 PNG（复用 useResumeVersions.fetchVersionPreview）
 */
import { computed, onMounted, ref } from 'vue'
import {
  useMatchedResumeLibrary,
  type MatchedResumeVersionItem,
} from '@/composables/useMatchedResumeLibrary'
import {
  useResumeVersions,
  type VersionPreviewData,
} from '@/composables/useResumeVersions'
import MatchedResumeVersionCard from './MatchedResumeVersionCard.vue'

const { versions, loading, loaded, error, load } = useMatchedResumeLibrary()
const { fetchVersionPreview } = useResumeVersions()

// ============================================================
// 分组：按 job_matching_id 聚合，jm_id=NULL 归「未分组」
// ============================================================
interface VersionGroup {
  key: string
  jmId: string | null
  company: string | null
  position: string | null
  matchScore: number | null
  latestTime: string
  items: MatchedResumeVersionItem[]
}

const groups = computed<VersionGroup[]>(() => {
  const map = new Map<string, VersionGroup>()
  for (const v of versions.value) {
    const key = v.job_matching_id ?? '__orphan__'
    let g = map.get(key)
    if (!g) {
      g = {
        key,
        jmId: v.job_matching_id,
        company: v.company_name,
        position: v.position_title,
        matchScore: v.match_score,
        latestTime: v.created_at,
        items: [],
      }
      map.set(key, g)
    }
    g.items.push(v)
    // 组内最新时间（versions 已全局 DESC，但保险起见取 max）
    if (v.created_at > g.latestTime) g.latestTime = v.created_at
  }
  // 组排序：按组内最新版本时间 DESC
  return Array.from(map.values()).sort((a, b) =>
    b.latestTime.localeCompare(a.latestTime),
  )
})

function groupTitle(g: VersionGroup): string {
  if (g.jmId === null) return '未分组'
  const c = g.company?.trim()
  const p = g.position?.trim()
  if (c && p) return `${c} · ${p}`
  return c || p || '未命名岗位'
}

function formatGroupTime(s: string): string {
  try {
    return new Date(s).toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    })
  } catch {
    return ''
  }
}

// ============================================================
// 预览弹窗
// ============================================================
const previewVisible = ref(false)
const previewData = ref<VersionPreviewData | null>(null)
const previewLoading = ref(false)
const previewError = ref('')
const previewPage = ref(0)

async function onPreview(v: MatchedResumeVersionItem) {
  previewVisible.value = true
  previewLoading.value = true
  previewError.value = ''
  previewData.value = null
  previewPage.value = 0
  try {
    previewData.value = await fetchVersionPreview(v.version_id)
  } catch {
    previewError.value = '预览加载失败，请稍后重试'
  } finally {
    previewLoading.value = false
  }
}

function closePreview() {
  previewVisible.value = false
  previewData.value = null
  previewError.value = ''
}

function prevPage() {
  if (previewPage.value > 0) previewPage.value -= 1
}
function nextPage() {
  const total = previewData.value?.preview_urls.length ?? 0
  if (previewPage.value < total - 1) previewPage.value += 1
}

onMounted(() => {
  if (!loaded.value) load()
})
</script>

<template>
  <div class="mrl">
    <!-- 加载态 -->
    <div v-if="loading && !loaded" class="mrl-state">
      <span class="mrl-spinner"></span>
      <p>加载中…</p>
    </div>

    <!-- 错误态 -->
    <div v-else-if="error && !loading" class="mrl-state mrl-error">
      <p>{{ error }}</p>
      <button class="mrl-retry" @click="load(true)">重试</button>
    </div>

    <!-- 空状态 -->
    <div v-else-if="groups.length === 0" class="mrl-state mrl-empty">
      <div class="mrl-empty-mark">空</div>
      <p class="mrl-empty-title">没有匹配历史</p>
      <p class="mrl-empty-hint">前往简历专区发起岗位匹配，生成的简历会保存在这里。</p>
    </div>

    <!-- 分组列表 -->
    <div v-else class="mrl-groups">
      <section v-for="g in groups" :key="g.key" class="mrl-group">
        <header class="mrl-group-head">
          <h3 class="mrl-group-title">{{ groupTitle(g) }}</h3>
          <span v-if="g.matchScore != null" class="mrl-score">
            匹配 {{ Math.round(g.matchScore) }}%
          </span>
          <span class="mrl-group-time">{{ formatGroupTime(g.latestTime) }}</span>
          <span class="mrl-group-count">{{ g.items.length }} 个版本</span>
        </header>
        <div class="mrl-group-body">
          <MatchedResumeVersionCard
            v-for="v in g.items"
            :key="v.version_id"
            :version="v"
            @preview="onPreview"
          />
        </div>
      </section>
    </div>

    <!-- 预览弹窗 -->
    <div v-if="previewVisible" class="mrl-modal" @click.self="closePreview">
      <div class="mrl-modal-box">
        <header class="mrl-modal-head">
          <span class="mrl-modal-title">版本预览</span>
          <button class="mrl-modal-close" @click="closePreview" aria-label="关闭">×</button>
        </header>
        <div class="mrl-modal-body">
          <div v-if="previewLoading" class="mrl-modal-state">
            <span class="mrl-spinner"></span>
            <p>加载预览中…</p>
          </div>
          <div v-else-if="previewError" class="mrl-modal-state">
            <p>{{ previewError }}</p>
          </div>
          <template v-else-if="previewData">
            <img
              v-if="previewData.preview_urls[previewPage]"
              :src="previewData.preview_urls[previewPage]"
              class="mrl-modal-img"
              alt="简历版本预览"
            />
            <div v-if="previewData.preview_urls.length > 1" class="mrl-modal-nav">
              <button
                class="mrl-nav-btn"
                :disabled="previewPage === 0"
                @click="prevPage"
              >‹</button>
              <span class="mrl-nav-info">
                {{ previewPage + 1 }} / {{ previewData.preview_urls.length }}
              </span>
              <button
                class="mrl-nav-btn"
                :disabled="previewPage >= previewData.preview_urls.length - 1"
                @click="nextPage"
              >›</button>
            </div>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mrl {
  width: 100%;
}
.mrl-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 64px 24px;
  color: var(--text-muted, #888);
}
.mrl-error p {
  color: #dc2626;
}
.mrl-retry {
  padding: 6px 16px;
  border: 1px solid var(--border, #e8e8ea);
  border-radius: 6px;
  background: var(--card-bg, #fff);
  cursor: pointer;
}
.mrl-retry:hover {
  border-color: var(--accent, #0891b2);
  color: var(--accent, #0891b2);
}
.mrl-empty-mark {
  font-size: 28px;
  font-weight: 300;
  color: var(--text-muted, #bbb);
}
.mrl-empty-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text, #555);
}
.mrl-empty-hint {
  margin: 0;
  font-size: 13px;
  color: var(--text-muted, #999);
}

.mrl-groups {
  display: flex;
  flex-direction: column;
  gap: 28px;
}
.mrl-group-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-bottom: 10px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--border, #eee);
}
.mrl-group-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #1a1a1a);
}
.mrl-score {
  font-size: 12px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 10px;
  background: rgba(8, 145, 178, 0.1);
  color: #0891b2;
}
.mrl-group-time {
  font-size: 12px;
  color: var(--text-muted, #888);
}
.mrl-group-count {
  margin-left: auto;
  font-size: 12px;
  color: var(--text-muted, #aaa);
}
.mrl-group-body {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 14px;
}

.mrl-spinner {
  width: 22px;
  height: 22px;
  border: 2px solid var(--border, #e8e8ea);
  border-top-color: var(--accent, #0891b2);
  border-radius: 50%;
  animation: mrl-spin 0.8s linear infinite;
}
@keyframes mrl-spin {
  to { transform: rotate(360deg); }
}

/* —— 预览弹窗 —— */
.mrl-modal {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: 24px;
}
.mrl-modal-box {
  background: var(--card-bg, #fff);
  border-radius: 10px;
  max-width: 900px;
  width: 100%;
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.mrl-modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid var(--border, #eee);
}
.mrl-modal-title {
  font-size: 14px;
  font-weight: 600;
}
.mrl-modal-close {
  background: none;
  border: none;
  font-size: 22px;
  line-height: 1;
  cursor: pointer;
  color: var(--text-muted, #888);
  padding: 0 4px;
}
.mrl-modal-close:hover {
  color: var(--text, #1a1a1a);
}
.mrl-modal-body {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 16px;
  gap: 12px;
}
.mrl-modal-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 48px 0;
  color: var(--text-muted, #888);
}
.mrl-modal-img {
  max-width: 100%;
  height: auto;
  border: 1px solid var(--border, #eee);
  border-radius: 4px;
}
.mrl-modal-nav {
  display: flex;
  align-items: center;
  gap: 12px;
}
.mrl-nav-btn {
  width: 32px;
  height: 32px;
  border: 1px solid var(--border, #e8e8ea);
  border-radius: 6px;
  background: var(--card-bg, #fff);
  cursor: pointer;
  font-size: 18px;
  color: var(--text, #1a1a1a);
}
.mrl-nav-btn:hover:not(:disabled) {
  border-color: var(--accent, #0891b2);
  color: var(--accent, #0891b2);
}
.mrl-nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.mrl-nav-info {
  font-size: 13px;
  color: var(--text-muted, #888);
}
</style>
