<script setup lang="ts">
/**
 * PanelShell — v3 工作区右侧面板通用外壳（设计文档 5.6）
 *
 * 统一结构：[← 返回] 页面标题 [header-actions slot] / 内容区 slot
 * 所有功能面板（SectionsPanel、JobMatchingPanel 等）都包裹在 PanelShell 内，
 * 保证一致的顶栏样式和返回交互。
 *
 * 风格：墨印书香过渡（细线分隔 + ZCOOL XiaoWei 标题 + 纸色基底）
 */
import { useRouter } from 'vue-router'

interface Props {
  /** 面板标题 */
  title?: string
  /** 副标题/描述（灰色小字） */
  subtitle?: string
  /** 是否显示返回按钮（默认 true） */
  showBack?: boolean
  /** 返回目标路径，默认 router.back() */
  backTo?: string
  /** 是否显示标题前的序号标记（如 § 03） */
  indexLabel?: string
  /** 内容区是否填满高度（无 padding，无滚动）。
   *  用于需要内部自管理滚动/布局的面板（如 SectionsPanel 的 2 栏 + 聊天贴底布局）。
   *  默认 false：内容区有 padding 并纵向滚动。 */
  bodyFill?: boolean
  /** 隐藏整个顶栏（含返回按钮 / 标题 / 副标题 / header-actions slot）。
   *  用于已有外部 tab 导航的嵌入场景（如投递专区），避免与外部导航形成双重标题。
   *  注意：隐藏后 header-actions slot 不会渲染，相关操作需移至默认 slot 内。 */
  hideHeader?: boolean
  /** 外部滚动模式：body 不自滚（overflow visible + 自然高度），
   *  由外层滚动容器统一滚动。用于投递专区等需要滚动条落在视口边缘的场景。 */
  externalScroll?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  title: '',
  subtitle: '',
  showBack: true,
  backTo: '',
  indexLabel: '',
  bodyFill: false,
  hideHeader: false,
  externalScroll: false,
})

const router = useRouter()

function goBack() {
  if (props.backTo) {
    router.push(props.backTo)
  } else {
    // 有历史则后退，否则回工作区首页
    if (window.history.length > 1) {
      router.back()
    } else {
      router.push('/workspace')
    }
  }
}
</script>

<template>
  <div class="panel-shell">
    <header v-if="!hideHeader" class="panel-shell__header">
      <div class="panel-shell__header-left">
        <button
          v-if="showBack"
          class="panel-shell__back"
          aria-label="返回"
          @click="goBack"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <line x1="19" y1="12" x2="5" y2="12" />
            <polyline points="12 19 5 12 12 5" />
          </svg>
        </button>
        <div class="panel-shell__titles">
          <span v-if="indexLabel" class="panel-shell__index mono-tag">{{ indexLabel }}</span>
          <h2 class="panel-shell__title">{{ title }}</h2>
          <p v-if="subtitle" class="panel-shell__subtitle">{{ subtitle }}</p>
        </div>
      </div>
      <div class="panel-shell__actions">
        <slot name="header-actions" />
      </div>
    </header>
    <div class="panel-shell__body" :class="{ 'panel-shell__body--fill': bodyFill, 'panel-shell__body--external-scroll': externalScroll }">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.panel-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--bg);
}

/* —— 顶栏 —— */
.panel-shell__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 32px 16px;
  border-bottom: 1px solid var(--gray-faint);
  flex-shrink: 0;
}
.panel-shell__header-left {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}
.panel-shell__back {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  border: 1px solid var(--gray-faint);
  background: var(--surface, #fff);
  color: var(--ink);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: all 0.18s;
  flex-shrink: 0;
}
.panel-shell__back:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.panel-shell__back svg {
  width: 15px;
  height: 15px;
}
.panel-shell__titles {
  min-width: 0;
}
.panel-shell__index {
  color: var(--accent);
  letter-spacing: 0.2em;
  font-size: 10px;
  display: block;
  margin-bottom: 2px;
}
.panel-shell__title {
  font-family: var(--font-serif-cn);
  font-size: 22px;
  font-weight: 600;
  color: var(--ink);
  margin: 0;
  letter-spacing: 0.03em;
  line-height: 1.2;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.panel-shell__subtitle {
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--muted);
  margin: 4px 0 0;
  line-height: 1.4;
}
.panel-shell__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

/* —— 内容区 —— */
.panel-shell__body {
  flex: 1;
  overflow-y: auto;
  padding: 24px 32px 40px;
}
/* 填满模式：无 padding、无滚动，由内部子元素自管理布局与滚动。
   用于 2 栏 + 聊天贴底等需要严格占满面板高度的场景。 */
.panel-shell__body--fill {
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
/* 外部滚动模式：body 不自滚，自然高度，由外层容器统一滚动。
   用于投递专区等内容居中、滚动条需落在视口边缘的场景。 */
.panel-shell__body--external-scroll {
  overflow-y: visible;
  flex: none;
}

/* 响应式：窄屏减少 padding */
@media (max-width: 1024px) {
  .panel-shell__header {
    padding: 16px 20px 12px;
  }
  .panel-shell__body {
    padding: 20px 20px 32px;
  }
}
</style>
