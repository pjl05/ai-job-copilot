<script setup lang="ts">
/**
 * Step4Star —— STAR 结构化
 * --------------------------------------------------------------
 * 每段经历调 LLM → STAR 卡片（S/T/A/R）。进入即对未结构化的经历
 * 自动跑一次 starize；之后用户可编辑各字段、调顺序。
 * STAR 结构更新到 state.experiences[].star，变更防抖落库。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'
import type { StarState } from '../../stores/guidedResume'

const store = useGuidedResumeStore()

const STAR_LABELS: { key: keyof StarState; label: string; desc: string }[] = [
  { key: 's', label: 'S · 情境', desc: '背景与环境' },
  { key: 't', label: 'T · 任务', desc: '目标与挑战' },
  { key: 'a', label: 'A · 行动', desc: '具体做法' },
  { key: 'r', label: 'R · 结果', desc: '量化成果' },
]

// 本地 STAR 副本（按经历 id 索引）
const starMap = ref<Record<string, StarState>>({})
function emptyStar(): StarState { return { s: '', t: '', a: '', r: '' } }

// 给空 id 或缺失 id 的条目兜底分配一个稳定的合成 id（基于下标），避免
// map[e.id] 因多段共享同 id 而互相覆盖，导致"两段经历显示同一份 STAR"。
function fallbackId(idx: number, rawId: unknown): string {
  if (typeof rawId === 'string' && rawId) return rawId
  return `__idx_${idx}__`
}
function syncFromStore() {
  const map: Record<string, StarState> = {}
  store.experiences.forEach((e, i) => {
    map[fallbackId(i, e.id)] = e.star ? { ...e.star } : emptyStar()
  })
  starMap.value = map
}
syncFromStore()
watch(() => store.experiences, syncFromStore, { deep: false })

const experiences = computed(() => store.experiences)

// 本地编辑 → 防抖落库
let timer: ReturnType<typeof setTimeout> | null = null
function flushLocal() {
  // 同步本地 session state
  const updated = store.experiences.map((e, i) => ({
    ...e,
    star: starMap.value[fallbackId(i, e.id)] ? { ...starMap.value[fallbackId(i, e.id)] } : null,
  }))
  if (store.session) {
    store.session.state_json = { ...store.state, experiences: updated }
  }
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    store.scheduleSave({ experiences: JSON.parse(JSON.stringify(updated)) })
  }, 500)
}

// —— 自动 STAR 化 ——
const errorMsg = ref('')
async function runStarize() {
  errorMsg.value = ''
  try {
    await store.starizeExperiences()
    syncFromStore()
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.detail || 'STAR 结构化失败，请稍后重试'
  }
}

onMounted(async () => {
  if (store.hasGenerated) return
  if (experiences.value.length === 0) return
  // 有未结构化的经历 → 自动跑一次
  const need = experiences.value.some((e) => !e.star || (!e.star.s && !e.star.a))
  if (need) {
    await runStarize()
  }
})

function moveItem(i: number, dir: -1 | 1) {
  const j = i + dir
  if (j < 0 || j >= experiences.value.length) return
  const updated = [...experiences.value]
  ;[updated[i], updated[j]] = [updated[j], updated[i]]
  if (store.session) {
    store.session.state_json = { ...store.state, experiences: updated }
  }
  store.scheduleSave({ experiences: updated })
}
</script>

<template>
  <div class="s4">
    <header class="s4-head">
      <h2 class="s4-title">STAR 结构化</h2>
      <p class="s4-desc">AI 把每段经历按 STAR 法则提炼，突出亮点与成果。你可以编辑任何字段。</p>
    </header>

    <div v-if="store.starLoading" class="s4-loading">
      <span class="s4-spinner" /> 正在结构化 {{ experiences.length }} 段经历…
    </div>

    <p v-if="errorMsg" class="s4-err">{{ errorMsg }}</p>

    <div v-if="!store.starLoading" class="s4-list">
      <div v-for="(exp, i) in experiences" :key="exp.id || i" class="s4-card">
        <div class="s4-card-head">
          <div class="s4-card-title">
            <span class="s4-type">{{ exp.type === 'intern' ? '实习' : '项目' }}</span>
            <span class="s4-org">{{ exp.org || '未命名' }}</span>
            <span class="s4-role">{{ exp.role }} · {{ exp.time }}</span>
          </div>
          <div class="s4-tools">
            <button class="s4-move" type="button" :disabled="i === 0" @click="moveItem(i, -1)">↑</button>
            <button class="s4-move" type="button" :disabled="i === experiences.length - 1" @click="moveItem(i, 1)">↓</button>
          </div>
        </div>

        <div class="s4-star-grid">
          <label v-for="f in STAR_LABELS" :key="f.key" class="s4-star-field">
            <span class="s4-star-label">{{ f.label }}<em>{{ f.desc }}</em></span>
            <textarea
              :value="starMap[fallbackId(i, exp.id)]?.[f.key] || ''"
              class="s4-star-input"
              rows="2"
              @input="(e: any) => { const k = fallbackId(i, exp.id); if (!starMap[k]) starMap[k] = emptyStar(); starMap[k][f.key] = e.target.value; flushLocal(); }"
            ></textarea>
          </label>
        </div>
      </div>
    </div>

    <button v-if="!store.starLoading && experiences.length > 0" class="s4-retry" type="button" :disabled="store.starLoading" @click="runStarize">
      重新结构化
    </button>

    <p v-if="experiences.length === 0" class="s4-empty">没有经历可结构化，请返回上一步补充。</p>
  </div>
</template>

<style scoped>
.s4-head { margin-bottom: 20px; }
.s4-title { font-family: var(--font-serif-cn); font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s4-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s4-loading { display: flex; align-items: center; gap: 10px; padding: 24px; color: var(--muted); justify-content: center; }
.s4-spinner { width: 18px; height: 18px; border: 2px solid var(--line); border-top-color: var(--accent); border-radius: 50%; animation: s4-spin 0.8s linear infinite; }
@keyframes s4-spin { to { transform: rotate(360deg); } }

.s4-err { color: var(--accent); font-size: 13px; margin: 8px 0; }

.s4-list { display: flex; flex-direction: column; gap: 14px; margin-bottom: 14px; }
.s4-card { background: var(--paper); border: 1px solid var(--line-soft); border-radius: var(--r-md); padding: 16px; }
.s4-card-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; padding-bottom: 10px; border-bottom: 1px dashed var(--line-soft); }
.s4-card-title { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.s4-type { padding: 2px 8px; border-radius: 4px; background: var(--accent-soft); color: var(--accent); font-size: 11px; font-weight: 600; }
.s4-org { font-family: var(--font-serif-cn); font-size: 16px; font-weight: 600; color: var(--ink); }
.s4-role { font-size: 12px; color: var(--muted); }
.s4-tools { display: flex; gap: 6px; }
.s4-move { padding: 4px 10px; border: 1px solid var(--line); border-radius: 4px; background: transparent; color: var(--muted); font-size: 12px; cursor: pointer; }
.s4-move:hover:not(:disabled) { border-color: var(--ink); color: var(--ink); }
.s4-move:disabled { opacity: 0.3; cursor: not-allowed; }

.s4-star-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.s4-star-field { display: flex; flex-direction: column; gap: 4px; }
.s4-star-label { display: flex; align-items: baseline; gap: 8px; font-size: 12px; font-weight: 600; color: var(--ink); font-family: var(--font-mono); }
.s4-star-label em { font-style: normal; font-weight: 400; font-size: 10px; color: var(--gray-light); }
.s4-star-input {
  width: 100%; padding: 10px 12px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--bg); color: var(--ink); font-family: var(--font-body); font-size: 13px;
  outline: none; resize: vertical; line-height: 1.6;
}
.s4-star-input:focus { border-color: var(--accent); }

.s4-retry {
  padding: 8px 18px; border: 1px solid var(--line); border-radius: 999px; background: transparent;
  color: var(--muted); font-size: 13px; cursor: pointer;
}
.s4-retry:hover:not(:disabled) { border-color: var(--ink); color: var(--ink); }
.s4-empty { color: var(--gray-light); font-size: 14px; text-align: center; padding: 24px; }
</style>
