<script setup lang="ts">
/**
 * CardDetailView — 卡片详情视图
 * --------------------------------------------------------------
 * 用户在信息墙上点击卡片后，该视图覆盖在信息墙上方：
 *   - 左侧：放大的卡片视觉（标题/类型/摘要/已填徽标）
 *   - 右侧：字段列表，支持编辑修改与单字段复制
 *
 * 仅 normal 模式：用户主动点开卡片查看/编辑。提供「编辑 / 取消 / 保存」。
 * 首次进入的批量引导填写由 OnboardingGuide 组件独立承担，本组件不再承担
 * 强制补充职责。
 */
import { ref, watch, computed } from 'vue'
import {
  CARD_THEME,
  type CardInfo,
  type FieldItem,
} from './infowall.types'

const props = defineProps<{
  card: CardInfo
  fields: FieldItem[]
  /** 列表型卡片（education/socials）的导航信息：提供时显示 上一条/下一条/新增 */
  nav?: { index: number; total: number }
  /** floating 模式：作为浮层面板渲染（不全屏覆盖），左卡片视觉隐藏 ——
   * 由父组件在面板外渲染放大的卡片原图，配合半透明背景实现"特写"效果。 */
  floating?: boolean
}>()

const emit = defineEmits<{
  close: []
  save: [fields: FieldItem[]]
  prev: []
  next: []
  add: []
}>()

const theme = computed(() => CARD_THEME[props.card.type])
const typeLabel = computed(() => theme.value.label)

// —— 编辑态 ——
const editing = ref(false)
const localFields = ref<FieldItem[]>([])

watch(() => props.fields, (fs) => {
  // 非编辑态才同步，避免覆盖用户正在编辑的内容
  if (!editing.value) {
    localFields.value = fs.map((f) => ({ ...f }))
  }
}, { immediate: true })

watch(() => props.card.id, () => {
  // 切换到另一张卡片时同步字段
  localFields.value = props.fields.map((f) => ({ ...f }))
})

function startEdit() {
  editing.value = true
  localFields.value = props.fields.map((f) => ({ ...f }))
}
function cancelEdit() {
  editing.value = false
  localFields.value = props.fields.map((f) => ({ ...f }))
}

async function onSave() {
  const next = localFields.value.map((f) => ({ ...f }))
  editing.value = false
  emit('save', next)
}

// —— 复制 ——
const toast = ref('')
let toastTimer: number | undefined
function showToast(text: string) {
  toast.value = text
  if (toastTimer) window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => (toast.value = ''), 1600)
}

async function copyValue(val: string, label: string) {
  if (!val) {
    showToast(`${label}为空`)
    return
  }
  try {
    await navigator.clipboard.writeText(val)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = val
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  showToast(`已复制：${label}`)
}
</script>

<template>
  <div class="cdv" :class="{ 'cdv--floating': floating }">
    <!-- 顶部栏 -->
    <header class="cdv-head">
      <button
        class="cdv-back"
        type="button"
        @click="emit('close')"
        aria-label="返回信息墙"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <line x1="19" y1="12" x2="5" y2="12" /><polyline points="12 19 5 12 12 5" />
        </svg>
      </button>
      <div class="cdv-head-titles">
        <span class="cdv-head-type" :style="{ color: theme.color }">{{ theme.icon }} {{ typeLabel }}</span>
        <h2 class="cdv-head-title">{{ card.title || '未命名' }}</h2>
      </div>
      <!-- 列表型卡片导航（education/socials 多条记录切换 + 新增） -->
      <div v-if="nav" class="cdv-nav">
        <button
          class="cdv-nav-btn"
          type="button"
          :disabled="nav.index <= 0"
          aria-label="上一条"
          @click="emit('prev')"
        >‹</button>
        <span class="cdv-nav-count mono-tag">第 {{ nav.index + 1 }} / {{ nav.total }} 条</span>
        <button
          class="cdv-nav-btn"
          type="button"
          :disabled="nav.index >= nav.total - 1"
          aria-label="下一条"
          @click="emit('next')"
        >›</button>
        <button class="cdv-btn cdv-btn--add" type="button" @click="emit('add')">+ 新增</button>
      </div>
      <div class="cdv-head-actions">
        <template v-if="!editing">
          <button class="cdv-btn" type="button" @click="startEdit">编辑</button>
        </template>
        <template v-else>
          <button class="cdv-btn cdv-btn--ghost" type="button" @click="cancelEdit">取消</button>
          <button
            class="cdv-btn cdv-btn--primary"
            type="button"
            @click="onSave"
          >保存</button>
        </template>
      </div>
    </header>

    <div class="cdv-body">
      <!-- 左侧：放大卡片（floating 模式下隐藏 —— 由父组件渲染卡片原图） -->
      <aside v-if="!floating" class="cdv-card" :style="{ '--card-color': theme.color }">
        <span class="cdv-card__bar"></span>
        <span class="cdv-card__type">{{ theme.icon }} {{ typeLabel }}</span>
        <h3 class="cdv-card__title">{{ card.title || '未命名' }}</h3>
        <p v-if="card.subtitle" class="cdv-card__subtitle">{{ card.subtitle }}</p>
        <p class="cdv-card__summary">{{ card.summary || '（暂无内容）' }}</p>
        <span class="cdv-card__badge">{{ card.fieldCount }}/{{ card.totalCount }} 已填</span>
      </aside>

      <!-- 右侧：字段列表 -->
      <section class="cdv-fields">
        <div v-for="(f, i) in (editing ? localFields : fields)" :key="f.key" class="cdv-field">
          <label class="cdv-field__label">{{ f.label }}</label>
          <div class="cdv-field__main">
            <template v-if="editing">
              <textarea
                v-if="(f.multiline && !f.type) || f.type === 'textarea'"
                v-model="localFields[i].value"
                class="cdv-field__ta"
                rows="3"
                :placeholder="`请输入${f.label}`"
              ></textarea>
              <select
                v-else-if="f.type === 'select'"
                v-model="localFields[i].value"
                class="cdv-field__input cdv-field__select"
              >
                <option value="">请选择{{ f.label }}</option>
                <option v-for="o in (f.options || [])" :key="o.value" :value="o.value">
                  {{ o.label }}
                </option>
              </select>
              <input
                v-else-if="f.type === 'date'"
                v-model="localFields[i].value"
                class="cdv-field__input"
                type="date"
                :placeholder="`请输入${f.label}`"
              />
              <input
                v-else-if="f.type === 'month'"
                v-model="localFields[i].value"
                class="cdv-field__input"
                type="month"
                :placeholder="`请输入${f.label}`"
              />
              <input
                v-else
                v-model="localFields[i].value"
                class="cdv-field__input"
                type="text"
                :placeholder="`请输入${f.label}`"
              />
            </template>
            <template v-else>
              <p class="cdv-field__value" :class="{ 'is-empty': !f.value }">
                {{ f.value || '—' }}
              </p>
            </template>
          </div>
          <button
            class="cdv-field__copy"
            type="button"
            :disabled="editing"
            :aria-label="`复制${f.label}`"
            @click="copyValue(f.value, f.label)"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
              <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
            </svg>
          </button>
        </div>
      </section>
    </div>

    <!-- toast -->
    <Transition name="cdv-toast">
      <div v-if="toast" class="cdv-toast">{{ toast }}</div>
    </Transition>
  </div>
</template>

<style scoped>
.cdv {
  position: absolute;
  inset: 0;
  background: var(--bg, #faf8f3);
  z-index: 30;
  display: flex;
  flex-direction: column;
  animation: cdv-in 0.22s ease;
}

/* —— floating 模式：浮层面板（不全屏覆盖），配合父组件的半透明背景 + 卡片原图 —— */
.cdv--floating {
  position: relative;
  inset: auto;
  width: 520px;
  max-width: 50vw;
  max-height: 78vh;
  background: var(--paper, #fffdf7);
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 14px;
  box-shadow: 0 12px 40px rgba(20, 22, 28, 0.14);
  overflow: hidden;
}
.cdv--floating .cdv-head {
  border-radius: 14px 14px 0 0;
}
.cdv--floating .cdv-body {
  padding: 18px 24px 20px;
}
@keyframes cdv-in {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* —— 顶部栏 —— */
.cdv-head {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 16px 28px;
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
  background: var(--paper, #fffdf7);
  flex-shrink: 0;
}
.cdv-back {
  width: 34px; height: 34px;
  border-radius: 50%;
  border: 1px solid var(--gray-faint, #ece7dc);
  background: var(--surface, #fff);
  color: var(--ink, #1a1a1a);
  cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center;
  transition: all 0.18s;
  flex-shrink: 0;
}
.cdv-back:hover { background: var(--ink, #1a1a1a); color: var(--bg, #fff); border-color: var(--ink, #1a1a1a); }
.cdv-back svg { width: 15px; height: 15px; }
.cdv-head-titles { flex: 1; min-width: 0; }
.cdv-head-type { font-size: 11px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; }
.cdv-head-title {
  font-family: var(--font-serif-cn, serif);
  font-size: 20px; font-weight: 600; color: var(--ink, #1a1a1a);
  margin: 2px 0 0; line-height: 1.2;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.cdv-head-actions { display: flex; gap: 8px; flex-shrink: 0; }

/* —— 列表型卡片导航（上一条/下一条/新增） —— */
.cdv-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  padding: 4px 10px;
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 8px;
  background: var(--surface, #fff);
}
.cdv-nav-btn {
  width: 26px;
  height: 26px;
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 5px;
  background: var(--paper, #fffdf7);
  color: var(--ink, #1a1a1a);
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}
.cdv-nav-btn:hover:not(:disabled) {
  background: var(--ink, #1a1a1a);
  color: var(--bg, #fff);
  border-color: var(--ink, #1a1a1a);
}
.cdv-nav-btn:disabled { opacity: 0.35; cursor: not-allowed; }
.cdv-nav-count {
  font-size: 11px;
  color: var(--muted, #888);
  letter-spacing: 0.06em;
  padding: 0 4px;
  white-space: nowrap;
}
.cdv-btn--add {
  padding: 5px 10px;
  font-size: 12px;
  border-style: dashed;
  color: var(--muted, #888);
}
.cdv-btn--add:hover:not(:disabled) {
  border-style: solid;
  color: var(--ink, #1a1a1a);
}
.cdv-btn {
  padding: 7px 16px;
  border-radius: 7px;
  border: 1px solid var(--gray-faint, #ece7dc);
  background: var(--surface, #fff);
  color: var(--ink, #1a1a1a);
  font-size: 13px; font-weight: 500;
  cursor: pointer;
  transition: all 0.16s;
}
.cdv-btn:hover:not(:disabled) { border-color: var(--ink, #1a1a1a); }
.cdv-btn--ghost { background: transparent; color: var(--muted, #888); }
.cdv-btn--primary { background: var(--ink, #1a1a1a); color: var(--bg, #fff); border-color: var(--ink, #1a1a1a); }
.cdv-btn--primary:hover:not(:disabled) { opacity: 0.88; }
.cdv-btn:disabled { opacity: 0.4; cursor: not-allowed; }

/* —— 主体：左卡片 + 右字段 —— */
.cdv-body {
  flex: 1;
  display: flex;
  gap: 24px;
  padding: 24px 28px;
  overflow: hidden;
  min-height: 0;
}

/* 左侧放大卡片 */
.cdv-card {
  width: 320px;
  flex-shrink: 0;
  position: relative;
  padding: 20px 22px 22px 26px;
  background: var(--paper, #fffdf7);
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 14px;
  box-shadow: 0 2px 10px rgba(20,22,28,0.06);
  align-self: flex-start;
}
.cdv-card__bar {
  position: absolute; left: 0; top: 16px; bottom: 16px;
  width: 5px; border-radius: 0 3px 3px 0; background: var(--card-color);
}
.cdv-card__type { font-size: 11px; font-weight: 600; letter-spacing: 0.08em; color: var(--card-color); text-transform: uppercase; }
.cdv-card__title { font-family: var(--font-serif-cn, serif); font-size: 22px; font-weight: 600; color: var(--ink, #1a1a1a); margin: 4px 0 0; line-height: 1.25; }
.cdv-card__subtitle { font-size: 13px; color: var(--muted, #888); margin: 4px 0 0; }
.cdv-card__summary { font-size: 13.5px; color: var(--ink-soft, #555); margin: 10px 0 0; line-height: 1.6; white-space: pre-wrap; }
.cdv-card__badge { display: inline-block; margin-top: 14px; font-size: 11px; font-family: var(--font-mono, monospace); color: var(--muted, #888); background: rgba(20,22,28,0.04); padding: 3px 10px; border-radius: 10px; }

/* 右侧字段列表 */
.cdv-fields {
  flex: 1;
  overflow-y: auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 4px;
}
.cdv-field {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 12px 8px;
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
  transition: background 0.15s;
}
.cdv-field:hover { background: rgba(20,22,28,0.015); }
.cdv-field__label {
  width: 96px;
  flex-shrink: 0;
  font-size: 13px;
  color: var(--muted, #888);
  padding-top: 7px;
  font-weight: 500;
}
.cdv-field__main { flex: 1; min-width: 0; }
.cdv-field__value {
  font-size: 14px;
  color: var(--ink, #1a1a1a);
  margin: 0;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  padding-top: 6px;
}
.cdv-field__value.is-empty { color: #cbd5e1; }
.cdv-field__input, .cdv-field__ta {
  width: 100%;
  padding: 7px 11px;
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 6px;
  background: var(--surface, #fff);
  font-size: 14px;
  color: var(--ink, #1a1a1a);
  font-family: var(--font-body, inherit);
  line-height: 1.5;
  outline: none;
  transition: border-color 0.15s;
}
.cdv-field__input:focus, .cdv-field__ta:focus { border-color: var(--ink, #1a1a1a); }
.cdv-field__ta { resize: vertical; min-height: 60px; }
.cdv-field__select {
  appearance: none;
  -webkit-appearance: none;
  background-image: url("data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' viewBox='0 0 10 6'%3E%3Cpath fill='none' stroke='%231a1a1a' stroke-width='1.4' stroke-linecap='round' stroke-linejoin='round' d='M1 1l4 4 4-4'/%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: right 12px center;
  background-size: 10px 6px;
  padding-right: 32px;
  cursor: pointer;
}
.cdv-field__copy {
  flex-shrink: 0;
  width: 32px; height: 32px;
  margin-top: 4px;
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 6px;
  background: var(--surface, #fff);
  color: var(--muted, #888);
  cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center;
  transition: all 0.15s;
}
.cdv-field__copy:hover:not(:disabled) { color: var(--ink, #1a1a1a); border-color: var(--ink, #1a1a1a); }
.cdv-field__copy:disabled { opacity: 0.4; cursor: not-allowed; }

/* toast */
.cdv-toast {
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
  z-index: 40;
}
.cdv-toast-enter-active, .cdv-toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.cdv-toast-enter-from, .cdv-toast-leave-to { opacity: 0; transform: translate(-50%, 8px); }

@media (max-width: 900px) {
  .cdv-body { flex-direction: column; }
  .cdv-card { width: 100%; }
}
</style>
