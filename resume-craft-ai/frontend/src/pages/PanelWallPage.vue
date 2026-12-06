<script setup lang="ts">
/**
 * PanelWallPage — 功能墙（系统主界面入口）
 * --------------------------------------------------------------
 * 2026-08-17 重设计：4 张横条状功能卡片从左下到右上台阶式排列。
 *   - 个人知识库  → /wall/knowledge（星座墙：头像 + 4 信息卡 + SVG 连线）
 *   - 简历生成区  → /onboarding/guided（从 0 引导式生成新简历）
 *   - 简历工作台  → /workspace（简历库 + 分析/匹配）
 *   - 投递信息圈  → /workspace/delivery（投递岗位集中管理）
 *
 * 交互：
 * - 所有卡片点击：幕布收起（curtain-up）→ 导航（与原 wall 交互一致）
 * - 卡片 hover：上浮 + 阴影增强，并展示功能说明气泡
 */
import { ref, onMounted } from 'vue'
// 注：2026-09-13 移除 wall 页右下角「数据安全」徽标 + 隐私协议弹窗（产品需求）。
//       隐私协议文本整体迁到 LoginPage.vue 的勾选弹窗中复用。
import { useRouter } from 'vue-router'
import WallUserMenu from '../components/WallUserMenu.vue'

import imgBuildFirst from '../assets/docs/wall-image/buildfirst.png'
import imgResumeWs from '../assets/docs/wall-image/resumeworkspace.png'
import imgAppHub from '../assets/docs/wall-image/applicationhub.png'
import imgBasic from '../assets/docs/wall-image/basicinformation.png'

interface FuncCard {
  id: string
  title: string
  /** 鼠标悬停时展示的功能说明 */
  tooltip: string
  src?: string
  /** 台阶序号（0 最左下，3 最右上） */
  step: number
  /** 跳转路径 */
  to: string
  /** 主题色 */
  color: string
}

const CARDS: FuncCard[] = [
  {
    id: 'knowledge',
    title: '个人知识库',
    tooltip: '集中管理个人资料、经历与技能。上传简历后会自动沉淀内容，重复经历也在这里确认处理。',
    src: imgBasic,
    step: 0,
    to: '/wall/knowledge',
    color: '#3b82f6',
  },
  {
    id: 'generate',
    title: '简历生成区',
    tooltip: '跟随 AI 引导逐步补充信息，从零生成一份内容完整、结构清晰的简历。',
    src: imgBuildFirst,
    step: 1,
    to: '/onboarding/guided',
    color: '#8a5a3a',
  },
  {
    id: 'workspace',
    title: '简历工作台',
    tooltip: '查看和管理全部简历，并进行内容分析、岗位匹配和针对性优化。',
    src: imgResumeWs,
    step: 2,
    to: '/workspace',
    color: '#6b5b4e',
  },
  {
    id: 'delivery',
    title: '投递信息圈',
    tooltip: '集中记录投递岗位、当前进度和网申资料，方便后续查看与持续跟进。',
    src: imgAppHub,
    step: 3,
    to: '/workspace/delivery',
    color: '#5b6b5e',
  },
]

const router = useRouter()

const isLeaving = ref(false)        // 幕布收起中（导航离开）
const isEntering = ref(true)        // 幕布拉下中（刚进入页面）
const hoveredTooltip = ref<{ text: string; top: number; left: number } | null>(null)

/** 将说明气泡放在卡片上方；空间不足时自动展示在下方。 */
function positionTooltip(target: HTMLElement) {
  if (!hoveredTooltip.value) return

  const rect = target.getBoundingClientRect()
  const tooltipWidth = 300
  const estimatedHeight = 92
  const edgeGap = 16
  const cardGap = 12
  const hasRoomAbove = rect.top >= estimatedHeight + cardGap + edgeGap
  const top = hasRoomAbove
    ? rect.top - estimatedHeight - cardGap
    : rect.bottom + cardGap
  const left = Math.min(
    window.innerWidth - tooltipWidth - edgeGap,
    Math.max(edgeGap, rect.left + (rect.width - tooltipWidth) / 2),
  )

  hoveredTooltip.value = { ...hoveredTooltip.value, top, left }
}

function onCardEnter(card: FuncCard, event: MouseEvent) {
  hoveredTooltip.value = { text: card.tooltip, top: 0, left: 0 }
  positionTooltip(event.currentTarget as HTMLElement)
}

function onCardMove(event: MouseEvent) {
  positionTooltip(event.currentTarget as HTMLElement)
}

function onCardLeave() {
  hoveredTooltip.value = null
}

/** 幕布收起过渡：内容上卷 + 淡出 → 导航 */
function navigateWithCurtain(path: string) {
  if (isLeaving.value) return
  isLeaving.value = true
  setTimeout(() => {
    router.push(path)
  }, 420)
}

/** 所有卡片点击统一：先收起功能墙（幕布上卷）再导航 */
function onCardClick(card: FuncCard) {
  navigateWithCurtain(card.to)
}

// 2026-09-13：wall 页右下角「数据安全」徽标已移除，privacyOpen 状态相应清理。

onMounted(() => {
  // 入场幕布拉下
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      isEntering.value = false
    })
  })
})
</script>

<template>
  <div class="fw-wall">
    <!-- 左上角：品牌图标 -->
    <div class="fw-brand">
      <img class="fw-brand-mark" src="/logo.png" alt="FResume logo" />
      <span class="fw-brand-name">FResume</span>
    </div>

    <!-- 右上角：用户菜单 -->
    <div class="fw-user-menu">
      <WallUserMenu />
    </div>

    <main
      class="fw-stage"
      :class="{
        'curtain-up': isLeaving,
        'curtain-down': isEntering,
      }"
    >


      <!-- 台阶式卡片容器 -->
      <div class="fw-stairs">
        <div
          v-for="(c, i) in CARDS"
          :key="c.id"
          class="fw-card"
          :class="[`fw-card--step-${c.step}`]"
          :style="{
            '--card-color': c.color,
            animationDelay: (i * 0.12) + 's',
          }"
          @mouseenter="onCardEnter(c, $event)"
          @mousemove="onCardMove($event)"
          @mouseleave="onCardLeave"
          @click="onCardClick(c)"
        >
          <!-- 左侧媒体区 -->
          <div class="fw-card__media">
            <img v-if="c.src" :src="c.src" :alt="c.title" class="fw-card__img" draggable="false" />
          </div>
          <!-- 右侧正文 -->
          <div class="fw-card__body">
            <span class="fw-card__bar"></span>
            <h3 class="fw-card__title">{{ c.title }}</h3>
            <span class="fw-card__cta">点击进入 →</span>
          </div>
        </div>
      </div>
    </main>

  </div>

  <Teleport to="body">
    <Transition name="fw-tooltip">
      <div
        v-if="hoveredTooltip"
        class="fw-card__tooltip"
        :style="{
          top: hoveredTooltip.top + 'px',
          left: hoveredTooltip.left + 'px',
        }"
        role="tooltip"
      >
        <span class="fw-card__tooltip-mark" aria-hidden="true"></span>
        <span>{{ hoveredTooltip.text }}</span>
      </div>
    </Transition>
  </Teleport>

</template>

<style scoped>
.fw-wall {
  position: fixed;
  inset: 0;
  overflow: hidden;
  /* 背景图：public/wall.png，米色兜底（图片加载前/透明区显示） */

  background-image: url('/wall.png');
  background-size: cover;
  background-position: center center;
  background-repeat: no-repeat;
  font-family: 'DM Mono', monospace;
}

/* —— 左上角品牌图标 —— */
.fw-brand {
  position: absolute;
  top: 20px;
  left: 28px;
  z-index: 40;
  display: flex;
  align-items: center;
  gap: 10px;
  user-select: none;
  pointer-events: none;
}
.fw-brand-mark {
  width: 28px;
  height: 28px;
  object-fit: contain;
  border-radius: 4px;
  transform: rotate(-3deg);
  pointer-events: none;
}
.fw-brand-name {
  font-family: 'Noto Serif SC', serif;
  font-weight: 700;
  font-size: 18px;
  letter-spacing: 0.02em;
  color: rgba(42, 40, 37, 0.85);
}

/* —— 右上角用户菜单 —— */
.fw-user-menu {
  position: absolute;
  top: 20px;
  right: 28px;
  z-index: 40;
}

/* —— 画布 + 幕布过渡 —— */
.fw-stage {
  position: absolute;
  inset: 0;
  z-index: 5;
  overflow: hidden;
  transform-origin: top center;
  transition: transform 0.38s cubic-bezier(0.32, 0, 0.67, 0);
  display: flex;
  flex-direction: column;
}
.fw-stage::after {
  content: '';
  position: absolute;
  top: 0; left: 0; right: 0;
  height: 4px;
  background: linear-gradient(180deg, rgba(42,40,37,0.4), rgba(42,40,37,0.15));
  z-index: 100;
  pointer-events: none;
}
.fw-stage.curtain-down {
  transform: scaleY(0);
  transition: transform 0.45s cubic-bezier(0.34, 1.4, 0.64, 1);
}
.fw-stage.curtain-up {
  transform: scaleY(0) scaleX(1.06);
}

/* —— 台阶式卡片容器 —— */
.fw-stairs {
  flex: 1;
  position: relative;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 18px;
  padding: 16px 40px 90px;
}

/* —— 横条状功能卡片 —— */
.fw-card {
  position: relative;
  width: 420px;
  height: 150px;
  background: rgba(250, 246, 236, 0.94);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 8px 24px rgba(20, 22, 28, 0.14);
  cursor: pointer;
  user-select: none;
  display: flex;
  flex-direction: row;
  /* 台阶偏移变量 */
  --step-y: 0px;
  transform: translateY(var(--step-y));
  /* 入场动画 */
  animation: fw-card-in 0.6s cubic-bezier(0.34, 1.4, 0.64, 1) both;
  transition: transform 0.3s cubic-bezier(0.34, 1.4, 0.64, 1),
              box-shadow 0.3s ease,
              filter 0.3s ease;
  z-index: 2;
}

/* 台阶高度：每张卡片底部严格在上张顶部之上（不重叠的真阶梯）
   卡片高 150px，台阶偏移 160px → 每张底部在上张顶部之上 10px */
.fw-card--step-0 { --step-y: 0px; }
.fw-card--step-1 { --step-y: -160px; }
.fw-card--step-2 { --step-y: -320px; }
.fw-card--step-3 { --step-y: -480px; }

.fw-card:hover {
  transform: translateY(calc(var(--step-y) - 12px)) scale(1.03);
  box-shadow: 0 18px 44px rgba(20, 22, 28, 0.24);
  z-index: 10;
  filter: brightness(1.03);
}
.fw-card:active {
  transform: translateY(calc(var(--step-y) - 4px)) scale(1.01);
  transition-duration: 0.1s;
}

@keyframes fw-card-in {
  from {
    opacity: 0;
    transform: translateY(calc(var(--step-y) + 40px)) scale(0.92);
  }
  to {
    opacity: 1;
    transform: translateY(var(--step-y)) scale(1);
  }
}

/* —— 左侧媒体区 —— */
.fw-card__media {
  position: relative;
  width: 150px;
  height: 100%;
  flex-shrink: 0;
  background: linear-gradient(135deg, rgba(255,255,255,0.4), rgba(255,255,255,0.1));
  overflow: hidden;
}
.fw-card__img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  pointer-events: none;
  -webkit-user-drag: none;
  transition: transform 0.4s ease;
}
.fw-card:hover .fw-card__img {
  transform: scale(1.08);
}
/* —— 右侧正文 —— */
.fw-card__body {
  flex: 1;
  min-width: 0;
  padding: 16px 20px 16px 18px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 10px;
  border-left: 4px solid var(--card-color);
}
.fw-card__bar {
  width: 36px;
  height: 2px;
  background: var(--card-color);
  border-radius: 2px;
  margin-bottom: 4px;
}
.fw-card__title {
  margin: 4px 0 0;
  font-family: 'Noto Serif SC', serif;
  font-size: 22px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.92);
  letter-spacing: 0.02em;
  line-height: 1.2;
}
.fw-card__cta {
  margin-top: 0;
  font-family: 'DM Mono', monospace;
  font-size: 11px;
  font-weight: 600;
  color: var(--card-color);
  letter-spacing: 0.06em;
  transition: transform 0.2s ease;
}
.fw-card:hover .fw-card__cta {
  transform: translateX(4px);
}

/* —— 卡片悬停说明气泡 —— */
.fw-card__tooltip {
  position: fixed;
  z-index: 9999;
  box-sizing: border-box;
  width: 300px;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid rgba(128, 111, 82, 0.28);
  border-radius: 10px;
  background: rgba(250, 246, 236, 0.98);
  box-shadow: 0 12px 32px rgba(38, 34, 28, 0.18);
  color: rgba(42, 40, 37, 0.9);
  font-family: 'Noto Sans SC', sans-serif;
  font-size: 13px;
  line-height: 1.65;
  letter-spacing: 0.01em;
  pointer-events: none;
  backdrop-filter: blur(8px);
}
.fw-card__tooltip-mark {
  width: 6px;
  height: 6px;
  margin-top: 7px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: #8a5a3a;
  box-shadow: 0 0 0 3px rgba(138, 90, 58, 0.12);
}
.fw-tooltip-enter-active,
.fw-tooltip-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}
.fw-tooltip-enter-from,
.fw-tooltip-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

/* —— 响应式 ——
   台阶偏移始终 > 卡片高度，确保每张底部在上张顶部之上 */
@media (max-width: 1280px) {
  .fw-card { width: 360px; height: 140px; }
  .fw-card__media { width: 130px; }
  .fw-card__title { font-size: 20px; }
  .fw-card--step-0 { --step-y: 0px; }
  .fw-card--step-1 { --step-y: -150px; }
  .fw-card--step-2 { --step-y: -300px; }
  .fw-card--step-3 { --step-y: -450px; }
}
@media (max-width: 1024px) {
  .fw-stairs { gap: 14px; padding: 12px 20px 80px; }
  .fw-card { width: 320px; height: 130px; }
  .fw-card__media { width: 115px; }
  .fw-card__title { font-size: 18px; }
  .fw-card--step-0 { --step-y: 0px; }
  .fw-card--step-1 { --step-y: -140px; }
  .fw-card--step-2 { --step-y: -280px; }
  .fw-card--step-3 { --step-y: -420px; }
}
/* 小高度屏幕：进一步压缩台阶 */
@media (max-height: 800px) {
  .fw-card { height: 120px; }
  .fw-card__title { font-size: 18px; }
  .fw-card--step-0 { --step-y: 0px; }
  .fw-card--step-1 { --step-y: -130px; }
  .fw-card--step-2 { --step-y: -260px; }
  .fw-card--step-3 { --step-y: -390px; }
}
@media (max-width: 760px) {
  .fw-card__tooltip { display: none; }
  .fw-stairs {
    flex-direction: column;
    align-items: stretch;
    gap: 14px;
    padding: 16px 16px 90px;
  }
  .fw-card { width: 100%; height: 110px; }
  .fw-card__media { width: 110px; }
  .fw-card--step-0,
  .fw-card--step-1,
  .fw-card--step-2,
  .fw-card--step-3 { --step-y: 0px; }
}

</style>
