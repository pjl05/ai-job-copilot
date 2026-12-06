<script setup lang="ts">
/**
 * Step3Experience —— 经历补充
 * --------------------------------------------------------------
 * 结构化逐条填（类型/时间/公司·项目/角色/职责/成果）。
 * 2 个兜底按钮：
 *   ① 帮我包装校园经历 → POST /experiences/analyze（自由文本 → 结构化）
 *   ② 我没有经历需生成 → POST /experiences/generate（生成 2 段项目）
 * 经历存 state.experiences，变更防抖落库。
 */
import { computed, ref } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'
import type { ExperienceItem } from '../../stores/guidedResume'

const store = useGuidedResumeStore()

// 本地编辑副本（与 store.experiences 双向同步）
const items = ref<ExperienceItem[]>([])

// 为前端临时条目生成稳定 id。手动新增的段若没有 id，会让 Step4 的
// `starMap[e.id]` 用同一 key 互相覆盖，导致两段不同经历显示同一份 STAR。
// 这里使用 local_<random> 前缀，确保即使多次重排也不冲突；后续如果后端
// 替换为正式 exp_xxxxxx 即可。
function newLocalId(): string {
  return 'local_' + Math.random().toString(36).slice(2, 10)
}

function syncFromStore() {
  const raw = store.experiences.length ? store.experiences : [emptyExp()]
  items.value = JSON.parse(JSON.stringify(raw))
  // 兜底：后端如返回空 id 的条目（极少见，主要防御历史脏数据），补一个 id
  const seen = new Set<string>()
  for (const e of items.value) {
    if (!e.id || seen.has(e.id)) e.id = newLocalId()
    seen.add(e.id)
  }
}
function emptyExp(): ExperienceItem {
  return { id: newLocalId(), type: 'project', time: '', org: '', role: '', duty: '', result: '', star: null }
}

// 初始化
syncFromStore()

// 注意：不要 watch store.experiences 后用 store 内容覆盖本地 items，
// 否则每次输入框 @input → flushLocal → 同步到 store.session.state_json
// → store.experiences computed 重算 → 触发 watch → syncFromStore 用
// 深拷贝重建 items.value，Vue 重新绑定 v-model 会让 input 的光标位置丢失
// （表现为按删除键无反应、看起来"删不掉"）。
// 本地 items 是用户编辑期间唯一来源；只有 analyze / generate / remove
// / move 等结构性变更才需要同步。

// —— 编辑操作 ——
function addItem() {
  items.value.push(emptyExp())
  flushLocal()
}
function removeItem(i: number) {
  items.value.splice(i, 1)
  flushLocal()
}
function moveItem(i: number, dir: -1 | 1) {
  const j = i + dir
  if (j < 0 || j >= items.value.length) return
  ;[items.value[i], items.value[j]] = [items.value[j], items.value[i]]
  flushLocal()
}

// 本地变更 → 防抖落库 + 同步 session state（让 stepValid 立即生效）
let timer: ReturnType<typeof setTimeout> | null = null
function flushLocal() {
  // 落库前再次保证每条都有 id，避免空 id 被带进 store 后再到 Step4 翻车
  const seen = new Set<string>()
  for (const e of items.value) {
    if (!e.id || seen.has(e.id)) e.id = newLocalId()
    seen.add(e.id)
  }
  // 立即同步本地 session state
  if (store.session) {
    store.session.state_json = { ...store.state, experiences: items.value }
  }
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    store.scheduleSave({ experiences: JSON.parse(JSON.stringify(items.value)) })
  }, 500)
}

// —— 兜底① 包装校园经历 ——
const showAnalyze = ref(false)
const rawText = ref('')
const analyzeError = ref('')

async function runAnalyze() {
  if (!rawText.value.trim()) return
  analyzeError.value = ''
  try {
    await store.analyzeExperience(rawText.value)
    rawText.value = ''
    showAnalyze.value = false
    // store 写回了 session.state_json.experiences，本地 items 也要同步过来，
    // 否则 UI 列表不会刷新（看起来「没反应」）。
    syncFromStore()
  } catch (e: any) {
    analyzeError.value = e?.response?.data?.detail || '包装失败，请稍后重试'
  }
}

// —— 兜底② 生成经历 ——
const generateError = ref('')
async function runGenerate() {
  generateError.value = ''
  try {
    await store.generateExperience()
    // 关键：store 把新 experiences 写进 state_json，但本地 items 不会自动同步
    // （避免 watch 引起光标丢失的设计）。这里显式拉回，UI 才会刷新。
    syncFromStore()
  } catch (e: any) {
    generateError.value = e?.response?.data?.detail || '生成失败，请稍后重试'
  }
}

const hasItems = computed(() => items.value.some((e) => e.org || e.duty))
</script>

<template>
  <div class="s3">
    <header class="s3-head">
      <h2 class="s3-title">补充你的实践经历</h2>
      <p class="s3-desc">填写实习、项目或校园经历。没有思路？用下面的 AI 兜底帮你快速生成。</p>
    </header>

    <!-- 兜底按钮 -->
    <div class="s3-fallbacks">
      <button class="s3-fb" type="button" @click="showAnalyze = !showAnalyze">
        <span class="s3-fb-ix">①</span>
        <span class="s3-fb-text">帮我包装校园经历</span>
      </button>
      <button class="s3-fb" type="button" :disabled="store.generateExpLoading" @click="runGenerate">
        <span class="s3-fb-ix">②</span>
        <span class="s3-fb-text">{{ store.generateExpLoading ? '生成中…' : '我没有经历，需生成' }}</span>
      </button>
    </div>

    <!-- 兜底① 文本输入 -->
    <section v-if="showAnalyze" class="s3-analyze">
      <textarea v-model="rawText" class="s3-textarea" rows="4" placeholder="把你的校园经历粗略描述一下，如：参加了数学建模竞赛，负责数据处理…"></textarea>
      <div class="s3-analyze-actions">
        <button v-if="store.analyzeLoading" class="s3-run" disabled>分析中…</button>
        <button v-else class="s3-run" type="button" :disabled="!rawText.trim()" @click="runAnalyze">结构化</button>
        <button class="s3-cancel" type="button" @click="showAnalyze = false">取消</button>
      </div>
      <p v-if="analyzeError" class="s3-err">{{ analyzeError }}</p>
    </section>

    <p v-if="generateError" class="s3-err">{{ generateError }}</p>

    <!-- 经历列表 -->
    <div class="s3-list">
      <div v-for="(exp, i) in items" :key="i" class="s3-item">
        <div class="s3-item-head">
          <span class="s3-item-ix">经历 {{ i + 1 }}</span>
          <div class="s3-item-tools">
            <button class="s3-move" type="button" :disabled="i === 0" @click="moveItem(i, -1)">↑</button>
            <button class="s3-move" type="button" :disabled="i === items.length - 1" @click="moveItem(i, 1)">↓</button>
            <button v-if="items.length > 1" class="s3-del" type="button" @click="removeItem(i)">删除</button>
          </div>
        </div>
        <div class="s3-row">
          <label class="s3-field">
            <span>类型</span>
            <select v-model="exp.type" class="s3-input" @change="flushLocal">
              <option value="intern">实习</option>
              <option value="project">项目</option>
            </select>
          </label>
          <label class="s3-field">
            <span>时间</span>
            <input v-model="exp.time" class="s3-input" type="text" placeholder="2024.06-2024.09" @input="flushLocal">
          </label>
        </div>
        <div class="s3-row">
          <label class="s3-field">
            <span>公司 / 项目</span>
            <input v-model="exp.org" class="s3-input" type="text" @input="flushLocal">
          </label>
          <label class="s3-field">
            <span>角色</span>
            <input v-model="exp.role" class="s3-input" type="text" @input="flushLocal">
          </label>
        </div>
        <label class="s3-field">
          <span>职责（做了什么）</span>
          <textarea v-model="exp.duty" class="s3-input" rows="2" @input="flushLocal"></textarea>
        </label>
        <label class="s3-field">
          <span>成果 / 收获</span>
          <textarea v-model="exp.result" class="s3-input" rows="2" @input="flushLocal"></textarea>
        </label>
      </div>
    </div>

    <button class="s3-add" type="button" @click="addItem">+ 新增一段经历</button>

    <p v-if="!hasItems && !store.analyzeLoading && !store.generateExpLoading" class="s3-hint">
      还没有任何经历，填写上方表单或使用 AI 兜底生成。
    </p>
  </div>
</template>

<style scoped>
.s3-head { margin-bottom: 20px; }
.s3-title { font-family: var(--font-serif-cn); font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s3-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s3-fallbacks { display: flex; gap: 10px; margin-bottom: 16px; flex-wrap: wrap; }
.s3-fb {
  display: flex; align-items: center; gap: 8px; padding: 10px 16px;
  border: 1px solid var(--ink); border-radius: 999px; background: var(--paper);
  color: var(--ink); font-size: 13px; cursor: pointer; transition: all 0.2s ease;
}
.s3-fb:hover:not(:disabled) { background: var(--ink); color: var(--bg); }
.s3-fb:disabled { opacity: 0.5; cursor: not-allowed; }
.s3-fb-ix { font-family: var(--font-display); font-weight: 600; color: var(--accent); }
.s3-fb:hover:not(:disabled) .s3-fb-ix { color: var(--bg); }

.s3-analyze {
  background: var(--paper); border: 1px solid var(--line-soft); border-radius: var(--r-md);
  padding: 14px; margin-bottom: 16px;
}
.s3-textarea {
  width: 100%; padding: 10px 12px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--bg); color: var(--ink); font-family: var(--font-body); font-size: 14px;
  outline: none; resize: vertical; line-height: 1.6;
}
.s3-textarea:focus { border-color: var(--accent); }
.s3-analyze-actions { display: flex; gap: 8px; margin-top: 10px; }
.s3-run {
  padding: 8px 18px; border: none; border-radius: 999px; background: var(--accent);
  color: #fff; font-size: 13px; cursor: pointer;
}
.s3-run:disabled { opacity: 0.5; cursor: not-allowed; }
.s3-cancel {
  padding: 8px 18px; border: 1px solid var(--line); border-radius: 999px; background: transparent;
  color: var(--muted); font-size: 13px; cursor: pointer;
}

.s3-err { color: var(--accent); font-size: 13px; margin: 8px 0; }

.s3-list { display: flex; flex-direction: column; gap: 12px; margin-bottom: 12px; }
.s3-item {
  background: var(--paper); border: 1px solid var(--line-soft); border-radius: var(--r-md);
  padding: 16px;
}
.s3-item-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.s3-item-ix { font-family: var(--font-mono); font-size: 12px; font-weight: 700; color: var(--accent); letter-spacing: 0.1em; }
.s3-item-tools { display: flex; gap: 6px; }
.s3-move, .s3-del {
  padding: 4px 10px; border: 1px solid var(--line); border-radius: 4px; background: transparent;
  color: var(--muted); font-size: 12px; cursor: pointer;
}
.s3-move:hover:not(:disabled) { border-color: var(--ink); color: var(--ink); }
.s3-move:disabled { opacity: 0.3; cursor: not-allowed; }
.s3-del:hover { border-color: var(--accent); color: var(--accent); }

.s3-row { display: flex; gap: 12px; margin-bottom: 10px; }
.s3-field { display: flex; flex-direction: column; gap: 4px; flex: 1; margin-bottom: 10px; }
.s3-field > span { font-size: 11px; color: var(--muted); font-family: var(--font-mono); letter-spacing: 0.08em; }
.s3-input {
  width: 100%; padding: 10px 12px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--bg); color: var(--ink); font-family: var(--font-body); font-size: 14px; outline: none;
}
.s3-input:focus { border-color: var(--accent); }
textarea.s3-input { resize: vertical; }

.s3-add {
  padding: 10px 20px; border: 1px dashed var(--ink); border-radius: 999px; background: transparent;
  color: var(--ink); font-size: 13px; cursor: pointer; transition: all 0.2s ease;
}
.s3-add:hover { background: var(--ink); color: var(--bg); border-style: solid; }

.s3-hint { color: var(--gray-light); font-size: 13px; margin-top: 12px; text-align: center; }
</style>
