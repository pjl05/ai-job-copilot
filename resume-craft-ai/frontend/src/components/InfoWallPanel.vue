<script setup lang="ts">
/**
 * InfoWallPanel — 信息墙主面板（投递专区）
 * --------------------------------------------------------------
 * 渲染 4 张大的可点击卡片（一类一张，聚合展示）：
 *   - basic        基本信息
 *   - education    教育经历（多条聚合为 1 张，详情内可上一条/下一条/新增）
 *   - awards       个人奖项（自由文本）
 *   - socials      社交账号（多条聚合为 1 张，详情内可上一条/下一条/新增）
 *
 * - 点击任一大卡片打开 CardDetailView 查看 / 编辑 / 复制
 * - 教育经历 / 社交账号支持多条，在详情视图内用 ‹ › 切换、+ 新增
 *
 * 2026-09：去掉首次进入的 5 步 OnboardingGuide modal 触发（基本/教育/奖项
 * 现由简历解析自动回填到 user_profile_source）。用户首次进入时不再弹引导；
 * 缺失项（如社交账号）由其他组件在合适位置提示。
 *
 * 2026-08-04：卡片数据/字段/保存/导航逻辑抽取到 useInfoWallCards composable，
 * 与 PanelWallPage 共用。本组件仅保留投递专区特有的 UI 状态（新增下拉）。
 */
import { ref, onMounted } from 'vue'
import { useUserProfileSourceStore } from '../stores/userProfileSource'
import PanelShell from './PanelShell.vue'
import CardDetailView from './CardDetailView.vue'
import { useInfoWallCards } from '../composables/useInfoWallCards'

const store = useUserProfileSourceStore()
const {
  cards,
  detailCard,
  detailFields,
  detailNav,
  toast,
  totalCards,
  filledCards,
  themeOf,
  selectCard,
  closeDetail,
  saveFields,
  prevCard,
  nextCard,
  addEntry,
  addEducation,
  addSocial,
  deleteCurrentCard,
} = useInfoWallCards()

// 模板事件别名（保持模板不变）
const onSelect = selectCard
const onSaveFields = saveFields
const onDetailPrev = prevCard
const onDetailNext = nextCard
const onDetailAdd = addEntry

// 新增下拉菜单（投递专区工具栏入口）
const addMenuOpen = ref(false)

// ====== 初始化 ======
onMounted(async () => {
  if (!store.loaded) {
    try { await store.fetchSource() } catch { /* 忽略 */ }
  }
})
</script>

<template>
  <PanelShell :hide-header="true" :body-fill="true">
    <div class="iw-root">
    <!-- 工具栏 -->
    <div class="iw-bar">
      <div class="iw-bar-left">
        <h2 class="iw-bar-title font-display">信息墙</h2>
        <span class="iw-bar-stat mono-tag">{{ filledCards }}/{{ totalCards }} 已完善</span>
      </div>
      <div class="iw-bar-right">
        <div class="iw-add">
          <button class="iw-chip iw-chip--primary" type="button" @click="addMenuOpen = !addMenuOpen">
            + 新增 <span class="iw-add-caret">▾</span>
          </button>
          <Transition name="iw-menu">
            <div v-if="addMenuOpen" class="iw-add-menu">
              <button type="button" @click="addEducation">教育经历</button>
              <button type="button" @click="addSocial">社交账号</button>
            </div>
          </Transition>
        </div>
      </div>
    </div>

    <!-- 4 张大卡片网格 -->
    <div class="iw-grid-scroll">
      <div class="iw-grid">
        <button
          v-for="c in cards"
          :key="c.id"
          type="button"
          class="iw-bigcard"
          :class="[`iw-bigcard--${c.type}`, { 'is-empty': c.fieldCount === 0 }]"
          :style="{ '--card-color': themeOf(c.type).color }"
          @click="onSelect(c.id)"
        >
          <span class="iw-bigcard__bar"></span>
          <div class="iw-bigcard__top">
            <span class="iw-bigcard__type">{{ themeOf(c.type).icon }} {{ themeOf(c.type).label }}</span>
            <span class="iw-bigcard__badge">{{ c.fieldCount }}/{{ c.totalCount }}</span>
          </div>
          <h3 class="iw-bigcard__title">{{ c.title }}</h3>
          <p v-if="c.subtitle" class="iw-bigcard__subtitle">{{ c.subtitle }}</p>
          <p class="iw-bigcard__summary">{{ c.summary }}</p>
          <span class="iw-bigcard__cta">
            {{ c.fieldCount === 0 ? '点击填写' : '点击查看 / 编辑' }} →
          </span>
        </button>
      </div>
    </div>

    <!-- 详情视图 -->
    <CardDetailView
      v-if="detailCard"
      :card="detailCard"
      :fields="detailFields"
      :nav="detailNav"
      @close="closeDetail"
      @save="onSaveFields"
      @prev="onDetailPrev"
      @next="onDetailNext"
      @add="onDetailAdd"
    />

    <!-- 删除浮按钮（education / socials 单条记录可删） -->
    <button
      v-if="detailCard && !['basic-0','awards-0'].includes(detailCard.id)"
      class="iw-del-fab"
      type="button"
      @click="deleteCurrentCard"
      aria-label="删除此条记录"
    >删除此条</button>

    <!-- toast -->
    <Transition name="iw-toast">
      <div v-if="toast" class="iw-toast">{{ toast }}</div>
    </Transition>
    </div>
  </PanelShell>
</template>

<style scoped>
.iw-root {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
.iw-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 28px 12px;
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
  flex-shrink: 0;
  background: var(--paper, #fffdf7);
}
.iw-bar-left { display: flex; align-items: baseline; gap: 12px; }
.iw-bar-title {
  font-family: var(--font-serif-cn, serif);
  font-size: 20px; font-weight: 600; color: var(--ink, #1a1a1a); margin: 0;
}
.iw-bar-stat { font-size: 11px; color: var(--muted, #888); letter-spacing: 0.08em; }
.iw-bar-right { display: flex; align-items: center; gap: 8px; }

.iw-chip {
  padding: 7px 14px;
  border-radius: 7px;
  border: 1px solid var(--gray-faint, #ece7dc);
  background: var(--surface, #fff);
  color: var(--ink, #1a1a1a);
  font-size: 13px; font-weight: 500;
  cursor: pointer;
  transition: all 0.15s;
}
.iw-chip:hover { border-color: var(--ink, #1a1a1a); }
.iw-chip--primary { background: var(--ink, #1a1a1a); color: var(--bg, #fff); border-color: var(--ink, #1a1a1a); }
.iw-chip--primary:hover { opacity: 0.9; }

/* 新增下拉 */
.iw-add { position: relative; }
.iw-add-caret { font-size: 10px; margin-left: 2px; }
.iw-add-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  min-width: 140px;
  background: var(--surface, #fff);
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 8px;
  box-shadow: 0 6px 18px rgba(20,22,28,0.12);
  padding: 4px;
  z-index: 20;
  display: flex;
  flex-direction: column;
}
.iw-add-menu button {
  padding: 8px 12px;
  border: none;
  background: transparent;
  color: var(--ink, #1a1a1a);
  font-size: 13px;
  text-align: left;
  border-radius: 5px;
  cursor: pointer;
  transition: background 0.13s;
}
.iw-add-menu button:hover { background: rgba(20,22,28,0.05); }
.iw-menu-enter-active, .iw-menu-leave-active { transition: opacity 0.15s, transform 0.15s; }
.iw-menu-enter-from, .iw-menu-leave-to { opacity: 0; transform: translateY(-4px); }

/* —— 4 张大卡片网格 —— */
.iw-grid-scroll {
  flex: 1;
  overflow: auto;
  min-height: 0;
  padding: 28px 40px 40px;
  background:
    radial-gradient(circle at 1px 1px, rgba(20,22,28,0.05) 1px, transparent 0) 0 0 / 22px 22px,
    var(--bg, #faf8f3);
}
.iw-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
  max-width: 1080px;
  margin: 0 auto;
}

.iw-bigcard {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 22px 24px 20px 28px;
  min-height: 200px;
  background: var(--paper, #fffdf7);
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 14px;
  box-shadow: 0 2px 10px rgba(20,22,28,0.05);
  cursor: pointer;
  text-align: left;
  font-family: var(--font-body);
  color: var(--ink, #1a1a1a);
  transition: transform 0.18s, box-shadow 0.18s, border-color 0.18s;
  overflow: hidden;
}
.iw-bigcard:hover {
  transform: translateY(-3px);
  box-shadow: 0 8px 22px rgba(20,22,28,0.1);
  border-color: var(--card-color);
}
.iw-bigcard.is-empty {
  background: linear-gradient(to bottom right, color-mix(in srgb, var(--card-color) 4%, var(--paper, #fffdf7)), var(--paper, #fffdf7));
  border-style: dashed;
}
.iw-bigcard__bar {
  position: absolute;
  left: 0; top: 16px; bottom: 16px;
  width: 5px;
  border-radius: 0 3px 3px 0;
  background: var(--card-color);
}
.iw-bigcard__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.iw-bigcard__type {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--card-color);
  text-transform: uppercase;
}
.iw-bigcard__badge {
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  color: var(--muted, #888);
  background: rgba(20,22,28,0.04);
  padding: 2px 9px;
  border-radius: 10px;
  flex-shrink: 0;
}
.iw-bigcard.is-empty .iw-bigcard__badge {
  background: color-mix(in srgb, var(--card-color) 12%, transparent);
  color: var(--card-color);
}
.iw-bigcard__title {
  font-family: var(--font-serif-cn, serif);
  font-size: 22px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  margin: 6px 0 0;
  line-height: 1.25;
}
.iw-bigcard__subtitle {
  font-size: 13px;
  color: var(--muted, #888);
  margin: 2px 0 0;
}
.iw-bigcard__summary {
  font-size: 13.5px;
  color: var(--ink-soft, #555);
  margin: 10px 0 0;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  flex: 1;
}
.iw-bigcard.is-empty .iw-bigcard__summary {
  color: var(--muted, #aaa);
  font-style: italic;
}
.iw-bigcard__cta {
  margin-top: 14px;
  font-size: 12px;
  font-weight: 600;
  color: var(--card-color);
  letter-spacing: 0.04em;
}

@media (max-width: 760px) {
  .iw-grid { grid-template-columns: 1fr; }
  .iw-grid-scroll { padding: 20px 20px 32px; }
}

/* 删除浮按钮 */
.iw-del-fab {
  position: absolute;
  bottom: 24px;
  right: 28px;
  padding: 9px 16px;
  border-radius: 8px;
  border: 1px solid #fca5a5;
  background: #fff;
  color: #dc2626;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  z-index: 35;
  box-shadow: 0 4px 12px rgba(220,38,38,0.15);
  transition: all 0.15s;
}
.iw-del-fab:hover { background: #dc2626; color: #fff; border-color: #dc2626; }

/* toast */
.iw-toast {
  position: absolute;
  bottom: 28px;
  left: 50%;
  transform: translateX(-50%);
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
  padding: 9px 18px;
  border-radius: 20px;
  font-size: 13px;
  box-shadow: 0 4px 14px rgba(0,0,0,0.2);
  z-index: 45;
}
.iw-toast-enter-active, .iw-toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.iw-toast-enter-from, .iw-toast-leave-to { opacity: 0; transform: translate(-50%, 8px); }
</style>
