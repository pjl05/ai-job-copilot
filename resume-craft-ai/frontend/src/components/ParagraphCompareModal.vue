<script setup lang="ts">
/**
 * ParagraphCompareModal — 三层溯源对比 modal（匹配模式 §P2 三栏化）
 *
 * 取代 ResumeVersionCard 内嵌的「查看逐段对比」展开块。点击卡片上的
 * 「查看逐段对比」按钮后由 MatchingPanel 打开本 modal，以三栏布局展示
 * 每段改写的全链路证据：
 *
 *   左栏「原始提取」  — 原 docx 提取出的段落文本（来自 original_text）
 *   中栏「用户知识库确认」 — 该段引用的 KB 项（LLM 标注 knowledge_sources
 *                          映射到 knowledge_items 索引表），让用户知道
 *                          AI 是基于自己已确认的哪些事实做的修改
 *   右栏「AI 建议修改」  — 改写后的文本 + reason（修改依据说明）
 *
 * 透明度设计：
 *   - 中栏为空 → 显示「未引用 KB / 仅基于 JD 重写」解释，避免用户误以为
 *     AI 凭空捏造
 *   - 保留原样的段落单独样式（mute + 单栏）让用户一眼看出哪些没动
 *   - 头部展示压缩管线命中阶段（compression_status）+ 最终页数
 *     （final_page_count），让用户对 1 页约束的处理结果有完整认知
 *
 * 数据源：MatchingPanel 从 chatStore.versionCards[versionId] 读取
 * section_comparisons / knowledge_items / compression_status /
 * final_page_count 后整体传入，避免本组件直接依赖 store。
 */
import { computed } from 'vue'
import type {
  SectionComparison,
  SectionComparisonItem,
  KnowledgeItem,
} from '@/stores/jobMatchingChat'

const props = defineProps<{
  /** 是否打开 */
  open: boolean
  /** 分部分对比数据（done 事件 / preview 接口回填） */
  sectionComparisons: SectionComparison[]
  /** KB 索引表（[KB-N] → label/content/category），可空（旧版本无 KB 数据） */
  knowledgeItems: KnowledgeItem[]
  /** 压缩管线命中阶段标识（none / density_* / content_compacted /
   *  downgraded_to_standard_template），用于头部徽标显示 */
  compressionStatus?: string
  /** 压缩后最终页数（-1 表示探测失败；0 表示未走压缩管线） */
  finalPageCount?: number
  /** 版本名（头部副标题，便于多版本时区分） */
  versionName?: string
}>()

const emit = defineEmits<{
  /** 关闭 modal（点击 ✕ / Esc / 背景遮罩） */
  close: []
}>()

/** KB 索引 map：kb_id → KnowledgeItem，便于按段查 LLM 引用了哪些 KB 项。 */
const kbMap = computed(() => {
  const m: Record<string, KnowledgeItem> = {}
  for (const k of props.knowledgeItems || []) {
    m[k.kb_id] = k
  }
  return m
})

/** KB 类别中文映射 + 颜色（与后端 _MATCHING_CATEGORIES 对齐）。 */
const KB_CATEGORY_META: Record<
  string,
  { label: string; color: string; bg: string }
> = {
  advantage: { label: '优势', color: '#b65b1f', bg: 'rgba(182,91,31,0.10)' },
  summary: { label: '自评', color: '#5b3f8a', bg: 'rgba(91,63,138,0.10)' },
  skill: { label: '技能', color: '#1f6fb6', bg: 'rgba(31,111,182,0.10)' },
  internship: { label: '实习', color: '#0e7c66', bg: 'rgba(14,124,102,0.10)' },
  project: { label: '项目', color: '#8a5b3f', bg: 'rgba(138,91,63,0.10)' },
  award: { label: '奖项', color: '#a86b1f', bg: 'rgba(168,107,31,0.10)' },
  other: { label: '其他', color: '#6e6557', bg: 'rgba(110,101,87,0.10)' },
}

function categoryMeta(cat: string) {
  return KB_CATEGORY_META[cat] || KB_CATEGORY_META.other
}

/** 取某段引用的 KB 项详情（按 knowledge_sources 索引到 kbMap）。 */
function referencedKbItems(it: SectionComparisonItem): KnowledgeItem[] {
  const ids = it.knowledge_sources || []
  const list: KnowledgeItem[] = []
  for (const id of ids) {
    const k = kbMap.value[id]
    if (k) list.push(k)
  }
  return list
}

/** 段落是否「保留原样」（原文 == 新版 或 reason 标注保留）。 */
function isPreserved(it: SectionComparisonItem): boolean {
  return (
    it.reason === '保留原样' ||
    (it.original_text || '') === (it.new_text || '')
  )
}

/** 改写统计：改写段数 / 保留段数 / 引用 KB 段数。 */
const stats = computed(() => {
  let changed = 0
  let preserved = 0
  let withKb = 0
  for (const sec of props.sectionComparisons || []) {
    for (const it of sec.items) {
      if (isPreserved(it)) preserved++
      else changed++
      if ((it.knowledge_sources || []).length > 0) withKb++
    }
  }
  return { changed, preserved, withKb, total: changed + preserved }
})

/** 压缩阶段中文 + 颜色（与后端 compression_status 取值对齐）。 */
const COMPRESSION_META: Record<
  string,
  { label: string; tone: 'none' | 'compact' | 'warn' }
> = {
  none: { label: '未触发压缩', tone: 'none' },
  density_compact: { label: '排版·紧凑', tone: 'compact' },
  density_ultra: { label: '排版·超紧凑', tone: 'compact' },
  content_compacted: { label: '内容精简', tone: 'compact' },
  downgraded_to_standard_template: { label: '已降级标准模板', tone: 'warn' },
}

function compressionMeta(s?: string) {
  if (!s) return COMPRESSION_META.none
  return COMPRESSION_META[s] || { label: s, tone: 'none' as const }
}

/** 是否展示「降级到标准模板仍 >1 页」警告条。 */
const showDowngradeWarn = computed(
  () =>
    props.compressionStatus === 'downgraded_to_standard_template' &&
    typeof props.finalPageCount === 'number' &&
    props.finalPageCount > 1,
)

/** 是否完全没有 KB 数据（旧版本 / region_rewriter 路径）。 */
const noKbData = computed(
  () => (props.knowledgeItems?.length ?? 0) === 0,
)

function onBackdropClick() {
  emit('close')
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
</script>

<template>
  <Teleport to="body">
    <Transition name="pcm">
      <div
        v-if="open"
        class="pcm-mask"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pcm-title"
        tabindex="0"
        @click.self="onBackdropClick"
        @keydown.esc="onKeydown"
      >
        <section class="pcm">
          <!-- 头部 -->
          <header class="pcm-head">
            <div class="pcm-head-l">
              <h2 id="pcm-title" class="pcm-title">三层溯源对比</h2>
              <p class="pcm-subtitle">
                <span v-if="versionName" class="pcm-subtitle-name">{{ versionName }}</span>
                <span class="pcm-subtitle-text">
                  左：原始提取 · 中：用户知识库确认 · 右：AI 建议修改
                </span>
              </p>
            </div>
            <button
              type="button"
              class="pcm-close"
              aria-label="关闭"
              @click="emit('close')"
            >✕</button>
          </header>

          <!-- 信息条：压缩状态 + 统计 -->
          <div class="pcm-info">
            <div class="pcm-info-stats">
              <span class="pcm-stat">共 {{ stats.total }} 段</span>
              <span class="pcm-stat pcm-stat-change">改写 {{ stats.changed }}</span>
              <span class="pcm-stat pcm-stat-keep">保留 {{ stats.preserved }}</span>
              <span class="pcm-stat pcm-stat-kb">引用 KB {{ stats.withKb }} 段</span>
            </div>
            <div
              class="pcm-compression"
              :class="`pcm-compression-${compressionMeta(compressionStatus).tone}`"
            >
              <span class="pcm-compression-label">1 页约束</span>
              <span class="pcm-compression-value">
                {{ compressionMeta(compressionStatus).label }}
              </span>
              <span
                v-if="typeof finalPageCount === 'number' && finalPageCount > 0"
                class="pcm-compression-pages"
              >· {{ finalPageCount }} 页</span>
            </div>
          </div>

          <!-- 降级警告条 -->
          <div v-if="showDowngradeWarn" class="pcm-warn">
            <span class="pcm-warn-icon">!</span>
            <span class="pcm-warn-text">
              已尝试排版压缩 + 内容精简仍无法压到 1 页，已自动降级到标准模板排版（{{ finalPageCount }} 页）。
              如需严格 1 页，可手动精简内容后重新生成。
            </span>
          </div>

          <!-- 旧版本无 KB 数据提示 -->
          <div v-if="noKbData" class="pcm-kb-empty-hint">
            该版本未携带用户知识库引用数据（旧版本或非匹配模式生成），中栏将显示「未引用 KB」占位。
          </div>

          <!-- 三栏表头 -->
          <div class="pcm-cols-header">
            <div class="pcm-col-header pcm-col-orig">原始提取</div>
            <div class="pcm-col-header pcm-col-kb">用户知识库确认</div>
            <div class="pcm-col-header pcm-col-new">AI 建议修改</div>
          </div>

          <!-- 滚动主体：分组展示 -->
          <div class="pcm-body">
            <div
              v-for="(sec, si) in sectionComparisons"
              :key="si"
              class="pcm-section"
            >
              <div class="pcm-section-label">
                <span class="pcm-section-dot"></span>
                <span class="pcm-section-name">{{ sec.section_label }}</span>
                <span class="pcm-section-count">{{ sec.items.length }} 段</span>
              </div>
              <div
                v-for="(it, ii) in sec.items"
                :key="ii"
                class="pcm-row"
                :class="{ 'pcm-row-preserved': isPreserved(it) }"
              >
                <!-- 保留原样：三栏合并展示（左=原文=新版，中无 KB，右无变化） -->
                <template v-if="isPreserved(it)">
                  <div class="pcm-cell pcm-cell-orig pcm-cell-preserved">
                    <span class="pcm-preserved-tag">保留原样</span>
                    <p class="pcm-text">{{ it.new_text }}</p>
                  </div>
                  <div class="pcm-cell pcm-cell-kb pcm-cell-empty">
                    <span class="pcm-empty-text">未引用 KB</span>
                  </div>
                  <div class="pcm-cell pcm-cell-new pcm-cell-empty">
                    <span class="pcm-empty-text">无修改</span>
                  </div>
                </template>

                <!-- 改写：三栏并排 -->
                <template v-else>
                  <!-- 左：原始提取 -->
                  <div class="pcm-cell pcm-cell-orig">
                    <p v-if="it.original_text" class="pcm-text pcm-text-orig">{{ it.original_text }}</p>
                    <p v-else class="pcm-text pcm-text-muted pcm-text-empty">（原文为空，由 AI 新增段落）</p>
                  </div>

                  <!-- 中：用户知识库确认 -->
                  <div class="pcm-cell pcm-cell-kb">
                    <template v-if="referencedKbItems(it).length > 0">
                      <div
                        v-for="kb in referencedKbItems(it)"
                        :key="kb.kb_id"
                        class="pcm-kb-chip"
                        :style="{
                          borderColor: categoryMeta(kb.category).color,
                          background: categoryMeta(kb.category).bg,
                        }"
                      >
                        <span class="pcm-kb-id">{{ kb.kb_id }}</span>
                        <span
                          class="pcm-kb-cat"
                          :style="{ color: categoryMeta(kb.category).color }"
                        >{{ categoryMeta(kb.category).label }}</span>
                        <span class="pcm-kb-label">{{ kb.label }}</span>
                        <p v-if="kb.content" class="pcm-kb-content">{{ kb.content }}</p>
                      </div>
                    </template>
                    <div v-else class="pcm-kb-none">
                      <span class="pcm-empty-text">未引用 KB</span>
                      <span class="pcm-empty-sub">AI 仅基于 JD 与原文重写</span>
                    </div>
                  </div>

                  <!-- 右：AI 建议修改 -->
                  <div class="pcm-cell pcm-cell-new">
                    <p class="pcm-text pcm-text-new">{{ it.new_text }}</p>
                    <p v-if="it.reason" class="pcm-reason">
                      <span class="pcm-reason-flag">依据</span>
                      <span class="pcm-reason-text">{{ it.reason }}</span>
                    </p>
                  </div>
                </template>
              </div>
            </div>

            <!-- 空态：无对比数据 -->
            <div v-if="!sectionComparisons || sectionComparisons.length === 0" class="pcm-empty">
              <p>该版本暂无可对比的段落数据。</p>
              <p class="pcm-empty-hint">可能由旧版本生成或对比数据回填失败，仍可正常应用此版本。</p>
            </div>
          </div>

          <!-- footer -->
          <footer class="pcm-footer">
            <p class="pcm-footer-tip">
              三栏溯源让你看见每段修改的依据：原文 → 你已确认的 KB 事实 → AI 的改写建议。
              引用 KB 的段落更可信；未引用 KB 的段落仅基于 JD 重写，应用前可酌情检查。
            </p>
            <button
              type="button"
              class="pcm-btn pcm-btn-close"
              @click="emit('close')"
            >关闭</button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
/* —— 遮罩 + 过渡 —— */
.pcm-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 17, 22, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2000;
  padding: 24px;
  backdrop-filter: blur(2px);
}
.pcm {
  width: min(1180px, 96vw);
  max-height: min(88vh, 880px);
  display: flex;
  flex-direction: column;
  background: var(--paper, #faf5ee);
  border-radius: 12px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.24);
  overflow: hidden;
}
.pcm[tabindex]:focus {
  outline: none;
}

/* 过渡：与 RewriteCompareModal 风格一致 */
.pcm-enter-active,
.pcm-leave-active {
  transition: opacity 0.2s ease;
}
.pcm-enter-active .pcm,
.pcm-leave-active .pcm {
  transition: transform 0.22s ease, opacity 0.22s ease;
}
.pcm-enter-from,
.pcm-leave-to {
  opacity: 0;
}
.pcm-enter-from .pcm,
.pcm-leave-to .pcm {
  transform: translateY(8px) scale(0.98);
  opacity: 0;
}

/* —— 头部 —— */
.pcm-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 24px 14px;
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
}
.pcm-head-l {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.pcm-title {
  font-family: var(--font-serif-cn, "Source Han Serif SC", serif);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  margin: 0;
  letter-spacing: 0.04em;
}
.pcm-subtitle {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  color: var(--muted, #6e6557);
}
.pcm-subtitle-name {
  font-weight: 600;
  color: var(--ink-soft, #2a3142);
  background: var(--bg-deep, #f0ead9);
  padding: 1px 8px;
  border-radius: 3px;
}
.pcm-close {
  flex-shrink: 0;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted, #6e6557);
  font-size: 14px;
  cursor: pointer;
  transition: all 0.15s;
}
.pcm-close:hover {
  border-color: var(--gray-faint, #e5e0d8);
  background: var(--bg-deep, #f0ead9);
  color: var(--ink, #1b2230);
}

/* —— 信息条：统计 + 压缩徽标 —— */
.pcm-info {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 24px;
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--bg, #f6f1e7);
  flex-wrap: wrap;
}
.pcm-info-stats {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.pcm-stat {
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 11px;
  color: var(--muted, #6e6557);
  letter-spacing: 0.03em;
}
.pcm-stat-change {
  color: var(--accent, #d9461f);
}
.pcm-stat-keep {
  color: var(--muted, #6e6557);
}
.pcm-stat-kb {
  color: #5b3f8a;
}
.pcm-compression {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 4px;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  letter-spacing: 0.03em;
  border: 1px solid;
}
.pcm-compression-label {
  color: var(--muted, #6e6557);
}
.pcm-compression-value {
  font-weight: 600;
}
.pcm-compression-pages {
  color: var(--muted, #6e6557);
}
.pcm-compression-none {
  border-color: var(--gray-faint, #e5e0d8);
  background: transparent;
}
.pcm-compression-none .pcm-compression-value {
  color: var(--muted, #6e6557);
}
.pcm-compression-compact {
  border-color: rgba(31, 111, 182, 0.4);
  background: rgba(31, 111, 182, 0.08);
}
.pcm-compression-compact .pcm-compression-value {
  color: #1f6fb6;
}
.pcm-compression-warn {
  border-color: rgba(192, 57, 43, 0.4);
  background: rgba(192, 57, 43, 0.08);
}
.pcm-compression-warn .pcm-compression-value {
  color: #c0392b;
}

/* —— 降级警告条 —— */
.pcm-warn {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 24px;
  background: rgba(192, 57, 43, 0.06);
  border-bottom: 1px solid rgba(192, 57, 43, 0.2);
  color: #c0392b;
}
.pcm-warn-icon {
  flex-shrink: 0;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #c0392b;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
}
.pcm-warn-text {
  font-family: var(--font-body, sans-serif);
  font-size: 12px;
  line-height: 1.6;
}

/* —— KB 空数据提示 —— */
.pcm-kb-empty-hint {
  padding: 8px 24px;
  background: rgba(91, 63, 138, 0.05);
  border-bottom: 1px solid rgba(91, 63, 138, 0.15);
  font-family: var(--font-body, sans-serif);
  font-size: 11.5px;
  color: #5b3f8a;
  line-height: 1.5;
}

/* —— 三栏表头 —— */
.pcm-cols-header {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 1px;
  background: var(--gray-faint, #e5e0d8);
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
}
.pcm-col-header {
  padding: 8px 14px;
  background: var(--bg-deep, #f0ead9);
  font-family: var(--font-serif-cn, serif);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.05em;
  color: var(--ink-soft, #2a3142);
}
.pcm-col-orig {
  border-left: 3px solid var(--muted, #6e6557);
}
.pcm-col-kb {
  border-left: 3px solid #5b3f8a;
}
.pcm-col-new {
  border-left: 3px solid var(--accent, #d9461f);
}

/* —— 滚动主体 —— */
.pcm-body {
  flex: 1;
  overflow-y: auto;
  padding: 0 16px 16px;
}
.pcm-body::-webkit-scrollbar {
  width: 8px;
}
.pcm-body::-webkit-scrollbar-thumb {
  background: var(--gray-faint, #e5e0d8);
  border-radius: 4px;
}

/* —— 分组 —— */
.pcm-section {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pcm-section-label {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 0;
}
.pcm-section-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent, #d9461f);
  flex-shrink: 0;
}
.pcm-section-name {
  font-family: var(--font-serif-cn, serif);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  letter-spacing: 0.02em;
}
.pcm-section-count {
  margin-left: auto;
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  color: var(--muted, #6e6557);
  letter-spacing: 0.05em;
}

/* —— 单行：三栏并排（保留原样行用 .pcm-row-preserved 弱化） —— */
.pcm-row {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 1px;
  background: var(--gray-faint, #e5e0d8);
  border-radius: 6px;
  overflow: hidden;
  margin-bottom: 6px;
}
.pcm-row-preserved {
  background: var(--bg, #f6f1e7);
}
.pcm-row-preserved .pcm-cell {
  background: var(--bg, #f6f1e7);
}

.pcm-cell {
  background: var(--paper, #faf5ee);
  padding: 10px 12px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.pcm-cell-orig {
  background: var(--bg, #f6f1e7);
}
.pcm-cell-kb {
  background: rgba(91, 63, 138, 0.03);
}
.pcm-cell-new {
  background: rgba(230, 74, 31, 0.04);
  border-left: 2px solid var(--accent, #d9461f);
}
.pcm-cell-empty {
  justify-content: center;
  align-items: center;
  background: var(--bg, #f6f1e7);
}
.pcm-cell-preserved {
  grid-column: 1 / 2;
}

.pcm-text {
  margin: 0;
  font-family: var(--font-body, sans-serif);
  font-size: 12.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}
.pcm-text-orig {
  color: var(--ink-soft, #2a3142);
  text-decoration: line-through;
  text-decoration-color: var(--gray-faint, #e5e0d8);
}
.pcm-text-new {
  color: var(--ink, #1b2230);
  font-weight: 500;
}
.pcm-text-muted {
  color: var(--muted, #6e6557);
  font-style: italic;
}
.pcm-text-empty {
  font-size: 11.5px;
}

.pcm-preserved-tag {
  align-self: flex-start;
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  color: var(--muted, #6e6557);
  background: var(--bg-deep, #f0ead9);
  padding: 1px 6px;
  border-radius: 3px;
  letter-spacing: 0.05em;
  margin-bottom: 2px;
}

.pcm-empty-text {
  font-family: var(--font-body, sans-serif);
  font-size: 11.5px;
  color: var(--muted, #6e6557);
  font-style: italic;
}
.pcm-empty-sub {
  font-family: var(--font-body, sans-serif);
  font-size: 10.5px;
  color: var(--muted, #6e6557);
  opacity: 0.7;
  margin-top: 2px;
}
.pcm-kb-none {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
}

/* —— KB chip —— */
.pcm-kb-chip {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 8px;
  border: 1px solid;
  border-radius: 5px;
  margin-bottom: 4px;
}
.pcm-kb-chip:last-child {
  margin-bottom: 0;
}
.pcm-kb-id {
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  letter-spacing: 0.05em;
  opacity: 0.8;
}
.pcm-kb-cat {
  font-family: var(--font-mono, monospace);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.05em;
}
.pcm-kb-label {
  font-family: var(--font-serif-cn, serif);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink, #1b2230);
}
.pcm-kb-content {
  margin: 2px 0 0;
  font-family: var(--font-body, sans-serif);
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--ink-soft, #2a3142);
  white-space: pre-wrap;
  word-break: break-word;
}

/* —— reason —— */
.pcm-reason {
  margin: 4px 0 0;
  display: flex;
  align-items: flex-start;
  gap: 4px;
}
.pcm-reason-flag {
  flex-shrink: 0;
  font-family: var(--font-mono, monospace);
  font-size: 9.5px;
  letter-spacing: 0.05em;
  color: var(--accent, #d9461f);
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
  padding: 1px 5px;
  border-radius: 3px;
  margin-top: 1px;
}
.pcm-reason-text {
  font-family: var(--font-body, sans-serif);
  font-size: 11px;
  line-height: 1.5;
  color: var(--muted, #6e6557);
  font-style: italic;
}

/* —— 空态 —— */
.pcm-empty {
  padding: 40px 24px;
  text-align: center;
  font-family: var(--font-body, sans-serif);
  color: var(--muted, #6e6557);
}
.pcm-empty p {
  margin: 0 0 6px;
  font-size: 13px;
}
.pcm-empty-hint {
  font-size: 11.5px !important;
  opacity: 0.8;
}

/* —— footer —— */
.pcm-footer {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 24px;
  border-top: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--paper, #faf5ee);
}
.pcm-footer-tip {
  flex: 1;
  margin: 0;
  font-family: var(--font-body, sans-serif);
  font-size: 11px;
  line-height: 1.5;
  color: var(--muted, #6e6557);
}
.pcm-btn {
  padding: 7px 18px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 6px;
  font-family: var(--font-body, sans-serif);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s;
  background: var(--bg, #f6f1e7);
  color: var(--ink, #1b2230);
}
.pcm-btn:hover {
  border-color: var(--ink, #1b2230);
  background: var(--ink, #1b2230);
  color: var(--paper, #faf5ee);
}
</style>
