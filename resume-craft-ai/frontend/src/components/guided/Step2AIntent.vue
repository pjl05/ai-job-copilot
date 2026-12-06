<script setup lang="ts">
/**
 * Step2AIntent —— 你的意愿（先于 AI 走）
 * --------------------------------------------------------------
 * 标签云 + 自由输入；选择结果作为 Step2B 调 /directions/match 的关键入参。
 * 「不知道想做什么」按钮：清空 wishes 切到 Step2B，由用户填课程反推。
 */
import { computed, ref } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'

const store = useGuidedResumeStore()
const emit = defineEmits<{ next: [] }>()

const PRESET_TAGS = [
  '后端开发', '前端开发', '算法', '数据', '产品',
  '设计', '运营', '市场', '销售', '职能',
  '游戏', '金融',
]

const wishes = computed<string[]>({
  get: () => store.directions.wishes || [],
  set: () => {}, // 实际写入走 toggle/addCustom/remove
})

const customInput = ref('')

async function toggleTag(t: string) {
  const cur = store.directions.wishes || []
  const next = cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t]
  await store.saveWishes(next)
}
async function addCustom() {
  const v = customInput.value.trim()
  if (!v) return
  const cur = store.directions.wishes || []
  if (cur.includes(v) || cur.length >= 8) return
  await store.saveWishes([...cur, v])
  customInput.value = ''
}
async function removeWish(w: string) {
  const cur = store.directions.wishes || []
  await store.saveWishes(cur.filter((x) => x !== w))
}

async function next() {
  // 即便意愿为空也允许跳到 Step2B（走「不知道」分支）
  emit('next')
}

async function skipToUnknown() {
  await store.saveWishes([])
  await store.saveWishCourses('')
  emit('next')
}
</script>

<template>
  <div class="s2a">
    <header>
      <h2>你倾向什么方向？</h2>
      <p>先说说你心里的想法，AI 再帮你补全。即使不知道也 OK，下一步可以填课程反推。</p>
    </header>

    <!-- 标签云 -->
    <div class="s2a-tags">
      <button v-for="t in PRESET_TAGS" :key="t" type="button"
              :class="{ on: (wishes || []).includes(t) }"
              @click="toggleTag(t)">{{ t }}</button>
    </div>

    <!-- 自定义 -->
    <div class="s2a-custom">
      <span class="mono-tag">没合适的？自定义</span>
      <div class="s2a-custom-row">
        <input v-model="customInput" type="text"
               placeholder="如：嵌入式 + IoT、汽车电子"
               maxlength="20"
               @keyup.enter="addCustom">
        <button type="button" :disabled="!customInput.trim()" @click="addCustom">添加</button>
      </div>
    </div>

    <!-- 已选 -->
    <div v-if="(wishes || []).length > 0" class="s2a-chosen">
      <span class="mono-tag mono-tag-accent">你的意愿</span>
      <div class="s2a-chips">
        <span v-for="w in wishes" :key="w" class="s2a-chip">
          {{ w }}
          <button type="button" :aria-label="`移除 ${w}`" @click="removeWish(w)">×</button>
        </span>
      </div>
    </div>

    <div class="s2a-actions">
      <button type="button" class="s2a-skip" @click="skipToUnknown">
        我不知道想做什么 →
      </button>
      <button type="button" class="s2a-next" @click="next">
        下一步：AI 匹配 →
      </button>
    </div>
  </div>
</template>

<style scoped>
.s2a { display: flex; flex-direction: column; gap: 18px; }
.s2a h2 {
  font-family: var(--font-serif-cn); font-size: 22px; font-weight: 600;
  color: var(--ink); margin: 0 0 6px;
}
.s2a p { font-size: 13px; color: var(--muted); margin: 0; line-height: 1.55; }

.s2a-tags {
  display: flex; flex-wrap: wrap; gap: 8px;
}
.s2a-tags button {
  padding: 8px 16px; border: 1px solid var(--line); border-radius: 999px;
  background: var(--paper); cursor: pointer; font-size: 13px;
  color: var(--ink-soft); transition: all 0.2s ease;
  font-family: var(--font-body);
}
.s2a-tags button:hover { border-color: var(--accent); color: var(--accent); }
.s2a-tags button.on {
  background: var(--ink); border-color: var(--ink); color: var(--bg);
}

.s2a-custom-row { display: flex; gap: 8px; margin-top: 8px; }
.s2a-custom-row input {
  flex: 1; padding: 10px 14px; border: 1px solid var(--line);
  border-radius: 999px; background: var(--bg); color: var(--ink);
  font-size: 14px; outline: none;
}
.s2a-custom-row input:focus { border-color: var(--accent); }
.s2a-custom-row button {
  padding: 10px 18px; border: 1px solid var(--ink); border-radius: 999px;
  background: var(--ink); color: var(--bg); font-size: 13px; cursor: pointer;
}
.s2a-custom-row button:disabled { opacity: 0.4; cursor: not-allowed; }

.s2a-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.s2a-chip {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 8px 6px 14px; border: 1px solid var(--accent); border-radius: 999px;
  background: var(--accent-soft); color: var(--accent);
  font-size: 13px; font-weight: 500;
}
.s2a-chip button {
  display: inline-flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; padding: 0; border: none; border-radius: 50%;
  background: transparent; color: var(--accent); cursor: pointer;
  font-size: 14px; line-height: 1;
}
.s2a-chip button:hover { background: var(--accent); color: #fff; }

.s2a-actions {
  display: flex; justify-content: space-between; gap: 12px;
  padding-top: 8px; border-top: 1px dashed var(--line-soft);
}
.s2a-skip {
  background: transparent; border: none; color: var(--muted);
  font-size: 13px; cursor: pointer; font-family: var(--font-body);
}
.s2a-skip:hover { color: var(--accent); text-decoration: underline; }
.s2a-next {
  padding: 10px 22px; border: 1px solid var(--ink); border-radius: 999px;
  background: var(--ink); color: var(--bg); font-size: 14px; cursor: pointer;
  font-family: var(--font-body);
}
</style>