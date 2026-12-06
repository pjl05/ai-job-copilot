<script setup lang="ts">
/**
 * ProfileCenterPanel — v5 "个人专区" 主面板（P7 重构）
 *
 * 顶部 Tab 切换两个模块：
 *   - 简历库：ResumeCard 网格 + 首页 PNG 缩略图（用户手动上传的 word 简历）
 *   - 匹配简历库：MatchedResumeLibraryPanel（岗位匹配生成的简历版本，按 jm 分组）
 *
 * 数据流：
 *   - 简历：resumeStore.resumes（已登录态由 router 守卫预取）
 *   - 匹配简历：useMatchedResumeLibrary（懒加载由 MatchedResumeLibraryPanel onMounted 触发）
 *
 * 保留：上传新简历入口、空状态、加载态。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useResumeStore } from '@/stores/resume'
import ResumeCard from './ResumeCard.vue'
import MatchedResumeLibraryPanel from './MatchedResumeLibraryPanel.vue'
import { useMatchedResumeLibrary } from '@/composables/useMatchedResumeLibrary'

type Tab = 'resumes' | 'matched'

const route = useRoute()
const router = useRouter()
const resumeStore = useResumeStore()
// P6：匹配简历库（模块级单例，懒加载由 MatchedResumeLibraryPanel onMounted 触发）
const matchedLib = useMatchedResumeLibrary()
const matchedCount = computed(() => matchedLib.versions.value.length)

const activeTab = ref<Tab>('resumes')

// —— 简历数据 ——
const resumes = computed(() => resumeStore.resumes)
const resumeCount = computed(() => resumes.value.length)

function goUpload() {
  router.push('/upload')
}

onMounted(async () => {
  // P7：从面试指南返回时带 ?tab=matched → 自动切到匹配简历库 Tab
  const tab = route.query.tab
  if (tab === 'matched') activeTab.value = 'matched'
  if (!resumeStore.checked) {
    try {
      await resumeStore.fetchMyResumes()
    } catch {
      /* 401 由全局拦截器处理 */
    }
  }
})
</script>

<template>
  <div class="pc">
    <!-- Tab 栏（含上传入口，简化头部） -->
    <nav class="pc-tabs" role="tablist">
      <div class="pc-tabs-left">
        <button
          class="pc-tab"
          :class="{ active: activeTab === 'resumes' }"
          role="tab"
          :aria-selected="activeTab === 'resumes'"
          @click="activeTab = 'resumes'"
        >
          <span class="pc-tab-icon">简</span>
          <span class="pc-tab-label">简历库</span>
          <span class="pc-tab-count">{{ resumeCount }}</span>
        </button>
        <button
          class="pc-tab"
          :class="{ active: activeTab === 'matched' }"
          role="tab"
          :aria-selected="activeTab === 'matched'"
          @click="activeTab = 'matched'"
        >
          <span class="pc-tab-icon">配</span>
          <span class="pc-tab-label">匹配简历库</span>
          <span class="pc-tab-count">{{ matchedLib.loaded ? matchedCount : '··' }}</span>
        </button>
      </div>
      <button v-if="activeTab === 'resumes'" class="pc-upload" @click="goUpload">
        <span class="plus">+</span> 上传新简历
      </button>
    </nav>

    <!-- 滚动主体：.pc-body 全宽承载滚动条（贴右边缘），.pc-inner 居中限宽 -->
    <div class="pc-body">
      <div class="pc-inner">

    <!-- ===== 简历库 Tab ===== -->
    <section v-show="activeTab === 'resumes'" class="pc-tabpanel" role="tabpanel">
      <div v-if="resumeStore.loading && resumeCount === 0" class="pc-state">
        <span class="pc-spinner"></span>
        <p>加载中…</p>
      </div>

      <div v-else-if="resumeCount === 0" class="pc-state pc-empty">
        <div class="pc-empty-mark">空</div>
        <p>还没有上传过简历。</p>
        <button class="pc-upload" @click="goUpload">立即上传</button>
      </div>

      <div v-else class="pc-grid">
        <ResumeCard
          v-for="(r, idx) in resumes"
          :key="r.id"
          :resume="r"
          :index="idx"
          :total="resumeCount"
        />
      </div>
    </section>

    <!-- ===== 匹配简历库 Tab ===== -->
    <section v-show="activeTab === 'matched'" class="pc-tabpanel" role="tabpanel">
      <MatchedResumeLibraryPanel />
    </section>

      </div>
    </div>
  </div>
</template>

<style scoped>
/*
 * 布局骨架（对齐 DeliveryCenterPanel 的 v4 专区约定）：
 *   .pc        全宽 flex 列，撑满高度，不自身滚动
 *   .pc-tabs   固定 Tab 栏（不滚动），居中限宽；右侧承载上传入口
 *   .pc-body   全宽滚动容器 —— 滚动条贴视口右边缘（不在中间）
 *   .pc-inner  滚动区内部居中限宽 1200px 内容
 */
.pc {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

/* —— Tab 栏（含上传入口） —— */
.pc-tabs {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 4px;
  width: 100%;
  max-width: 1200px;
  margin: 28px auto 24px;
  padding: 0 40px;
  border-bottom: 1px solid var(--gray-faint);
}
.pc-tabs-left {
  display: flex;
  gap: 4px;
}

/* —— 上传按钮 —— */
.pc-upload {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  background: var(--ink);
  color: var(--paper);
  border: 1px solid var(--ink);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 13px;
  cursor: pointer;
  transition: all 0.18s;
  flex-shrink: 0;
}
.pc-upload:hover {
  background: var(--accent);
  border-color: var(--accent);
}
.pc-upload .plus {
  font-size: 16px;
  line-height: 1;
}

/* —— 滚动主体：全宽承载滚动条，贴视口右边缘 —— */
.pc-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: var(--gray-mid) transparent;
}
.pc-body::-webkit-scrollbar {
  width: 8px;
}
.pc-body::-webkit-scrollbar-track {
  background: transparent;
}
.pc-body::-webkit-scrollbar-thumb {
  background: var(--gray-faint);
  border-radius: 4px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
.pc-body::-webkit-scrollbar-thumb:hover {
  background: var(--gray-mid);
  background-clip: padding-box;
}

/* —— 滚动区内部居中限宽内容 —— */
.pc-inner {
  width: 100%;
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 40px 80px;
}
.pc-tab {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 12px 20px 14px;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  cursor: pointer;
  font-family: var(--font-body);
  font-size: 14px;
  color: var(--muted);
  transition: all 0.2s ease;
  margin-bottom: -1px;
}
.pc-tab:hover {
  color: var(--ink);
}
.pc-tab.active {
  color: var(--ink);
  border-bottom-color: var(--ink);
}
.pc-tab-icon {
  width: 24px;
  height: 24px;
  border-radius: 4px;
  background: var(--paper-warm);
  border: 1px solid var(--gray-faint);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-serif-cn);
  font-size: 12px;
  font-weight: 600;
  transition: all 0.2s;
}
.pc-tab.active .pc-tab-icon {
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
}
.pc-tab-label {
  font-weight: 500;
  letter-spacing: 0.02em;
}
.pc-tab-count {
  font-family: var(--font-mono);
  font-size: 11px;
  padding: 1px 7px;
  background: var(--bg-deep, #f4f1ec);
  border-radius: 999px;
  color: var(--muted);
  letter-spacing: 0.02em;
}
.pc-tab.active .pc-tab-count {
  background: var(--accent);
  color: var(--paper);
}

/* —— 卡片网格 —— */
.pc-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 20px;
}
@media (max-width: 1199px) and (min-width: 768px) {
  .pc-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 767px) {
  .pc-grid {
    grid-template-columns: 1fr;
  }
  .pc-tabs {
    padding: 0 20px;
  }
  .pc-inner {
    padding: 0 20px 60px;
  }
}

/* —— 状态卡片 —— */
.pc-state {
  padding: 64px 24px;
  text-align: center;
  color: var(--muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.pc-state p {
  margin: 0;
  font-family: var(--font-body);
  font-size: 14px;
}
.pc-empty-mark {
  width: 56px;
  height: 56px;
  margin: 0 auto;
  border-radius: 50%;
  background: var(--ink);
  color: var(--paper);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-size: 22px;
}

.pc-spinner {
  width: 32px;
  height: 32px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: pc-spin 0.8s linear infinite;
}
@keyframes pc-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .pc-spinner {
    animation: none;
  }
  .pc-tab,
  .pc-upload {
    transition: none;
  }
}
</style>
