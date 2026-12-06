<script setup lang="ts">
/**
 * RewriteCompareModal — 区域改写对比模态（对话式修改流程 §四.3）
 *
 * 触发链路：
 *   RegionChatPanel 中 follow-up 返回 offer_modification=true
 *   → 用户点击「帮你自动修改」按钮
 *   → POST /documents/{resume_id}/regions/{region_id}/generate-rewrite
 *   → 拿到 { summary, rewrites: RewriteItem[], variants: RewriteVariant[] }
 *   → 打开本模态，左右分别展示「原文 vs 改写后」，diff 高亮差异
 *   → 多版本时顶部出现版本切换 tab（量化强化版/冲击力版/精简高密度版）
 *   → 用户点击「采纳并应用」→ emit('adopt') → 父组件调 /edit?format_mode=preserve
 *
 * 设计取舍：
 *   - 不做逐条勾选。用户原话是「让用户选择是否采纳」（单一采纳决策），
 *     所以底部只有一个「采纳并应用」按钮，一次应用当前选中版本的全部 rewrites。
 *   - 原文从父组件传入的 originalTextsByIndex (paragraph_index → text) 读取，
 *     保证与 generate-rewrite 时 LLM 看到的 docx 内容一致。
 *   - 改写后为空字符串表示「合并到相邻段落」，UI 用斜体占位提示。
 *   - diff 用 LCS 算法做字符级对比，原文标红删除、改写后标绿新增，
 *     让用户一眼看到「改了什么、改的程度」。
 */
import { computed, ref } from 'vue'
import type { RewriteItem, RewriteVariant } from '@/types/rewrite'

const props = defineProps<{
  /** 是否打开（v-model:open 由父组件控制） */
  open: boolean
  /** 改写概要（顶部展示） */
  summary: string
  /** 当前选中版本的改写列表（按 paragraph_index 升序） */
  rewrites: RewriteItem[]
  /** 多版本改写（为空时退化为单版本模式，不显示版本切换 tab） */
  variants: RewriteVariant[]
  /** 是否正在按需生成新版本（loading 态，兜底重试用） */
  generatingVariant: boolean
  /** 原文 map：paragraph_index → 原文文本（来自 currentDocument.paragraphs） */
  originalTextsByIndex: Record<number, string>
  /** 是否正在应用（应用中按钮 loading + 禁用关闭） */
  applying: boolean
  /** 模态内错误提示 */
  error: string
}>()

const emit = defineEmits<{
  /** 用户点击「采纳并应用」 */
  adopt: []
  /** 用户关闭模态（点击 ✕ / 取消 / 背景遮罩） */
  close: []
  /** 用户切换版本（父组件据此更新 rewrites prop） */
  selectVariant: [variant: RewriteVariant]
  /** 用户点「换个版本」→ 父组件调 generate-variant（兜底重试失败版本） */
  requestVariant: [variantKey: string]
}>()

/** 「换个版本」下拉是否展开 */
const variantDropdownOpen = ref(false)

/** 所有可生成的版本策略（与后端 VARIANT_STRATEGIES 对应） */
const ALL_VARIANT_KEYS = [
  { key: 'quantified', label: '量化强化版' },
  { key: 'impact', label: '冲击力版' },
  { key: 'concise', label: '精简高密度版' },
]

/** 未生成的版本（不在当前 variants 里）—— 下拉菜单只显示这些 */
const availableVariants = computed(() =>
  ALL_VARIANT_KEYS.filter((v) => !props.variants.some((vv) => vv.key === v.key)),
)

/** 是否多版本模式（显示版本切换 tab） */
const isMultiVariant = computed(() => props.variants.length > 1)

/** 当前选中版本的 key —— 用于 tab 高亮。等于 rewrites[0] 所属 variant。 */
const currentVariantKey = computed(() => {
  if (props.variants.length === 0) return ''
  // 找到 rewrites 列表所属的 variant（比较第一项 paragraph_index + new_text）
  const firstRewrite = props.rewrites[0]
  if (!firstRewrite) return props.variants[0]?.key ?? ''
  const matched = props.variants.find(
    (v) => v.rewrites[0]?.paragraph_index === firstRewrite.paragraph_index
      && v.rewrites[0]?.new_text === firstRewrite.new_text,
  )
  return matched?.key ?? props.variants[0]?.key ?? ''
})

/** diff 段类型：相同/删除/新增 */
type DiffSegment = {
  type: 'equal' | 'delete' | 'insert'
  text: string
}

/**
 * 字符级 LCS diff —— 简化版本，对每段原文 vs 改写后做字符级对比。
 * 返回两个数组：originalSegments（含 delete 标记）和 newSegments（含 insert 标记）。
 *
 * 复杂度 O(n*m)，对于简历段落（通常 < 500 字）足够快。
 * 更长的文本会退化为按句子分割再 diff，避免卡顿。
 */
function diffTexts(original: string, newText: string): {
  originalSegments: DiffSegment[]
  newSegments: DiffSegment[]
} {
  if (!original && !newText) {
    return { originalSegments: [], newSegments: [] }
  }
  if (!original) {
    return { originalSegments: [], newSegments: [{ type: 'insert', text: newText }] }
  }
  if (!newText) {
    return { originalSegments: [{ type: 'delete', text: original }], newSegments: [] }
  }

  // 长文本退化为按字符 diff 会 OOM —— 超过 600 字直接整体标红/标绿
  // 简历段落基本都在这长度内，超长的极少数情况退化为整段替换
  if (original.length > 600 || newText.length > 600) {
    return {
      originalSegments: [{ type: 'delete', text: original }],
      newSegments: [{ type: 'insert', text: newText }],
    }
  }

  // LCS 动态规划 —— dp[i][j] = original[:i] 与 newText[:j] 的 LCS 长度
  const n = original.length
  const m = newText.length
  // 用 Uint16 节省内存（65535 足够覆盖 600×600=360000 的中间值需用 Uint32）
  const dp: Uint32Array[] = []
  for (let i = 0; i <= n; i++) {
    dp.push(new Uint32Array(m + 1))
  }
  for (let i = 1; i <= n; i++) {
    for (let j = 1; j <= m; j++) {
      if (original[i - 1] === newText[j - 1]) {
        dp[i][j] = dp[i - 1][j - 1] + 1
      } else {
        dp[i][j] = Math.max(dp[i - 1][j], dp[i][j - 1])
      }
    }
  }

  // 回溯生成 diff 段
  const originalSegments: DiffSegment[] = []
  const newSegments: DiffSegment[] = []
  let i = n
  let j = m
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && original[i - 1] === newText[j - 1]) {
      // 相同字符 —— 追加到 equal 段
      const last = originalSegments[originalSegments.length - 1]
      if (last && last.type === 'equal') {
        last.text = original[i - 1] + last.text
        newSegments[newSegments.length - 1].text = original[i - 1] + newSegments[newSegments.length - 1].text
      } else {
        originalSegments.push({ type: 'equal', text: original[i - 1] })
        newSegments.push({ type: 'equal', text: original[i - 1] })
      }
      i--
      j--
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      // 新增字符 —— 只在 newSegments 加 insert
      const last = newSegments[newSegments.length - 1]
      if (last && last.type === 'insert') {
        last.text = newText[j - 1] + last.text
      } else {
        newSegments.push({ type: 'insert', text: newText[j - 1] })
      }
      j--
    } else {
      // 删除字符 —— 只在 originalSegments 加 delete
      const last = originalSegments[originalSegments.length - 1]
      if (last && last.type === 'delete') {
        last.text = original[i - 1] + last.text
      } else {
        originalSegments.push({ type: 'delete', text: original[i - 1] })
      }
      i--
    }
  }
  // 回溯是逆序的，reverse 回来
  originalSegments.reverse()
  newSegments.reverse()
  return { originalSegments, newSegments }
}

/** 合并展示用：把每个 rewrite 与其原文配对 + diff 段。 */
const pairedRows = computed(() => {
  return props.rewrites.map((r) => {
    const original = props.originalTextsByIndex[r.paragraph_index] ?? '（该段落已不在简历中）'
    const isUnchanged = original === r.new_text
    const diff = isUnchanged || !r.new_text
      ? null
      : diffTexts(original, r.new_text)
    return {
      paragraph_index: r.paragraph_index,
      new_text: r.new_text,
      reason: r.reason,
      original,
      isUnchanged,
      originalSegments: diff?.originalSegments ?? [],
      newSegments: diff?.newSegments ?? [],
      changeRatio: r.new_text
        ? Math.abs(r.new_text.length - original.length) / Math.max(1, original.length)
        : 1,
    }
  })
})

/** 是否有可采纳内容（防止空 rewrites 时仍可点按钮） */
const hasRewrites = computed(() => props.rewrites.length > 0)

/** 改动段落数（不含未改动段）—— 让用户知道这版改了几段 */
const changedCount = computed(() => pairedRows.value.filter((r) => !r.isUnchanged).length)

function onBackdropClick() {
  // 应用中不允许点遮罩关闭，避免半途而废造成 docx 状态不一致
  if (props.applying) return
  emit('close')
}

function onAdopt() {
  if (props.applying || !hasRewrites.value) return
  emit('adopt')
}

function onClose() {
  if (props.applying) return
  emit('close')
}

function onSelectVariant(v: RewriteVariant) {
  if (props.applying) return
  emit('selectVariant', v)
}

function onRequestVariant(variantKey: string) {
  if (props.applying || props.generatingVariant) return
  variantDropdownOpen.value = false
  emit('requestVariant', variantKey)
}
</script>

<template>
  <Teleport to="body">
    <Transition name="rcm">
      <div
        v-if="open"
        class="rcm-mask"
        role="dialog"
        aria-modal="true"
        aria-labelledby="rcm-title"
        @click.self="onBackdropClick"
      >
        <section class="rcm" :class="{ 'rcm-applying': applying }">
          <!-- 头部 -->
          <header class="rcm-head">
            <div class="rcm-head-l">
              <h2 id="rcm-title" class="rcm-title">AI 改写建议对比</h2>
              <p v-if="summary" class="rcm-summary">{{ summary }}</p>
              <p v-else class="rcm-summary rcm-summary-muted">AI 已基于对话上下文生成如下改写建议，请逐段对比后决定是否采纳。</p>
            </div>
            <button
              type="button"
              class="rcm-close"
              aria-label="关闭"
              :disabled="applying"
              @click="onClose"
            >✕</button>
          </header>

          <!-- 版本切换 tab + 「换个版本」按钮 + 「历史版本」入口 -->
          <div v-if="variants.length > 0" class="rcm-variants">
            <!-- 已生成的版本 tab -->
            <button
              v-for="v in variants"
              :key="v.key"
              type="button"
              class="rcm-variant"
              :class="{ 'rcm-variant-active': v.key === currentVariantKey }"
              :disabled="applying || generatingVariant"
              @click="onSelectVariant(v)"
            >
              <span class="rcm-variant-label">{{ v.label }}</span>
              <span class="rcm-variant-desc">{{ v.description }}</span>
            </button>
            <!-- 「换个版本」按钮 —— 点开下拉选择要生成的版本 -->
            <div class="rcm-variant-add-wrap">
              <button
                v-if="availableVariants.length > 0"
                type="button"
                class="rcm-variant-add"
                :disabled="applying || generatingVariant"
                :title="generatingVariant ? '正在生成…' : '换个版本'"
                @click="variantDropdownOpen = !variantDropdownOpen"
              >
                <span v-if="generatingVariant" class="rcm-spinner"></span>
                <span v-else>+</span>
                <span class="rcm-variant-add-text">{{ generatingVariant ? '生成中' : '换个版本' }}</span>
              </button>
              <div v-if="variantDropdownOpen && !generatingVariant" class="rcm-variant-dropdown">
                <button
                  v-for="v in availableVariants"
                  :key="v.key"
                  type="button"
                  class="rcm-variant-dropdown-item"
                  @click="onRequestVariant(v.key)"
                >{{ v.label }}</button>
              </div>
            </div>
          </div>

          <!-- 表头（左原文 / 右改写后） -->
          <div class="rcm-cols-head">
            <div class="rcm-col rcm-col-orig">原文<span class="rcm-cols-hint">红=删除</span></div>
            <div class="rcm-col rcm-col-new">改写后<span class="rcm-cols-hint">绿=新增</span></div>
          </div>

          <!-- 改写对比列表 -->
          <div class="rcm-body">
            <div v-if="rewrites.length === 0" class="rcm-empty">
              AI 未返回任何改写建议，请关闭后换种问法再试。
            </div>
            <template v-else>
              <!-- 改动统计条 -->
              <div class="rcm-stats">
                共 {{ rewrites.length }} 段，其中 <strong>{{ changedCount }}</strong> 段有改动
              </div>
              <article
                v-for="row in pairedRows"
                :key="row.paragraph_index"
                class="rcm-row"
                :class="{ 'rcm-row-unchanged': row.isUnchanged }"
              >
                <div class="rcm-row-idx">
                  <span>#{{ row.paragraph_index }}</span>
                  <span v-if="row.isUnchanged" class="rcm-row-tag">未改</span>
                  <span v-else class="rcm-row-tag rcm-row-tag-changed">已改</span>
                </div>
                <div class="rcm-cols">
                  <div class="rcm-col rcm-col-orig">
                    <p v-if="row.originalSegments.length" class="rcm-text">
                      <template v-for="(seg, i) in row.originalSegments" :key="i">
                        <del v-if="seg.type === 'delete'" class="rcm-diff-del">{{ seg.text }}</del>
                        <span v-else>{{ seg.text }}</span>
                      </template>
                    </p>
                    <p v-else class="rcm-text">{{ row.original }}</p>
                  </div>
                  <div class="rcm-col rcm-col-new">
                    <p v-if="row.new_text && row.newSegments.length" class="rcm-text">
                      <template v-for="(seg, i) in row.newSegments" :key="i">
                        <ins v-if="seg.type === 'insert'" class="rcm-diff-ins">{{ seg.text }}</ins>
                        <span v-else>{{ seg.text }}</span>
                      </template>
                    </p>
                    <p v-else-if="row.new_text" class="rcm-text">{{ row.new_text }}</p>
                    <p v-else class="rcm-merge-hint">(合并到相邻段落)</p>
                    <p v-if="row.reason" class="rcm-reason" :class="{ 'rcm-reason-truncated': row.reason.includes('截断') }">{{ row.reason }}</p>
                  </div>
                </div>
              </article>
            </template>
          </div>

          <!-- 错误提示 -->
          <div v-if="error" class="rcm-error">{{ error }}</div>

          <!-- 底部操作 -->
          <footer class="rcm-foot">
            <button
              type="button"
              class="rcm-btn rcp-btn-cancel"
              :disabled="applying"
              @click="onClose"
            >取消</button>
            <button
              type="button"
              class="rcm-btn rcp-btn-adopt"
              :disabled="applying || !hasRewrites"
              @click="onAdopt"
            >
              {{ applying ? '应用中…（重渲染约 3-5 秒）' : '采纳并应用' }}
            </button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
/* —— 遮罩 + 过渡 —— */
.rcm-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 17, 22, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2000;
  padding: 24px;
  backdrop-filter: blur(2px);
}
.rcm {
  width: min(880px, 96vw);
  max-height: min(82vh, 760px);
  display: flex;
  flex-direction: column;
  background: var(--paper, #faf5ee);
  border-radius: 12px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.22);
  overflow: hidden;
}
.rcm-applying {
  /* 应用中给个轻微 opacity 提示用户在等待，但内容仍可见 */
  opacity: 0.96;
}

/* —— 头部 —— */
.rcm-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 24px 14px;
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--paper, #faf5ee);
  flex-shrink: 0;
}
.rcm-head-l {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rcm-title {
  font-family: var(--font-serif-cn, "Source Han Serif SC", serif);
  font-size: 18px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  margin: 0;
  letter-spacing: 0.04em;
}
.rcm-summary {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  line-height: 1.6;
  color: var(--ink-soft, #2a3142);
  margin: 0;
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
  border-left: 3px solid var(--accent, #d9461f);
  border-radius: 0 4px 4px 0;
  padding: 6px 10px;
}
.rcm-summary-muted {
  color: var(--muted, #6e6557);
  background: transparent;
  border-left: none;
  padding: 0;
}
.rcm-close {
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
.rcm-close:hover:not(:disabled) {
  border-color: var(--gray-faint, #e5e0d8);
  color: var(--ink, #1b2230);
}
.rcm-close:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

/* —— 版本切换 tab —— 多版本时显示，让用户对比不同改写策略 */
.rcm-variants {
  display: flex;
  gap: 8px;
  padding: 10px 24px 0;
  background: var(--paper, #faf5ee);
  flex-shrink: 0;
  overflow-x: auto;
}
.rcm-variants-single {
  /* 单版本时只展示信息，不显示为可点击 tab */
  padding-bottom: 10px;
  font-size: 11px;
  color: var(--muted, #6e6557);
  gap: 6px;
  align-items: baseline;
}
.rcm-variants-single .rcm-variant-label {
  font-weight: 600;
  color: var(--ink-soft, #2a3142);
}
.rcm-variant {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 8px 12px 10px;
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-bottom: none;
  border-radius: 8px 8px 0 0;
  background: var(--bg, #f7f3ec);
  cursor: pointer;
  transition: all 0.15s;
  text-align: left;
}
.rcm-variant:hover:not(:disabled):not(.rcm-variant-active) {
  background: var(--bg-deep, #f3eee5);
}
.rcm-variant-active {
  background: var(--paper, #faf5ee);
  border-color: var(--gray-faint, #e5e0d8);
  border-bottom: 1px solid var(--paper, #faf5ee);
  /* 用 margin-bottom 抵消 border-bottom 消失，让 tab 与下方无缝衔接 */
  margin-bottom: -1px;
  position: relative;
  z-index: 1;
}
.rcm-variant-active .rcm-variant-label {
  color: var(--accent, #d9461f);
}
.rcm-variant-label {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink, #1b2230);
  letter-spacing: 0.02em;
}
.rcm-variant-desc {
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 9px;
  color: var(--muted, #6e6557);
  letter-spacing: 0.02em;
  line-height: 1.4;
}
.rcm-variant:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* —— 「换个版本」按钮 + 下拉 —— */
.rcm-variant-add-wrap {
  position: relative;
  flex-shrink: 0;
}
.rcm-variant-add {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 8px 14px 10px;
  border: 1px dashed var(--gray-faint, #e5e0d8);
  border-bottom: none;
  border-radius: 8px 8px 0 0;
  background: transparent;
  cursor: pointer;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  font-weight: 600;
  color: var(--muted, #6e6557);
  transition: all 0.15s;
}
.rcm-variant-add:hover:not(:disabled) {
  border-color: var(--accent, #d9461f);
  color: var(--accent, #d9461f);
}
.rcm-variant-add:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.rcm-variant-add-text {
  font-size: 11px;
}
.rcm-variant-dropdown {
  position: absolute;
  top: 100%;
  left: 0;
  min-width: 140px;
  background: var(--paper, #faf5ee);
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 0 0 8px 8px;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.1);
  z-index: 10;
  overflow: hidden;
}
.rcm-variant-dropdown-item {
  display: block;
  width: 100%;
  padding: 8px 12px;
  border: none;
  background: transparent;
  text-align: left;
  cursor: pointer;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  color: var(--ink, #1b2230);
  transition: background 0.1s;
}
.rcm-variant-dropdown-item:hover {
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
  color: var(--accent, #d9461f);
}

/* —— 加载动画 —— */
.rcm-spinner {
  display: inline-block;
  width: 10px;
  height: 10px;
  border: 1.5px solid var(--gray-faint, #e5e0d8);
  border-top-color: var(--accent, #d9461f);
  border-radius: 50%;
  animation: rcm-spin 0.8s linear infinite;
}
@keyframes rcm-spin {
  to { transform: rotate(360deg); }
}

/* —— 改动统计条 —— */
.rcm-stats {
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 10px;
  color: var(--muted, #6e6557);
  letter-spacing: 0.04em;
  padding: 4px 0 2px;
  flex-shrink: 0;
}
.rcm-stats strong {
  color: var(--accent, #d9461f);
  font-weight: 700;
}

/* —— 列表区 —— */
.rcm-cols-head {
  display: grid;
  grid-template-columns: 28px 1fr 1fr;
  gap: 0;
  padding: 10px 24px 8px;
  border-bottom: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--bg-deep, #f3eee5);
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 10px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--muted, #6e6557);
  align-items: center;
  flex-shrink: 0;
}
.rcm-cols-hint {
  margin-left: 6px;
  font-size: 9px;
  text-transform: none;
  letter-spacing: 0.02em;
  opacity: 0.7;
}
.rcm-cols-head .rcm-col-orig {
  grid-column: 2;
}
.rcm-cols-head .rcm-col-new {
  grid-column: 3;
}

.rcm-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px 24px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  /* 自定义滚动条，与 modal 暖色调一致，避免突兀 */
  scrollbar-width: thin;
  scrollbar-color: var(--gray-faint, #e5e0d8) transparent;
}
.rcm-body::-webkit-scrollbar {
  width: 8px;
}
.rcm-body::-webkit-scrollbar-track {
  background: transparent;
}
.rcm-body::-webkit-scrollbar-thumb {
  background: var(--gray-faint, #d4cdbf);
  border-radius: 4px;
}
.rcm-body::-webkit-scrollbar-thumb:hover {
  background: var(--muted, #b8ad99);
}
.rcm-empty {
  margin: auto;
  text-align: center;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  color: var(--muted, #6e6557);
  padding: 40px 12px;
}

/* —— 单条对比行 —— */
.rcm-row {
  display: grid;
  grid-template-columns: 28px 1fr 1fr;
  gap: 10px;
  align-items: stretch;
  border: 1px solid var(--gray-faint, #e5e0d8);
  border-radius: 8px;
  background: var(--bg, #f7f3ec);
  overflow: hidden;
  /* 关键：行不收缩，保持自然高度，迫使 .rcm-body 出现滚动条
     而非把多行段落压缩挤在一起 */
  flex-shrink: 0;
}
.rcm-row-idx {
  grid-row: 1;
  grid-column: 1;
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 10px;
  font-weight: 600;
  color: var(--muted, #6e6557);
  background: var(--bg-deep, #f3eee5);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  letter-spacing: 0.05em;
  padding: 4px 0;
}
.rcm-row-tag {
  font-size: 9px;
  font-weight: 400;
  padding: 1px 4px;
  border-radius: 3px;
  background: var(--gray-faint, #e5e0d8);
  color: var(--muted, #6e6557);
  letter-spacing: 0.02em;
}
.rcm-row-tag-changed {
  background: var(--accent-soft, rgba(217, 70, 31, 0.12));
  color: var(--accent, #d9461f);
  font-weight: 600;
}
/* 未改动行降低视觉权重，让用户聚焦在改动行 */
.rcm-row-unchanged {
  opacity: 0.7;
}
.rcm-row-unchanged:hover {
  opacity: 1;
}
.rcm-cols {
  grid-row: 1;
  grid-column: 2 / 4;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0;
}
.rcm-col {
  padding: 10px 12px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rcm-col-orig {
  border-right: 1px dashed var(--gray-faint, #e5e0d8);
  background: var(--bg, #f7f3ec);
}
.rcm-col-new {
  background: var(--accent-soft, rgba(217, 70, 31, 0.06));
}
.rcm-text {
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 13px;
  line-height: 1.65;
  color: var(--ink, #1b2230);
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
.rcm-col-new .rcm-text {
  color: var(--ink, #1b2230);
}
/* —— diff 高亮 —— 原文删除标红、改写新增标绿，让用户一眼看到改了什么 */
.rcm-diff-del {
  background: rgba(220, 38, 38, 0.14);
  color: #b91c1c;
  text-decoration: line-through;
  text-decoration-color: rgba(220, 38, 38, 0.5);
  border-radius: 2px;
  padding: 0 1px;
}
.rcm-diff-ins {
  background: rgba(22, 163, 74, 0.16);
  color: #15803d;
  text-decoration: none;
  border-radius: 2px;
  padding: 0 1px;
  font-weight: 500;
}
.rcm-merge-hint {
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 11px;
  font-style: italic;
  color: var(--muted, #6e6557);
  margin: 0;
}
.rcm-reason {
  font-family: var(--font-mono, "JetBrains Mono", monospace);
  font-size: 10px;
  color: var(--accent, #d9461f);
  margin: 4px 0 0;
  letter-spacing: 0.02em;
  line-height: 1.5;
  border-top: 1px dotted var(--gray-faint, #e5e0d8);
  padding-top: 6px;
}
/* 截断警告 —— 当 reason 含"截断"时，用更醒目的背景突出，
   提示用户该段已被按区域空间裁剪，可决定是否采纳或手动微调 */
.rcm-reason-truncated {
  background: rgba(217, 70, 31, 0.12);
  border-top-color: var(--accent, #d9461f);
  border-radius: 0 0 4px 4px;
  margin: 4px -12px -10px;
  padding: 6px 12px 10px;
  font-weight: 600;
}

/* —— 错误 —— */
.rcm-error {
  padding: 8px 24px;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 11px;
  color: var(--accent, #d9461f);
  background: var(--accent-soft, rgba(217, 70, 31, 0.08));
  border-top: 1px solid var(--accent, #d9461f);
  flex-shrink: 0;
}

/* —— 底部 —— */
.rcm-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 14px 24px;
  border-top: 1px solid var(--gray-faint, #e5e0d8);
  background: var(--paper, #faf5ee);
  flex-shrink: 0;
}
.rcm-btn {
  padding: 8px 18px;
  border-radius: 8px;
  font-family: var(--font-body, -apple-system, sans-serif);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s;
}
.rcp-btn-cancel {
  background: transparent;
  color: var(--muted, #6e6557);
  border: 1px solid var(--gray-faint, #e5e0d8);
}
.rcp-btn-cancel:hover:not(:disabled) {
  background: var(--bg, #f7f3ec);
  color: var(--ink, #1b2230);
}
.rcp-btn-adopt {
  background: var(--accent, #d9461f);
  color: #fff;
  border: 1px solid var(--accent, #d9461f);
}
.rcp-btn-adopt:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
}
.rcm-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* —— Transition —— */
.rcm-enter-active,
.rcm-leave-active {
  transition: opacity 0.2s ease;
}
.rcm-enter-active .rcm,
.rcm-leave-active .rcm {
  transition: transform 0.22s ease, opacity 0.2s ease;
}
.rcm-enter-from,
.rcm-leave-to {
  opacity: 0;
}
.rcm-enter-from .rcm,
.rcm-leave-to .rcm {
  transform: translateY(8px) scale(0.98);
  opacity: 0;
}
</style>
