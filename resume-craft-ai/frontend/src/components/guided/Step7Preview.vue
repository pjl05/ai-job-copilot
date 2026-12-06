<script setup lang="ts">
/**
 * Step7Preview —— 预览微调
 * --------------------------------------------------------------
 * 轻量 HTML 结构预览（即时编辑）：调模块顺序、微调任意字段措辞。
 * 不做真实 docx 渲染（Step8 才渲染），仅给用户直观感受与最后调整机会。
 *
 * 存 state.preview = {moduleOrder[], fieldEdits{}}。
 * moduleOrder：category 列表，决定 Step8 docx 模块顺序。
 * fieldEdits：{模块key: 用户改后的正文}，Step8 LLM 整合时作为参考。
 */
import { computed, ref, watch } from 'vue'
import { useGuidedResumeStore, MODULE_CATALOG } from '../../stores/guidedResume'
import { useUserProfileSourceStore } from '../../stores/userProfileSource'

const guidedStore = useGuidedResumeStore()
const profileStore = useUserProfileSourceStore()

// —— 模块顺序 ——
const order = ref<string[]>(guidedStore.preview.moduleOrder.length
  ? [...guidedStore.preview.moduleOrder]
  : MODULE_CATALOG.map((m) => m.key),
)
const edits = ref<Record<string, string>>({ ...guidedStore.preview.fieldEdits })

// —— 各模块默认内容（从已收集数据拼装） ——
function defaultContent(key: string): string {
  if (edits.value[key] !== undefined) return edits.value[key]
  const sel = guidedStore.directions.selected || []
  const selNames = sel.map((s) => (typeof s === 'string' ? s : s.name)).filter(Boolean)
  if (key === 'intention')
    return selNames.length ? `求职意向：${selNames.join(' / ')}相关岗位` : ''
  if (key === 'education') {
    return profileStore.source.education
      .map((e) => `${e.school} · ${e.degree} · ${e.major}　${e.start}-${e.end}${e.gpa ? '　GPA:' + e.gpa : ''}${e.major_courses ? '\n主修课程：' + e.major_courses : ''}`)
      .join('\n')
  }
  if (key === 'experience') {
    return guidedStore.experiences
      .filter((e) => e.type === 'intern')
      .map((e) => `${e.org} | ${e.role} | ${e.time}\n${e.duty}${e.result ? '\n成果：' + e.result : ''}`)
      .join('\n\n')
  }
  if (key === 'project') {
    return guidedStore.experiences
      .filter((e) => e.type === 'project')
      .map((e) => `${e.org} | ${e.role} | ${e.time}\n${e.duty}${e.result ? '\n成果：' + e.result : ''}`)
      .join('\n\n')
  }
  if (key === 'skill') return guidedStore.soft.skills.join('、')
  if (key === 'award') return profileStore.source.awards_text || ''
  if (key === 'summary') return guidedStore.soft.selfEval || ''
  return ''
}

const orderedModules = computed(() =>
  order.value.map((key) => MODULE_CATALOG.find((m) => m.key === key)).filter(Boolean),
)

function moveModule(i: number, dir: -1 | 1) {
  const j = i + dir
  if (j < 0 || j >= order.value.length) return
  ;[order.value[i], order.value[j]] = [order.value[j], order.value[i]]
  flushLocal()
}

function onEdit(key: string, value: string) {
  edits.value[key] = value
  flushLocal()
}

let timer: ReturnType<typeof setTimeout> | null = null
function flushLocal() {
  const previewState = { moduleOrder: [...order.value], fieldEdits: { ...edits.value } }
  if (guidedStore.session) {
    guidedStore.session.state_json = { ...guidedStore.state, preview: previewState }
  }
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    guidedStore.scheduleSave({ preview: previewState })
  }, 500)
}
</script>

<template>
  <div class="s7">
    <header class="s7-head">
      <h2 class="s7-title">预览与微调</h2>
      <p class="s7-desc">这是简历的结构预览。可调整模块顺序、修改任意文案，最终生成时 AI 会统一润色。</p>
    </header>

    <div class="s7-modules">
      <div v-for="(mod, i) in orderedModules" :key="mod!.key" class="s7-module">
        <div class="s7-module-head">
          <span class="s7-module-ix">{{ String(i + 1).padStart(2, '0') }}</span>
          <span class="s7-module-label">{{ mod!.label }}</span>
          <div class="s7-module-tools">
            <button class="s7-move" type="button" :disabled="i === 0" @click="moveModule(i, -1)">↑</button>
            <button class="s7-move" type="button" :disabled="i === order.length - 1" @click="moveModule(i, 1)">↓</button>
          </div>
        </div>
        <textarea
          class="s7-module-content"
          :value="defaultContent(mod!.key)"
          rows="3"
          :placeholder="`（暂无${mod!.label}内容，可直接输入）`"
          @input="(e: any) => onEdit(mod!.key, e.target.value)"
        ></textarea>
      </div>
    </div>

    <p class="s7-tip">提示：顺序调整与文案修改会保存，最终生成时 AI 以此为基础整合润色。</p>
  </div>
</template>

<style scoped>
.s7-head { margin-bottom: 20px; }
.s7-title { font-family: var(--font-serif-cn); font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s7-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s7-modules { display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px; }
.s7-module { background: var(--paper); border: 1px solid var(--line-soft); border-radius: var(--r-md); padding: 14px; }
.s7-module-head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.s7-module-ix { font-family: var(--font-mono); font-size: 11px; font-weight: 700; color: var(--accent); letter-spacing: 0.1em; }
.s7-module-label { font-family: var(--font-serif-cn); font-size: 15px; font-weight: 600; color: var(--ink); flex: 1; }
.s7-module-tools { display: flex; gap: 4px; }
.s7-move { padding: 4px 8px; border: 1px solid var(--line); border-radius: 4px; background: transparent; color: var(--muted); font-size: 12px; cursor: pointer; }
.s7-move:hover:not(:disabled) { border-color: var(--ink); color: var(--ink); }
.s7-move:disabled { opacity: 0.3; cursor: not-allowed; }
.s7-module-content {
  width: 100%; padding: 10px 12px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--bg); color: var(--ink); font-family: var(--font-body); font-size: 13px;
  outline: none; resize: vertical; line-height: 1.7; white-space: pre-wrap;
}
.s7-module-content:focus { border-color: var(--accent); }
.s7-tip { font-size: 12px; color: var(--gray-light); line-height: 1.6; margin: 0; }
</style>
