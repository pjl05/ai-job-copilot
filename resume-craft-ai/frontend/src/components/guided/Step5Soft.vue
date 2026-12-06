<script setup lang="ts">
/**
 * Step5Soft —— 软性信息
 * --------------------------------------------------------------
 * 填：性格 / 职业愿景 / 不感兴趣方向 / 技能标签（多选 chip 输入）。
 * 自我评价「可选 AI 生成」→ POST /self-eval。
 * 存 state.soft = {personality, vision, dislikedRoles, skills[], selfEval}。
 */
import { ref, watch } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'

const store = useGuidedResumeStore()

interface SoftDraft {
  personality: string
  vision: string
  dislikedRoles: string
  skills: string[]
  selfEval: string
}
function emptySoft(): SoftDraft {
  return { personality: '', vision: '', dislikedRoles: '', skills: [], selfEval: '' }
}

const draft = ref<SoftDraft>({ ...emptySoft(), ...store.soft })
const skillInput = ref('')
const evalError = ref('')

// 同步：后端 self-eval 生成后更新 store.soft.selfEval
watch(() => store.soft, (s) => {
  draft.value.selfEval = s.selfEval || draft.value.selfEval
}, { deep: true })

let timer: ReturnType<typeof setTimeout> | null = null
function flushLocal() {
  if (store.session) {
    store.session.state_json = { ...store.state, soft: { ...draft.value } }
  }
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    store.scheduleSave({ soft: { ...draft.value } })
  }, 500)
}

function addSkill() {
  const v = skillInput.value.trim()
  if (!v) return
  if (draft.value.skills.includes(v)) return
  draft.value.skills.push(v)
  skillInput.value = ''
  flushLocal()
}
function removeSkill(i: number) {
  draft.value.skills.splice(i, 1)
  flushLocal()
}
function onSkillEnter(e: KeyboardEvent) {
  e.preventDefault()
  addSkill()
}

async function runSelfEval() {
  evalError.value = ''
  // 先保存当前 soft
  await store.flushSave({ soft: { ...draft.value } })
  try {
    const text = await store.generateSelfEval()
    draft.value.selfEval = text
  } catch (e: any) {
    evalError.value = e?.response?.data?.detail || '自我评价生成失败，可手动填写'
  }
}
</script>

<template>
  <div class="s5">
    <header class="s5-head">
      <h2 class="s5-title">软性信息</h2>
      <p class="s5-desc">补充你的性格、职业愿景与技能标签，让简历更有温度。</p>
    </header>

    <div class="s5-form">
      <label class="s5-field">
        <span class="s5-label">性格特点</span>
        <textarea v-model="draft.personality" class="s5-input" rows="2" placeholder="如：沉稳细致、善于沟通、自驱力强" @input="flushLocal"></textarea>
      </label>

      <label class="s5-field">
        <span class="s5-label">职业愿景</span>
        <textarea v-model="draft.vision" class="s5-input" rows="2" placeholder="如：希望在 3 年内成长为能独立负责模块的后端工程师" @input="flushLocal"></textarea>
      </label>

      <label class="s5-field">
        <span class="s5-label">不感兴趣的方向</span>
        <input v-model="draft.dislikedRoles" class="s5-input" type="text" placeholder="如：纯销售岗、频繁出差" @input="flushLocal">
      </label>

      <div class="s5-field">
        <span class="s5-label">技能标签</span>
        <div class="s5-skills-box">
          <span v-for="(s, i) in draft.skills" :key="i" class="s5-skill-chip">
            {{ s }}
            <button type="button" class="s5-skill-x" @click="removeSkill(i)">×</button>
          </span>
          <input
            v-model="skillInput"
            class="s5-skill-input"
            type="text"
            placeholder="输入技能回车添加"
            @keydown.enter="onSkillEnter"
          >
        </div>
      </div>

      <div class="s5-field">
        <div class="s5-eval-head">
          <span class="s5-label">自我评价</span>
          <button class="s5-eval-btn" type="button" :disabled="store.selfEvalLoading" @click="runSelfEval">
            {{ store.selfEvalLoading ? '生成中…' : (draft.selfEval ? '重新生成' : 'AI 生成') }}
          </button>
        </div>
        <textarea v-model="draft.selfEval" class="s5-input" rows="4" placeholder="一段真诚的自我评价，或点上方让 AI 生成" @input="flushLocal"></textarea>
        <p v-if="evalError" class="s5-err">{{ evalError }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.s5-head { margin-bottom: 20px; }
.s5-title { font-family: var(--font-serif-cn); font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s5-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s5-form { display: flex; flex-direction: column; gap: 16px; }
.s5-field { display: flex; flex-direction: column; gap: 6px; }
.s5-label { font-size: 12px; font-weight: 600; color: var(--ink); font-family: var(--font-mono); letter-spacing: 0.08em; }
.s5-input {
  width: 100%; padding: 10px 12px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--bg); color: var(--ink); font-family: var(--font-body); font-size: 14px;
  outline: none; resize: vertical; line-height: 1.6;
}
.s5-input:focus { border-color: var(--accent); }

.s5-skills-box {
  display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
  padding: 8px; border: 1px solid var(--line); border-radius: 4px; background: var(--bg);
  min-height: 44px;
}
.s5-skills-box:focus-within { border-color: var(--accent); }
.s5-skill-chip {
  display: inline-flex; align-items: center; gap: 4px; padding: 4px 8px;
  border-radius: 999px; background: var(--accent-soft); color: var(--accent); font-size: 12px;
}
.s5-skill-x { background: none; border: none; color: var(--accent); cursor: pointer; font-size: 14px; padding: 0; line-height: 1; }
.s5-skill-input {
  flex: 1; min-width: 120px; border: none; outline: none; background: transparent;
  font-family: var(--font-body); font-size: 14px; color: var(--ink); padding: 4px;
}

.s5-eval-head { display: flex; align-items: center; justify-content: space-between; }
.s5-eval-btn {
  padding: 6px 14px; border: 1px solid var(--accent); border-radius: 999px; background: transparent;
  color: var(--accent); font-size: 12px; cursor: pointer; transition: all 0.2s ease;
}
.s5-eval-btn:hover:not(:disabled) { background: var(--accent); color: #fff; }
.s5-eval-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.s5-err { color: var(--accent); font-size: 12px; margin: 4px 0 0; }
</style>
