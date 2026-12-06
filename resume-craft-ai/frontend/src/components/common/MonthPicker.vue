<script setup lang="ts">
/**
 * MonthPicker —— 自研"年月"选择器
 * --------------------------------------------------------------
 * 替代 HTML5 <input type="month">，解决原生控件在不同浏览器样式不统一、
 * 中文下"年/月"需逐位拨轮的问题。
 *
 * 数据格式：与原 input type=month 完全一致 —— "YYYY-MM"，空值传空串。
 *
 * 面板布局：
 *   ┌──── 年份选择头 (←/→) ────┐
 *   │   年：2025（≤当前年）    │
 *   ├───────────────────────────┤
 *   │ 1月 2月 3月 4月 5月 6月   │  ← 月份网格（点击即选）
 *   │ 7月 8月 9月 10月 11月 12月│
 *   └───────────────────────────┘
 *
 * "至今"：当 allowPresent=true 时显示一个底部开关，选中后 v-model 保持
 * 原值不变，并通过 emit('present') 通知父组件（通常父组件把 end 清空）。
 * 组件不会自动清空 v-model 的"约定"，由父组件决定如何处理"至今"语义。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

interface Props {
  modelValue?: string
  placeholder?: string
  /** 年份下限（含），默认 1990 */
  minYear?: number
  /** 年份上限（含），默认 当前年 + 0 */
  maxYear?: number
  /** 是否允许"至今"（不传值）。仅在父组件需要此语义时打开 */
  allowPresent?: boolean
  /** 当前是否处于"至今"状态（由父组件控制） */
  present?: boolean
  disabled?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  modelValue: '',
  placeholder: '选择年月',
  minYear: 1990,
  maxYear: () => new Date().getFullYear(),
  allowPresent: false,
  present: false,
  disabled: false,
})

const emit = defineEmits<{
  'update:modelValue': [string]
  'update:present': [boolean]
}>()

const open = ref(false)
const triggerRef = ref<HTMLElement | null>(null)
const popRef = ref<HTMLElement | null>(null)

// 解析当前值
function parseYM(v: string): { year: number; month: number } | null {
  if (!v) return null
  const m = /^(\d{4})-(\d{2})$/.exec(v)
  if (!m) return null
  const y = Number(m[1])
  const mo = Number(m[2])
  if (!y || !mo || mo < 1 || mo > 12) return null
  if (y < props.minYear || y > props.maxYear) return null
  return { year: y, month: mo }
}

// 面板当前浏览的年份（与选中值独立）
const viewYear = ref<number>(props.maxYear)

// 同步：modelValue → viewYear
watch(
  () => props.modelValue,
  (v) => {
    const p = parseYM(v)
    if (p) viewYear.value = p.year
  },
  { immediate: true },
)

const cur = computed(() => parseYM(props.modelValue))
const displayText = computed(() => {
  if (props.present) return '至今'
  if (cur.value) return `${cur.value.year} 年 ${cur.value.month} 月`
  return ''
})

function toggle() {
  if (props.disabled) return
  open.value = !open.value
}
function close() {
  open.value = false
}
function pickMonth(m: number) {
  const y = viewYear.value
  emit('update:modelValue', `${y}-${String(m).padStart(2, '0')}`)
  if (props.present) emit('update:present', false)
  close()
}
function stepYear(delta: number) {
  const ny = viewYear.value + delta
  if (ny < props.minYear || ny > props.maxYear) return
  viewYear.value = ny
}
function jumpToToday() {
  const t = new Date()
  viewYear.value = t.getFullYear()
  pickMonth(t.getMonth() + 1)
}
function clearAll() {
  emit('update:modelValue', '')
  if (props.present) emit('update:present', false)
  close()
}
function togglePresent() {
  if (!props.allowPresent) return
  emit('update:present', !props.present)
  if (!props.present) {
    // 切到"至今"：v-model 留原值没关系），关闭面板
    close()
  }
}

// 点外部关闭
function onDocClick(e: MouseEvent) {
  if (!open.value) return
  const t = e.target as Node
  if (triggerRef.value?.contains(t)) return
  if (popRef.value?.contains(t)) return
  close()
}
onMounted(() => document.addEventListener('mousedown', onDocClick))
onBeforeUnmount(() => document.removeEventListener('mousedown', onDocClick))

// ESC 关闭
function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && open.value) close()
}
onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))

const months = Array.from({ length: 12 }, (_, i) => i + 1)
const canPrevYear = computed(() => viewYear.value > props.minYear)
const canNextYear = computed(() => viewYear.value < props.maxYear)
</script>

<template>
  <div class="mp" :class="{ open, present: present, disabled }">
    <button
      ref="triggerRef"
      type="button"
      class="mp-trigger"
      :disabled="disabled"
      :aria-expanded="open"
      @click="toggle"
    >
      <span v-if="displayText" class="mp-text">{{ displayText }}</span>
      <span v-else class="mp-placeholder">{{ placeholder }}</span>
      <span class="mp-caret" aria-hidden="true">▾</span>
    </button>

    <div v-if="open" ref="popRef" class="mp-pop" role="dialog" aria-label="选择年月">
      <!-- 年份头 -->
      <div class="mp-head">
        <button type="button" class="mp-nav" :disabled="!canPrevYear" @click="stepYear(-1)">←</button>
        <div class="mp-year">{{ viewYear }} 年</div>
        <button type="button" class="mp-nav" :disabled="!canNextYear" @click="stepYear(1)">→</button>
      </div>

      <!-- 月份网格 -->
      <div class="mp-grid">
        <button
          v-for="m in months"
          :key="m"
          type="button"
          class="mp-cell"
          :class="{
            active:
              cur && cur.year === viewYear && cur.month === m && !present,
            dim: !canPrevYear && m > 1 && false, // 占位，未来可加日期限定
          }"
          @click="pickMonth(m)"
        >
          {{ m }} 月
        </button>
      </div>

      <!-- 底部操作 -->
      <div class="mp-foot">
        <button v-if="allowPresent" type="button" class="mp-foot-btn"
                :class="{ on: present }" @click="togglePresent">
          至今
        </button>
        <button type="button" class="mp-foot-btn" @click="jumpToToday">本月</button>
        <button type="button" class="mp-foot-btn ghost" @click="clearAll">清空</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mp { position: relative; display: inline-block; width: 100%; }

.mp-trigger {
  width: 100%;
  display: flex; align-items: center; justify-content: space-between;
  padding: 10px 12px; border: 1px solid var(--line);
  border-radius: 4px; background: var(--bg); color: var(--ink);
  font-family: var(--font-body); font-size: 14px;
  cursor: pointer; outline: none;
  transition: border-color 0.2s ease;
}
.mp-trigger:hover:not(:disabled) { border-color: var(--accent); }
.mp-trigger:focus-visible { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(230, 74, 31, 0.1); }
.mp-trigger:disabled { opacity: 0.5; cursor: not-allowed; }
.mp-text { color: var(--ink); }
.mp-placeholder { color: var(--gray-light); }
.mp-caret { color: var(--muted); font-size: 11px; }

.mp.present .mp-trigger { color: var(--accent); }

.mp-pop {
  position: absolute; top: calc(100% + 6px); left: 0; z-index: 50;
  width: 280px; padding: 12px;
  background: var(--paper); border: 1px solid var(--ink);
  border-radius: var(--r-md);
  box-shadow: 6px 6px 0 var(--ink);
  font-family: var(--font-body);
}

.mp-head {
  display: grid; grid-template-columns: 32px 1fr 32px; align-items: center;
  padding-bottom: 10px; border-bottom: 1px dashed var(--line-soft);
}
.mp-year { text-align: center; font-size: 14px; font-weight: 600; color: var(--ink); }
.mp-nav {
  width: 28px; height: 28px; padding: 0; border: 1px solid var(--line);
  background: var(--bg); color: var(--ink); cursor: pointer;
  border-radius: 50%; font-size: 12px;
}
.mp-nav:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
.mp-nav:disabled { opacity: 0.3; cursor: not-allowed; }

.mp-grid {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
  margin-top: 10px;
}
.mp-cell {
  padding: 10px 4px; border: 1px solid transparent; border-radius: 4px;
  background: transparent; color: var(--ink); font-size: 13px; cursor: pointer;
  font-family: var(--font-body);
  transition: all 0.15s ease;
}
.mp-cell:hover { background: var(--bg); border-color: var(--line); }
.mp-cell.active {
  background: var(--ink); color: var(--bg);
  border-color: var(--ink);
}

.mp-foot {
  display: flex; gap: 6px; padding-top: 10px;
  margin-top: 8px; border-top: 1px dashed var(--line-soft);
}
.mp-foot-btn {
  flex: 1; padding: 6px 8px; border: 1px solid var(--line); border-radius: 999px;
  background: var(--bg); color: var(--muted); font-size: 12px; cursor: pointer;
  font-family: var(--font-body);
}
.mp-foot-btn:hover { border-color: var(--accent); color: var(--accent); }
.mp-foot-btn.on { background: var(--ink); border-color: var(--ink); color: var(--bg); }
.mp-foot-btn.ghost { background: transparent; }
</style>