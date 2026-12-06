<script setup lang="ts">
/**
 * Step2CConfirm —— 确认方向（终态）
 * --------------------------------------------------------------
 * 合并展示：意愿自动入选（source=wish）+ AI 推荐中用户点过加入的（source=ai_pick）。
 * 用户可手动增/删/排序；最多 3 个。
 * 点「完成」把最终 selected 落库（confirmSelected）。
 */
import { computed, onMounted } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'
import type { SelectedDirection } from '../../stores/guidedResume'

const store = useGuidedResumeStore()
const emit = defineEmits<{ back: [] }>()

const selected = computed<SelectedDirection[]>(() => store.directions.selected || [])
const wishes = computed<string[]>(() => store.directions.wishes || [])
const options = computed(() => store.directions.options || [])

// Step2C 进入时：若 wishes 中有项没在 selected 里，自动补进去（不超 3）
onMounted(async () => {
  const sel = selected.value
  if (sel.length >= 3) return
  for (const w of wishes.value) {
    if (sel.length >= 3) break
    if (sel.some((s) => s.name === w)) continue
    store.addSelected(w, 'wish')
  }
})

function addFromOptions(name: string) {
  store.addSelected(name, 'ai_pick')
}
function move(name: string, dir: -1 | 1) {
  store.moveSelected(name, dir)
}
function remove(name: string) {
  store.removeSelected(name)
}

// 仅展示「未入选的 AI 推荐」，方便用户一键补
const remainingOptions = computed(() => {
  const selNames = new Set(selected.value.map((s) => s.name))
  return options.value
    .filter((o) => !selNames.has(o.name))
    .sort((a, b) => (b.match_score ?? 0) - (a.match_score ?? 0))
})
</script>

<template>
  <div class="s2c">
    <header>
      <h2>确认你的方向</h2>
      <p>最终 1–3 个方向，Step3–8 会围绕这些写简历。</p>
    </header>

    <!-- 已选 -->
    <section class="s2c-selected">
      <span class="mono-tag mono-tag-accent">已选 {{ selected.length }}/3</span>
      <ul v-if="selected.length > 0" class="s2c-list">
        <li v-for="(d, i) in selected" :key="d.name" class="s2c-item"
            :class="{ 's2c-wish': d.source === 'wish' }">
          <span class="s2c-index">{{ i + 1 }}</span>
          <span class="s2c-name">{{ d.name }}</span>
          <span class="s2c-src" :class="d.source">
            {{ d.source === 'wish' ? '我的意愿' : 'AI 推荐' }}
          </span>
          <span class="s2c-ops">
            <button type="button" :disabled="i === 0" @click="move(d.name, -1)">↑</button>
            <button type="button" :disabled="i === selected.length - 1" @click="move(d.name, 1)">↓</button>
            <button type="button" :aria-label="`移除 ${d.name}`" @click="remove(d.name)">×</button>
          </span>
        </li>
      </ul>
      <p v-else class="s2c-empty">
        你还没有选择任何方向。
        <button type="button" class="s2c-link" @click="emit('back')">← 回到 AI 推荐</button>
      </p>
    </section>

    <!-- 未选的 AI 推荐（补选区） -->
    <section v-if="remainingOptions.length > 0 && selected.length < 3" class="s2c-pool">
      <span class="mono-tag">未选 AI 推荐（按匹配度）</span>
      <div class="s2c-pool-row">
        <button v-for="o in remainingOptions" :key="o.name" type="button"
                class="s2c-pool-item"
                @click="addFromOptions(o.name)">
          <span>{{ o.name }}</span>
          <span v-if="o.match_score != null" class="s2c-pool-score">{{ o.match_score }}</span>
        </button>
      </div>
    </section>

    <div class="s2c-nav">
      <button type="button" class="s2c-back" @click="emit('back')">← 上一步</button>
      <span class="s2c-count">最终 {{ selected.length }}/3</span>
    </div>
  </div>
</template>

<style scoped>
.s2c { display: flex; flex-direction: column; gap: 14px; }
.s2c h2 {
  font-family: var(--font-serif-cn); font-size: 22px; font-weight: 600;
  color: var(--ink); margin: 0 0 6px;
}
.s2c p { font-size: 13px; color: var(--muted); margin: 0; line-height: 1.55; }

.s2c-list { list-style: none; padding: 0; margin: 8px 0 0; display: flex; flex-direction: column; gap: 8px; }
.s2c-item {
  display: grid; grid-template-columns: 28px 1fr auto auto; gap: 10px;
  align-items: center; padding: 10px 14px;
  border: 1px solid var(--line); border-radius: var(--r-md); background: var(--paper);
}
.s2c-item.s2c-wish { border-color: var(--accent); background: var(--accent-soft); }
.s2c-index {
  width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center;
  background: var(--ink); color: var(--bg); border-radius: 50%; font-size: 12px;
}
.s2c-name { font-size: 14px; color: var(--ink); font-weight: 500; }
.s2c-src {
  font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--line);
  color: var(--muted);
}
.s2c-src.wish { color: var(--accent); border-color: var(--accent); }
.s2c-ops { display: flex; gap: 4px; }
.s2c-ops button {
  width: 24px; height: 24px; border: 1px solid var(--line); background: var(--bg);
  border-radius: 50%; cursor: pointer; font-size: 12px; color: var(--ink-soft);
  display: inline-flex; align-items: center; justify-content: center;
}
.s2c-ops button:disabled { opacity: 0.3; cursor: not-allowed; }
.s2c-ops button:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

.s2c-empty {
  padding: 12px; border: 1px dashed var(--line); border-radius: var(--r-md);
  display: flex; align-items: center; gap: 12px;
}
.s2c-link {
  background: transparent; border: none; color: var(--accent);
  cursor: pointer; font-size: 13px; font-family: var(--font-body);
}
.s2c-link:hover { text-decoration: underline; }

.s2c-pool { padding-top: 4px; }
.s2c-pool-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.s2c-pool-item {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 5px 12px; border: 1px solid var(--line); border-radius: 999px;
  background: var(--paper); font-size: 12px; cursor: pointer;
  color: var(--ink-soft); font-family: var(--font-body);
}
.s2c-pool-item:hover { border-color: var(--accent); color: var(--accent); }
.s2c-pool-score {
  font-size: 10px; padding: 1px 6px; border-radius: 999px;
  background: var(--bg); color: var(--muted);
}

.s2c-nav {
  display: flex; justify-content: space-between; align-items: center;
  border-top: 1px dashed var(--line-soft); padding-top: 12px;
}
.s2c-back {
  background: transparent; border: 1px solid var(--line); color: var(--ink-soft);
  padding: 8px 16px; border-radius: 999px; font-size: 13px; cursor: pointer;
  font-family: var(--font-body);
}
.s2c-count { font-size: 12px; color: var(--muted); }
</style>