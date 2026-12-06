<script setup lang="ts">
/**
 * DayPicker —— 自研"年月日"选择器（三级面板）
 * --------------------------------------------------------------
 * 替代 HTML5 <input type="date">，解决原生控件在不同浏览器样式不统一、
 * 中文下"年/月/日"需逐位拨轮的问题。
 *
 * 数据格式：与原 input type=date 完全一致 —— "YYYY-MM-DD"，空值传空串。
 *
 * 面板布局（三级联动）：
 *   ① 年份级：顶部快速年份按钮 + 12 年网格，点选切到月份级
 *   ② 月份级：12 个月网格，点选切到日期级
 *   ③ 日期级：标准月历，6×7 网格，点选即选中
 *
 * 头部"面包屑"：年 → 月 → 日，点上面可逐级回退；左右箭头只翻当前级别。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

interface Props {
  modelValue?: string
  placeholder?: string
  /** 年份下限（含），默认 1950 */
  minYear?: number
  /** 年份上限（含），默认 当前年 */
  maxYear?: number
  /** 不允许选择未来日期（默认 true，出生日期场景适用） */
  noFuture?: boolean
  /** 顶部"快速年份"快捷按钮（默认近 6 年）。空数组则不显示 */
  quickYears?: number[]
  disabled?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  modelValue: '',
  placeholder: '选择日期',
  minYear: 1950,
  maxYear: () => new Date().getFullYear(),
  noFuture: true,
  quickYears: () => {
    const y = new Date().getFullYear()
    return [y - 5, y - 4, y - 3, y - 2, y - 1, y]
  },
  disabled: false,
})
const emit = defineEmits<{ 'update:modelValue': [string] }>()

const open = ref(false)
const triggerRef = ref<HTMLElement | null>(null)
const popRef = ref<HTMLElement | null>(null)

type Panel = 'year' | 'month' | 'day'
const panel = ref<Panel>('day')

function parseYMD(v: string): { y: number; m: number; d: number } | null {
  if (!v) return null
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v)
  if (!m) return null
  const y = Number(m[1]); const mo = Number(m[2]); const dd = Number(m[3])
  if (!y || !mo || !dd || mo < 1 || mo > 12 || dd < 1 || dd > 31) return null
  return { y, m: mo, d: dd }
}

const cur = computed(() => parseYMD(props.modelValue))
const today = new Date()
const todayKey = today.getFullYear() * 10000 + (today.getMonth() + 1) * 100 + today.getDate()

// 面板当前浏览的年 / 月
const viewYear = ref<number>(props.maxYear)
const viewMonth = ref<number>(today.getMonth() + 1)
// 年份面板的十年窗口起点：12 个年份，3 行 × 4 列
const viewYearStart = ref<number>(Math.max(props.minYear, props.maxYear - 11))

watch(
  () => props.modelValue,
  (v) => {
    const p = parseYMD(v)
    if (p) {
      viewYear.value = p.y
      viewMonth.value = p.m
      // 把年份窗口对齐到能完整显示当前年份
      viewYearStart.value = Math.max(props.minYear, p.y - (p.y - props.minYear) % 12)
    }
  },
  { immediate: true },
)

const displayText = computed(() => {
  if (!cur.value) return ''
  const { y, m, d } = cur.value
  return `${y} 年 ${m} 月 ${d} 日`
})

function toggle() { if (!props.disabled) open.value = !open.value }
function close() { open.value = false }

// —— 年份面板：12 年网格 ——
const yearCells = computed<number[]>(() => {
  const list: number[] = []
  for (let i = 0; i < 12; i++) list.push(viewYearStart.value + i)
  return list
})
function canPrevYearWin() {
  return viewYearStart.value - 12 >= props.minYear
}
function canNextYearWin() {
  return viewYearStart.value + 12 <= props.maxYear + 1
}
function stepYearWindow(delta: number) {
  const ny = viewYearStart.value + delta * 12
  if (ny < props.minYear) return
  if (ny + 12 > props.maxYear + 1) return
  viewYearStart.value = ny
}
function pickYear(y: number) {
  if (y < props.minYear || y > props.maxYear) return
  viewYear.value = y
  panel.value = 'month'
}
// 快速年份
function quickPickYear(y: number) {
  if (y < props.minYear || y > props.maxYear) return
  viewYear.value = y
  panel.value = 'month'
}

// —— 月份面板：12 个月 ——
const months = Array.from({ length: 12 }, (_, i) => i + 1)
function pickMonth(m: number) {
  viewMonth.value = m
  panel.value = 'day'
}
function canPrevYear() { return viewYear.value > props.minYear }
function canNextYear() {
  if (!props.noFuture) return viewYear.value < props.maxYear
  return viewYear.value < today.getFullYear()
}
function stepYear(delta: number) {
  const ny = viewYear.value + delta
  if (ny < props.minYear || ny > props.maxYear) return
  viewYear.value = ny
}

// —— 日期面板：6×7 网格 ——
type DayCell = { day: number; inMonth: boolean; dateKey: number; y: number; m: number }
const cells = computed<DayCell[]>(() => {
  const firstDow = new Date(viewYear.value, viewMonth.value - 1, 1).getDay()
  const daysInMonth = new Date(viewYear.value, viewMonth.value, 0).getDate()
  const prevMonthDays = new Date(viewYear.value, viewMonth.value - 1, 0).getDate()
  const list: DayCell[] = []
  for (let i = firstDow - 1; i >= 0; i--) {
    const d = prevMonthDays - i
    const m = viewMonth.value === 1 ? 12 : viewMonth.value - 1
    const y = viewMonth.value === 1 ? viewYear.value - 1 : viewYear.value
    list.push({ day: d, inMonth: false, dateKey: y * 10000 + m * 100 + d, y, m })
  }
  for (let d = 1; d <= daysInMonth; d++) {
    list.push({ day: d, inMonth: true, dateKey: viewYear.value * 10000 + viewMonth.value * 100 + d, y: viewYear.value, m: viewMonth.value })
  }
  let nextD = 1
  while (list.length < 42) {
    const m = viewMonth.value === 12 ? 1 : viewMonth.value + 1
    const y = viewMonth.value === 12 ? viewYear.value + 1 : viewYear.value
    list.push({ day: nextD, inMonth: false, dateKey: y * 10000 + m * 100 + nextD, y, m })
    nextD++
  }
  return list
})
function isDisabled(c: DayCell): boolean {
  if (c.y < props.minYear || c.y > props.maxYear) return true
  if (props.noFuture && c.dateKey > todayKey) return true
  return false
}
function isSelected(c: DayCell): boolean {
  if (!cur.value) return false
  return cur.value.y === c.y && cur.value.m === c.m && cur.value.d === c.day
}
function isToday(c: DayCell): boolean { return c.dateKey === todayKey }

function pick(c: DayCell) {
  if (isDisabled(c)) return
  emit('update:modelValue', `${c.y}-${String(c.m).padStart(2, '0')}-${String(c.day).padStart(2, '0')}`)
  close()
}
function stepMonth(delta: number) {
  let nm = viewMonth.value + delta
  let ny = viewYear.value
  if (nm < 1) { nm = 12; ny-- }
  if (nm > 12) { nm = 1; ny++ }
  if (ny < props.minYear || ny > props.maxYear) return
  viewYear.value = ny
  viewMonth.value = nm
}
function canPrevMonth() {
  if (viewYear.value > props.minYear) return true
  return viewYear.value === props.minYear && viewMonth.value > 1
}
function canNextMonth() {
  if (!props.noFuture) {
    if (viewYear.value < props.maxYear) return true
    return viewYear.value === props.maxYear && viewMonth.value < 12
  }
  if (viewYear.value < today.getFullYear()) return true
  return viewYear.value === today.getFullYear() && viewMonth.value <= today.getMonth() + 1
}

// —— 面包屑：点击回退上一层 ——
function crumbTo(p: Panel) { panel.value = p }

// 打开时默认进入「年份级」——更符合用户"先选年"的预期
function openTo(p: Panel) {
  panel.value = p
  open.value = true
}
function toggleSmart() {
  if (open.value) { close(); return }
  // 已有值 → 直接进入日期级（用户可能想微调某天）
  // 无值 → 进入年份级（先选年）
  openTo(cur.value ? 'day' : 'year')
}

function jumpToToday() {
  viewYear.value = today.getFullYear()
  viewMonth.value = today.getMonth() + 1
  pick({ day: today.getDate(), inMonth: true, dateKey: todayKey, y: viewYear.value, m: viewMonth.value })
}
function clearAll() {
  emit('update:modelValue', '')
  close()
}

// 点外部 / ESC 关闭
function onDocClick(e: MouseEvent) {
  if (!open.value) return
  const t = e.target as Node
  if (triggerRef.value?.contains(t)) return
  if (popRef.value?.contains(t)) return
  close()
}
function onKey(e: KeyboardEvent) { if (e.key === 'Escape' && open.value) close() }
onMounted(() => {
  document.addEventListener('mousedown', onDocClick)
  document.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocClick)
  document.removeEventListener('keydown', onKey)
})

const weekHeader = ['日', '一', '二', '三', '四', '五', '六']
</script>

<template>
  <div class="dp" :class="{ open, disabled }">
    <button ref="triggerRef" type="button" class="dp-trigger"
            :disabled="disabled" :aria-expanded="open" @click="toggleSmart">
      <span v-if="displayText" class="dp-text">{{ displayText }}</span>
      <span v-else class="dp-placeholder">{{ placeholder }}</span>
      <span class="dp-caret" aria-hidden="true">▾</span>
    </button>

    <div v-if="open" ref="popRef" class="dp-pop" role="dialog" aria-label="选择日期">
      <!-- 面包屑 -->
      <div class="dp-crumbs">
        <button type="button" class="dp-crumb"
                :class="{ active: panel === 'year' }"
                @click="crumbTo('year')">{{ viewYear }} 年</button>
        <span class="dp-crumb-sep">›</span>
        <button v-if="panel !== 'year'" type="button" class="dp-crumb"
                :class="{ active: panel === 'month' }"
                @click="crumbTo('month')">{{ viewMonth }} 月</button>
        <span v-if="panel !== 'year'" class="dp-crumb-sep">›</span>
        <button v-if="panel === 'day'" type="button" class="dp-crumb active"
                disabled>日</button>
      </div>

      <!-- ① 年份面板 -->
      <div v-if="panel === 'year'">
        <!-- 快速年份按钮 -->
        <div v-if="quickYears.length" class="dp-quick">
          <span class="dp-quick-label">快速</span>
          <button v-for="y in quickYears" :key="y" type="button"
                  class="dp-quick-btn"
                  :class="{ active: y === viewYear, disabled: y < minYear || y > maxYear }"
                  :disabled="y < minYear || y > maxYear"
                  @click="quickPickYear(y)">
            {{ y }}
          </button>
        </div>

        <!-- 12 年窗口 -->
        <div class="dp-head">
          <button type="button" class="dp-nav" :disabled="!canPrevYearWin()" @click="stepYearWindow(-1)">←</button>
          <div class="dp-title">{{ viewYearStart }} - {{ viewYearStart + 11 }}</div>
          <button type="button" class="dp-nav" :disabled="!canNextYearWin()" @click="stepYearWindow(1)">→</button>
        </div>
        <div class="dp-ygrid">
          <button v-for="y in yearCells" :key="y" type="button"
                  class="dp-ycell"
                  :class="{
                    active: y === viewYear,
                    disabled: y < minYear || y > maxYear,
                  }"
                  :disabled="y < minYear || y > maxYear"
                  @click="pickYear(y)">
            {{ y }}
          </button>
        </div>
      </div>

      <!-- ② 月份面板 -->
      <div v-else-if="panel === 'month'">
        <div class="dp-head">
          <button type="button" class="dp-nav" :disabled="!canPrevYear()" @click="stepYear(-1)">←</button>
          <div class="dp-title">{{ viewYear }} 年</div>
          <button type="button" class="dp-nav" :disabled="!canNextYear()" @click="stepYear(1)">→</button>
        </div>
        <div class="dp-mgrid">
          <button v-for="m in months" :key="m" type="button"
                  class="dp-mcell"
                  :class="{
                    active: viewYear === (cur && cur.y) && m === (cur && cur.m),
                  }"
                  @click="pickMonth(m)">
            {{ m }} 月
          </button>
        </div>
      </div>

      <!-- ③ 日期面板 -->
      <div v-else>
        <div class="dp-head">
          <button type="button" class="dp-nav" :disabled="!canPrevMonth()" @click="stepMonth(-1)">←</button>
          <div class="dp-title">{{ viewYear }} 年 {{ viewMonth }} 月</div>
          <button type="button" class="dp-nav" :disabled="!canNextMonth()" @click="stepMonth(1)">→</button>
        </div>
        <div class="dp-weekrow">
          <span v-for="w in weekHeader" :key="w" class="dp-weekcell">{{ w }}</span>
        </div>
        <div class="dp-grid">
          <button v-for="(c, i) in cells" :key="i" type="button"
                  class="dp-cell"
                  :class="{
                    out: !c.inMonth,
                    selected: isSelected(c),
                    today: isToday(c),
                    disabled: isDisabled(c),
                  }"
                  :disabled="isDisabled(c)"
                  @click="pick(c)">
            {{ c.day }}
          </button>
        </div>
      </div>

      <div class="dp-foot">
        <button type="button" class="dp-foot-btn" @click="jumpToToday">今天</button>
        <button type="button" class="dp-foot-btn ghost" @click="clearAll">清空</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dp { position: relative; display: inline-block; width: 100%; }

.dp-trigger {
  width: 100%; display: flex; align-items: center; justify-content: space-between;
  padding: 10px 12px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--bg); color: var(--ink);
  font-family: var(--font-body); font-size: 14px;
  cursor: pointer; outline: none;
  transition: border-color 0.2s ease;
}
.dp-trigger:hover:not(:disabled) { border-color: var(--accent); }
.dp-trigger:focus-visible { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(230, 74, 31, 0.1); }
.dp-trigger:disabled { opacity: 0.5; cursor: not-allowed; }
.dp-text { color: var(--ink); }
.dp-placeholder { color: var(--gray-light); }
.dp-caret { color: var(--muted); font-size: 11px; }

.dp-pop {
  position: absolute; top: calc(100% + 6px); left: 0; z-index: 50;
  width: 296px; padding: 12px;
  background: var(--paper); border: 1px solid var(--ink);
  border-radius: var(--r-md);
  box-shadow: 6px 6px 0 var(--ink);
  font-family: var(--font-body);
}

/* —— 面包屑 —— */
.dp-crumbs {
  display: flex; align-items: center; gap: 6px;
  padding-bottom: 8px; margin-bottom: 8px;
  border-bottom: 1px dashed var(--line-soft);
  font-size: 12px;
}
.dp-crumb {
  padding: 2px 8px; border: 1px solid transparent; border-radius: 999px;
  background: transparent; color: var(--muted); cursor: pointer;
  font-family: var(--font-body); font-size: 12px;
}
.dp-crumb:hover:not(:disabled) { color: var(--ink); border-color: var(--line); }
.dp-crumb.active {
  background: var(--ink); color: var(--bg); border-color: var(--ink);
  cursor: default;
}
.dp-crumb-sep { color: var(--gray-light); font-size: 11px; }

/* —— 通用头部 —— */
.dp-head {
  display: grid; grid-template-columns: 32px 1fr 32px; align-items: center;
  padding-bottom: 8px;
}
.dp-title { text-align: center; font-size: 14px; font-weight: 600; color: var(--ink); }
.dp-nav {
  width: 28px; height: 28px; padding: 0; border: 1px solid var(--line);
  background: var(--bg); color: var(--ink); cursor: pointer;
  border-radius: 50%; font-size: 12px;
}
.dp-nav:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
.dp-nav:disabled { opacity: 0.3; cursor: not-allowed; }

/* —— 快速年份按钮 —— */
.dp-quick {
  display: flex; align-items: center; gap: 6px;
  flex-wrap: wrap;
  padding: 6px 0 10px;
  margin-bottom: 8px; border-bottom: 1px dashed var(--line-soft);
}
.dp-quick-label {
  font-size: 10px; color: var(--muted);
  font-family: var(--font-mono); letter-spacing: 0.1em;
}
.dp-quick-btn {
  padding: 3px 8px; border: 1px solid var(--line); border-radius: 999px;
  background: var(--bg); color: var(--ink-soft);
  font-size: 12px; cursor: pointer;
  font-family: var(--font-body); font-variant-numeric: tabular-nums;
}
.dp-quick-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
.dp-quick-btn.active {
  background: var(--ink); color: var(--bg); border-color: var(--ink);
}
.dp-quick-btn.disabled { opacity: 0.3; cursor: not-allowed; }

/* —— 年份网格（4×3） —— */
.dp-ygrid {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
}
.dp-ycell {
  padding: 14px 4px; border: 1px solid transparent; border-radius: 4px;
  background: transparent; color: var(--ink);
  font-size: 14px; font-weight: 500; cursor: pointer;
  font-family: var(--font-body); font-variant-numeric: tabular-nums;
  transition: all 0.15s ease;
}
.dp-ycell:hover:not(:disabled) {
  background: var(--bg); border-color: var(--line);
}
.dp-ycell.active {
  background: var(--ink); color: var(--bg); border-color: var(--ink);
}
.dp-ycell.disabled { opacity: 0.3; cursor: not-allowed; }

/* —— 月份网格（4×3） —— */
.dp-mgrid {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
  margin-top: 6px;
}
.dp-mcell {
  padding: 12px 4px; border: 1px solid transparent; border-radius: 4px;
  background: transparent; color: var(--ink); font-size: 13px; cursor: pointer;
  font-family: var(--font-body);
  transition: all 0.15s ease;
}
.dp-mcell:hover { background: var(--bg); border-color: var(--line); }
.dp-mcell.active {
  background: var(--ink); color: var(--bg); border-color: var(--ink);
}

/* —— 日期面板 —— */
.dp-weekrow {
  display: grid; grid-template-columns: repeat(7, 1fr);
  margin-top: 8px;
}
.dp-weekcell {
  text-align: center; font-size: 11px; color: var(--muted);
  font-family: var(--font-mono); letter-spacing: 0.05em;
  padding: 6px 0;
}
.dp-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; }
.dp-cell {
  padding: 8px 0; border: 1px solid transparent; border-radius: 4px;
  background: transparent; color: var(--ink); font-size: 13px; cursor: pointer;
  font-family: var(--font-body);
  transition: all 0.15s ease;
}
.dp-cell.out { color: var(--gray-light); }
.dp-cell:not(.disabled):not(.selected):hover { background: var(--bg); border-color: var(--line); }
.dp-cell.today { border-color: var(--accent); color: var(--accent); }
.dp-cell.selected { background: var(--ink); color: var(--bg); border-color: var(--ink); }
.dp-cell.selected.today { color: var(--bg); border-color: var(--ink); }
.dp-cell.disabled { opacity: 0.3; cursor: not-allowed; }

/* —— 底部 —— */
.dp-foot {
  display: flex; gap: 6px; padding-top: 10px;
  margin-top: 8px; border-top: 1px dashed var(--line-soft);
}
.dp-foot-btn {
  flex: 1; padding: 6px 8px; border: 1px solid var(--line); border-radius: 999px;
  background: var(--bg); color: var(--muted); font-size: 12px; cursor: pointer;
  font-family: var(--font-body);
}
.dp-foot-btn:hover { border-color: var(--accent); color: var(--accent); }
.dp-foot-btn.ghost { background: transparent; }
</style>