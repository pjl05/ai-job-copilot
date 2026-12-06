<script setup lang="ts">
/**
 * DashboardPanel — v3 工作区右侧默认视图（设计文档 5.5）
 *
 * 替代 v2 DashboardPage 的 6 卡片导航，适配右侧面板宽度（2 列网格）。
 * 点击卡片 → router.push 到对应功能面板路由。
 *
 * 底部保留粒子画布入口（决策6：独立全屏页面）。
 */
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useResumeStore } from '@/stores/resume'

const router = useRouter()
const authStore = useAuthStore()
const resumeStore = useResumeStore()

const displayName = computed(() => {
  const email = authStore.user?.email || ''
  return email.split('@')[0] || '朋友'
})

const isDemo = computed(() => authStore.isDemo)
const resumeStatus = computed(() => {
  const r = resumeStore.latestResume
  if (!r) return null
  const map: Record<string, string> = {
    pending: '待解析',
    parsing: '解析中…',
    parsed: '已就绪',
    ocring: '处理中…',
    ocr_done: '已就绪',
    failed: '解析失败',
  }
  return map[r.status] || r.status
})

onMounted(async () => {
  if (authStore.isLoggedIn && !resumeStore.checked) {
    try {
      await resumeStore.fetchMyResumes()
    } catch {
      /* 401 由全局拦截器处理 */
    }
  }
})

interface FeatureCard {
  key: string
  num: string
  title: string
  subtitle: string
  description: string
  target: string
  icon: string
}

const cards: FeatureCard[] = [
  {
    key: 'sections',
    num: '01',
    title: '简历分析',
    subtitle: 'Resume Sections',
    description: 'AI 深度解析每个段落，提取关注点，支持追问对话。',
    target: '/workspace/sections',
    icon: '析',
  },
  {
    key: 'matching',
    num: '02',
    title: '岗位匹配',
    subtitle: 'Job Matching',
    description: '上传 JD 截图，AI 解析并给出匹配分数与策略建议。',
    target: '/workspace/job-matching/new',
    icon: '匹',
  },
  {
    key: 'recommendation',
    num: '03',
    title: '岗位推荐',
    subtitle: 'Job Recommendation',
    description: '基于简历背景推荐适合投递的方向与薪资范围。',
    target: '/workspace/job-recommendation',
    icon: '荐',
  },
  {
    key: 'company-jobs',
    num: '04',
    title: '大厂招聘',
    subtitle: 'Company Jobs',
    description: '18 家大厂精准推荐，按匹配度排序，一键投递。',
    target: '/workspace/company-jobs',
    icon: '厂',
  },
  {
    key: 'interview-guides',
    num: '05',
    title: '面试指南',
    subtitle: 'Interview Guide',
    description: '针对性生成面试准备清单，常见问题与回答策略。',
    target: '/workspace/interview-guides',
    icon: '面',
  },
  {
    key: 'quickfill',
    num: '06',
    title: '信息墙',
    subtitle: 'Profile',
    description: '维护个人源信息（基本 / 教育 / 奖项 / 社交），自动快照到岗位网申包。',
    target: '/workspace/delivery',
    icon: '填',
  },
]

function go(target: string) {
  router.push(target)
}

function goCanvas() {
  router.push('/canvas')
}

function goReupload() {
  router.push('/upload')
}
</script>

<template>
  <div class="dashboard-panel">
    <!-- 欢迎区 -->
    <header class="dp-hero reveal">
      <div class="dp-hero-left">
        <p class="mono-tag dp-eyebrow">§ 工作区 · Dashboard</p>
        <h1 class="dp-title">
          欢迎回来，<em>{{ displayName }}</em>
        </h1>
        <p class="dp-lede">
          <span v-if="resumeStatus === '已就绪'">你的简历已就绪，选择功能开始精修。</span>
          <span v-else-if="resumeStatus === '解析中…' || resumeStatus === '处理中…'">简历正在解析中，请稍候片刻…</span>
          <span v-else-if="resumeStatus === '解析失败'">简历解析失败，请重新上传。</span>
          <span v-else>选择功能开始体验。</span>
        </p>
      </div>
      <div class="dp-hero-right">
        <div v-if="isDemo" class="dp-demo-tag">
          <span class="dot"></span>
          <span>体验模式</span>
        </div>
        <button class="dp-reupload" @click="goReupload">
          重新上传 <span class="arrow">↗</span>
        </button>
      </div>
    </header>

    <!-- 功能卡片网格 -->
    <div class="dp-grid reveal">
      <button
        v-for="card in cards"
        :key="card.key"
        class="dp-card"
        @click="go(card.target)"
      >
        <div class="dp-card-head">
          <span class="dp-card-icon">{{ card.icon }}</span>
          <span class="dp-card-num mono-tag">{{ card.num }}</span>
        </div>
        <h3 class="dp-card-title">{{ card.title }}</h3>
        <p class="dp-card-sub">{{ card.subtitle }}</p>
        <p class="dp-card-desc">{{ card.description }}</p>
        <span class="dp-card-arrow">→</span>
      </button>
    </div>

    <!-- 粒子画布入口（决策6：独立全屏页面） -->
    <div class="dp-canvas-entry reveal" @click="goCanvas">
      <div class="dp-canvas-left">
        <span class="dp-canvas-icon">画</span>
        <div>
          <p class="dp-canvas-title">进入简历画布</p>
          <p class="dp-canvas-desc">拖拽式重新编排简历区块，连线展示逻辑关系（独立全屏）</p>
        </div>
      </div>
      <span class="dp-canvas-arrow">→</span>
    </div>
  </div>
</template>

<style scoped>
.dashboard-panel {
  padding: 32px 40px 48px;
  max-width: 820px;
  margin: 0 auto;
}

/* —— 欢迎区 —— */
.dp-hero {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 20px;
  margin-bottom: 36px;
  padding-bottom: 24px;
  border-bottom: 1px solid var(--gray-faint);
}
.dp-hero-left {
  min-width: 0;
}
.dp-eyebrow {
  color: var(--accent);
  letter-spacing: 0.2em;
  margin: 0 0 8px;
}
.dp-title {
  font-family: var(--font-serif-cn);
  font-size: 28px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 8px;
  letter-spacing: 0.03em;
}
.dp-title em {
  font-style: normal;
  color: var(--accent);
}
.dp-lede {
  font-family: var(--font-body);
  font-size: 14px;
  color: var(--muted);
  margin: 0;
  line-height: 1.6;
}
.dp-hero-right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
  flex-shrink: 0;
}
.dp-demo-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  background: var(--accent-soft);
  border: 1px solid var(--accent);
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.15em;
  color: var(--accent);
}
.dp-demo-tag .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: dp-pulse 1.6s ease-in-out infinite;
}
@keyframes dp-pulse {
  0%, 100% { opacity: 0.5; }
  50% { opacity: 1; }
}
.dp-reupload {
  background: none;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  padding: 6px 14px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.15em;
  color: var(--muted);
  cursor: pointer;
  transition: all 0.2s;
}
.dp-reupload:hover {
  border-color: var(--ink);
  color: var(--ink);
  background: var(--paper-warm);
}
.dp-reupload .arrow {
  font-family: var(--font-display);
}

/* —— 功能卡片网格 —— */
.dp-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
  margin-bottom: 32px;
}
@media (max-width: 640px) {
  .dp-grid {
    grid-template-columns: 1fr;
  }
}
.dp-card {
  position: relative;
  text-align: left;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: var(--r-md);
  padding: 20px 22px 22px;
  cursor: pointer;
  transition: all 0.25s cubic-bezier(0.25, 0.1, 0.25, 1);
  overflow: hidden;
}
.dp-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  width: 3px;
  height: 100%;
  background: var(--accent);
  transform: scaleY(0);
  transform-origin: top;
  transition: transform 0.3s ease;
}
.dp-card:hover {
  border-color: var(--ink);
  background: var(--paper-warm);
  transform: translateY(-2px);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.06);
}
.dp-card:hover::before {
  transform: scaleY(1);
}
.dp-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
}
.dp-card-icon {
  width: 36px;
  height: 36px;
  border-radius: var(--r-sm);
  background: var(--ink);
  color: var(--paper);
  font-family: var(--font-serif-cn);
  font-size: 18px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.25s;
}
.dp-card:hover .dp-card-icon {
  transform: rotate(-5deg) scale(1.05);
}
.dp-card-num {
  color: var(--gray-light);
  letter-spacing: 0.2em;
  font-size: 10px;
}
.dp-card-title {
  font-family: var(--font-serif-cn);
  font-size: 17px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 2px;
  letter-spacing: 0.03em;
}
.dp-card-sub {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.12em;
  color: var(--gray-mid);
  margin: 0 0 10px;
  text-transform: uppercase;
}
.dp-card-desc {
  font-family: var(--font-body);
  font-size: 13px;
  line-height: 1.6;
  color: var(--muted);
  margin: 0;
}
.dp-card-arrow {
  position: absolute;
  bottom: 18px;
  right: 18px;
  font-family: var(--font-display);
  font-size: 18px;
  color: var(--gray-light);
  transition: all 0.25s;
}
.dp-card:hover .dp-card-arrow {
  color: var(--accent);
  transform: translateX(4px);
}

/* —— 画布入口 —— */
.dp-canvas-entry {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px;
  background: var(--ink);
  color: var(--paper);
  border-radius: var(--r-md);
  cursor: pointer;
  transition: all 0.25s;
}
.dp-canvas-entry:hover {
  transform: translateY(-2px);
  box-shadow: 0 6px 20px rgba(10, 14, 26, 0.25);
}
.dp-canvas-left {
  display: flex;
  align-items: center;
  gap: 16px;
}
.dp-canvas-icon {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  border: 1px solid rgba(245, 240, 232, 0.2);
  font-family: var(--font-serif-cn);
  font-size: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--paper);
  flex-shrink: 0;
}
.dp-canvas-title {
  font-family: var(--font-serif-cn);
  font-size: 15px;
  font-weight: 600;
  margin: 0 0 4px;
  letter-spacing: 0.03em;
}
.dp-canvas-desc {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--gray-light);
  margin: 0;
  line-height: 1.5;
}
.dp-canvas-arrow {
  font-family: var(--font-display);
  font-size: 20px;
  color: var(--paper);
  transition: transform 0.25s;
}
.dp-canvas-entry:hover .dp-canvas-arrow {
  transform: translateX(4px);
}
</style>
