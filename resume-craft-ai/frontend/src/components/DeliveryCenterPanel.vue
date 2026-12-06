<script setup lang="ts">
/**
 * DeliveryCenterPanel — 投递专区主面板
 *
 * 四个标签页：
 *  - 大厂公司区：实时招聘信息流
 *  - 秋招信息源：秋招公告聚合
 *  - 岗位网申包：每次岗位匹配生成的 JD 适配网申信息包
 *  - 投递记录册：独立记录每次投递及个人备注
 *
 * 路由 query.tab=appack 可直接切到岗位网申包 tab（从匹配专区跳转过来）。
 */
import { ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import CompanyJobsPanel from './CompanyJobsPanel.vue'
import AutumnSourcePageShell from './AutumnSourceShell.vue'
import ApplicationPackPanel from './ApplicationPackPanel.vue'
import ApplicationRecordPanel from './ApplicationRecordPanel.vue'

type TabKey = 'company' | 'autumn' | 'appack' | 'records'

const tabs: { key: TabKey; label: string }[] = [
  { key: 'company',  label: '大厂公司区' },
  { key: 'autumn',   label: '秋招信息源' },
  { key: 'records',  label: '投递记录册' },
]

const route = useRoute()
const router = useRouter()

/** 从 query.tab 推导初始 tab（无效值回退到 company）。 */
function resolveInitialTab(): TabKey {
  const q = route.query.tab
  if (typeof q === 'string' && tabs.some((t) => t.key === q)) {
    return q as TabKey
  }
  return 'company'
}

const active = ref<TabKey>(resolveInitialTab())
const compRef = shallowRef<InstanceType<typeof CompanyJobsPanel> | null>(null)

function onTabClick(k: TabKey) {
  active.value = k
  // 同步到 URL（无歧义回退 / 浏览器后退按钮可用）
  router.replace({
    query: k === 'company' ? {} : { tab: k },
  })
}

// 监听路由 query.tab 变化（从匹配专区跳转过来时切 tab）
watch(
  () => route.query.tab,
  (q) => {
    if (typeof q === 'string' && tabs.some((t) => t.key === q)) {
      active.value = q as TabKey
    } else if (!q) {
      active.value = 'company'
    }
  },
)
</script>

<template>
  <div class="dc">
    <!-- 标签栏 -->
    <nav class="dc-tabs">
      <div class="dc-tabs-inner">
        <button
          v-for="t in tabs"
          :key="t.key"
          class="dc-tab"
          :class="{ active: active === t.key }"
          @click="onTabClick(t.key)"
          type="button"
        >
          <span class="dc-tab-label">{{ t.label }}</span>
        </button>
      </div>
    </nav>

    <!-- 内容区 -->
    <div class="dc-body">
      <div v-show="active === 'company'" class="dc-pane">
        <CompanyJobsPanel ref="compRef" />
      </div>
      <div v-show="active === 'autumn'" class="dc-pane">
        <AutumnSourcePageShell />
      </div>
      <div v-show="active === 'appack'" class="dc-pane dc-pane--fill">
        <ApplicationPackPanel />
      </div>
      <div v-show="active === 'records'" class="dc-pane dc-pane--fill">
        <ApplicationRecordPanel />
      </div>
    </div>
  </div>
</template>

<style scoped>
.dc {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

/* —— 标签栏 —— */
.dc-tabs {
  border-bottom: 1px solid var(--gray-faint);
  background: var(--paper);
}
/* 按钮组居中到内容最大宽度，与下方内容左边缘对齐 */
.dc-tabs-inner {
  display: flex;
  gap: 4px;
  max-width: 1200px;
  margin-inline: auto;
  padding: 20px 28px 0;
}

.dc-tab {
  position: relative;
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 12px 20px 14px;
  background: transparent;
  border: none;
  border-radius: 6px 6px 0 0;
  font-family: var(--font-body);
  cursor: pointer;
  transition: color 0.18s, background 0.18s;
  color: var(--muted);
}

.dc-tab:hover {
  color: var(--ink);
  background: rgba(20, 22, 28, 0.04);
}

.dc-tab.active {
  color: var(--ink);
  background: var(--bg);
}

.dc-tab::after {
  content: '';
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: -1px;
  height: 2px;
  background: transparent;
  transition: background 0.18s;
}
.dc-tab.active::after {
  background: var(--accent);
}

.dc-tab-label {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.05em;
}

/* —— 内容区 —— */
.dc-body {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
  scrollbar-width: thin;
  scrollbar-color: var(--gray-faint) transparent;
}
/* 细纸色滚动条（墨印书香风格） */
.dc-body::-webkit-scrollbar {
  width: 8px;
}
.dc-body::-webkit-scrollbar-track {
  background: transparent;
}
.dc-body::-webkit-scrollbar-thumb {
  background: var(--gray-faint);
  border-radius: 4px;
}
.dc-body::-webkit-scrollbar-thumb:hover {
  background: var(--muted);
}

/* 内容面板居中约束：宽屏左右留白，窄屏自动回退全宽。
   不限制高度，让内容自然撑高，由 .dc-body 统一滚动（滚动条落在视口最右侧）。 */
.dc-pane {
  max-width: 1200px;
  margin-inline: auto;
}
/* 信息墙 / 岗位网申包：需占满高度供卡片画布自管理滚动，且全宽展示卡片墙 */
.dc-pane--fill {
  height: 100%;
  max-width: none;
}
</style>
