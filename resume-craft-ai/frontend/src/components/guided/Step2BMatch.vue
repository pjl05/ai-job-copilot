<script setup lang="ts">
/**
 * Step2BMatch —— AI 匹配
 * --------------------------------------------------------------
 * 顶部展示 Step2A 已填意愿（可点回 2A 改）。
 * 进入即调 /directions/match；可在「不知道」分支额外输入课程触发再次匹配。
 * 每张推荐卡片展示 match_score + aligned_with_wish；用户点击「加入」→ selected。
 */
import { computed, onMounted, ref } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'

const store = useGuidedResumeStore()
const emit = defineEmits<{ next: []; back: [] }>()

const flipped = ref<Set<number>>(new Set())
const coursesText = ref<string>(store.directions.wish_courses_text || '')
const matching = computed(() => store.directionLoading)
const options = computed(() => store.directions.options || [])
const portrait = computed(() => store.directions.portrait)
const wishes = computed(() => store.directions.wishes || [])
const selected = computed(() => store.directions.selected || [])

const wishEmptyBranch = computed(
  () => (wishes.value.length === 0) && (coursesText.value.trim() === ''),
)

onMounted(async () => {
  // 若后端还没有 portrait，说明还没调过 /match → 进入即调
  if (!portrait.value || options.value.length === 0) {
    await doMatch()
  }
})

async function doMatch() {
  // 课程为空：传 wishes（wishEmpty 由后端判定）
  const body = {
    wishes: wishes.value,
    courses_text: coursesText.value,
  }
  await store.matchDirections(body)
  // 同步本地 coursesText（后端可能 trim 了）
  coursesText.value = store.directions.wish_courses_text || ''
}

async function onCoursesBlur() {
  await store.saveWishCourses(coursesText.value)
}

function toggleFlip(i: number) {
  const s = new Set(flipped.value)
  s.has(i) ? s.delete(i) : s.add(i)
  flipped.value = s
}

function isSelected(name: string): boolean {
  return selected.value.some((s) => s.name === name)
}

function add(name: string) {
  if (isSelected(name)) return
  store.addSelected(name, 'ai_pick')
}
function remove(name: string) {
  store.removeSelected(name)
}

function next() {
  // selected >= 1 才允许进 C；Step2B 本身只保证有 options 不保证有 selected。
  // 这里不强校验，让用户在 2C 看到结果再确认；进入 C 由 C 组件强制至少 1。
  emit('next')
}
</script>

<template>
  <div class="s2b">
    <header class="s2b-head">
      <h2>AI 匹配方向</h2>
      <p>基于你的意愿和课程，给你匹配 5-8 个方向。点「加入」把它纳入候选。</p>
    </header>

    <!-- 顶部：已填意愿 + 课程输入 -->
    <section class="s2b-anchor">
      <div class="s2b-anchor-left">
        <span class="mono-tag mono-tag-accent">你的意愿</span>
        <div v-if="wishes.length > 0" class="s2b-wishes">
          <span v-for="w in wishes" :key="w" class="s2b-chip small">{{ w }}</span>
        </div>
        <p v-else class="s2b-hint">（你尚未填写意愿，下方输入课程也能反推方向）</p>
        <button type="button" class="s2b-link" @click="emit('back')">← 修改意愿</button>
      </div>
      <div class="s2b-anchor-right">
        <label class="mono-tag">主修课程（可选）</label>
        <textarea v-model="coursesText" rows="3"
                  placeholder="如：数据结构、计算机网络、操作系统、机器学习…"
                  @blur="onCoursesBlur"></textarea>
      </div>
    </section>

    <!-- 个人画像 -->
    <section v-if="matching" class="s2b-loading">
      <span class="s2b-spinner"></span> 正在匹配方向…
    </section>
    <section v-else-if="portrait" class="s2b-portrait">
      <span class="mono-tag mono-tag-accent">个人画像</span>
      <p>{{ portrait }}</p>
    </section>

    <!-- AI 推荐卡片 -->
    <section v-if="!matching && options.length > 0" class="s2b-cards">
      <article v-for="(opt, i) in options" :key="opt.name + i"
               class="s2b-card"
               :class="{ flipped: flipped.has(i), selected: isSelected(opt.name) }">
        <div class="s2b-card-inner">
          <!-- 正面 -->
          <div class="s2b-face s2b-front">
            <div class="s2b-card-head">
              <h3>{{ opt.name }}</h3>
              <span v-if="opt.match_score != null"
                    class="s2b-score"
                    :class="{ high: opt.match_score >= 75, mid: opt.match_score >= 50 && opt.match_score < 75 }">
                匹配度 {{ opt.match_score }}
              </span>
            </div>
            <p class="s2b-why">{{ opt.why }}</p>
            <p v-if="opt.aligned_with_wish && opt.aligned_with_wish.length > 0"
               class="s2b-aligned">
              <b>与你的意愿对齐：</b>{{ opt.aligned_with_wish.join('、') }}
            </p>
            <p v-else-if="!wishEmptyBranch" class="s2b-aligned dim">
              与你的意愿无直接对齐，供参考
            </p>
            <div class="s2b-actions">
              <button type="button" class="s2b-flip" @click="toggleFlip(i)">查看详情 →</button>
              <button v-if="!isSelected(opt.name)" type="button" class="s2b-add"
                      :disabled="selected.length >= 3"
                      @click="add(opt.name)">+ 加入</button>
              <button v-else type="button" class="s2b-added" @click="remove(opt.name)">已加入 ✓</button>
            </div>
          </div>
          <!-- 反面 -->
          <div class="s2b-face s2b-back">
            <h4 class="s2b-name-sm">{{ opt.name }}</h4>
            <p><b>市场说明：</b>{{ opt.notes }}</p>
            <p><b>核心技能：</b>{{ opt.required_skills }}</p>
            <button type="button" class="s2b-flip" @click="toggleFlip(i)">← 返回</button>
          </div>
        </div>
      </article>
    </section>

    <div class="s2b-nav">
      <button type="button" class="s2b-rematch" :disabled="matching" @click="doMatch">
        {{ matching ? '匹配中…' : '↻ 换一组' }}
      </button>
      <button type="button" class="s2b-next"
              :disabled="selected.length === 0"
              @click="next">
        下一步：确认方向 ({{ selected.length }}/3) →
      </button>
    </div>
  </div>
</template>

<style scoped>
.s2b { display: flex; flex-direction: column; gap: 14px; }
.s2b-head h2 {
  font-family: var(--font-serif-cn); font-size: 22px; font-weight: 600;
  color: var(--ink); margin: 0 0 6px;
}
.s2b-head p { font-size: 13px; color: var(--muted); margin: 0; line-height: 1.55; }

.s2b-anchor {
  display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
  padding: 12px 16px; border: 1px solid var(--line-soft);
  border-radius: var(--r-md); background: var(--paper);
}
.s2b-anchor-left { display: flex; flex-direction: column; gap: 6px; }
.s2b-wishes { display: flex; flex-wrap: wrap; gap: 6px; }
.s2b-chip.small {
  padding: 4px 10px; border: 1px solid var(--accent); border-radius: 999px;
  background: var(--accent-soft); color: var(--accent);
  font-size: 12px; font-weight: 500;
}
.s2b-hint { font-size: 12px; color: var(--muted); margin: 0; }
.s2b-link {
  align-self: flex-start; background: transparent; border: none;
  color: var(--accent); font-size: 12px; cursor: pointer; padding: 0;
  font-family: var(--font-body);
}
.s2b-anchor-right { display: flex; flex-direction: column; gap: 6px; }
.s2b-anchor-right textarea {
  width: 100%; padding: 8px 12px; border: 1px solid var(--line);
  border-radius: 8px; background: var(--bg); color: var(--ink);
  font-size: 13px; font-family: var(--font-body); outline: none; resize: vertical;
}
.s2b-anchor-right textarea:focus { border-color: var(--accent); }

.s2b-loading {
  display: flex; align-items: center; gap: 10px; padding: 24px;
  justify-content: center; color: var(--muted); font-size: 14px;
}
.s2b-spinner {
  width: 18px; height: 18px; border: 2px solid var(--line);
  border-top-color: var(--accent); border-radius: 50%;
  animation: s2b-spin 0.8s linear infinite;
}
@keyframes s2b-spin { to { transform: rotate(360deg); } }

.s2b-portrait {
  background: var(--paper); border: 1px solid var(--line-soft);
  border-left: 3px solid var(--accent); border-radius: var(--r-md);
  padding: 10px 16px;
}
.s2b-portrait p { font-size: 13px; line-height: 1.7; color: var(--ink-soft); margin: 6px 0 0; }

.s2b-cards { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.s2b-card { perspective: 1000px; height: 200px; cursor: pointer; }
.s2b-card-inner {
  position: relative; width: 100%; height: 100%;
  transition: transform 0.5s cubic-bezier(0.2, 0.7, 0.2, 1);
  transform-style: preserve-3d;
}
.s2b-card.flipped .s2b-card-inner { transform: rotateY(180deg); }
.s2b-face {
  position: absolute; inset: 0; backface-visibility: hidden;
  border: 1px solid var(--line); border-radius: var(--r-md);
  padding: 14px; background: var(--paper);
  display: flex; flex-direction: column; gap: 6px;
  transition: border-color 0.2s ease, box-shadow 0.2s ease;
}
.s2b-card.selected .s2b-face { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(230, 74, 31, 0.15); }
.s2b-back { transform: rotateY(180deg); overflow-y: auto; }
.s2b-back p { font-size: 12px; color: var(--ink-soft); line-height: 1.5; margin: 0 0 6px; }
.s2b-back p b { color: var(--muted); font-weight: 600; }

.s2b-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.s2b-card-head h3 {
  font-family: var(--font-serif-cn); font-size: 17px; font-weight: 600;
  color: var(--ink); margin: 0;
}
.s2b-score {
  font-size: 11px; padding: 3px 8px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--muted); background: var(--bg);
}
.s2b-score.high { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }
.s2b-score.mid { color: #b07a00; border-color: #b07a00; background: #fff7e6; }

.s2b-why { font-size: 12.5px; color: var(--ink-soft); line-height: 1.55; margin: 0; }
.s2b-aligned { font-size: 12px; color: var(--accent); margin: 0; }
.s2b-aligned.dim { color: var(--muted); }
.s2b-aligned b { color: var(--muted); font-weight: 600; }

.s2b-actions {
  margin-top: auto; display: flex; align-items: center;
  justify-content: space-between; gap: 8px;
}
.s2b-flip {
  background: transparent; border: none; color: var(--accent);
  font-size: 12px; cursor: pointer; padding: 0; font-family: var(--font-body);
}
.s2b-flip:hover { text-decoration: underline; }
.s2b-add {
  padding: 5px 12px; border: 1px solid var(--accent); border-radius: 999px;
  background: var(--accent); color: #fff; font-size: 12px; cursor: pointer;
  font-family: var(--font-body);
}
.s2b-add:disabled { opacity: 0.4; cursor: not-allowed; }
.s2b-added {
  padding: 5px 12px; border: 1px solid var(--accent); border-radius: 999px;
  background: var(--accent-soft); color: var(--accent); font-size: 12px;
  cursor: pointer; font-family: var(--font-body);
}

.s2b-nav {
  display: flex; justify-content: space-between; align-items: center;
  border-top: 1px dashed var(--line-soft); padding-top: 12px;
}
.s2b-rematch {
  background: transparent; border: 1px solid var(--line); color: var(--ink-soft);
  padding: 8px 16px; border-radius: 999px; font-size: 13px; cursor: pointer;
  font-family: var(--font-body);
}
.s2b-rematch:disabled { opacity: 0.4; cursor: not-allowed; }
.s2b-next {
  padding: 10px 22px; border: 1px solid var(--ink); border-radius: 999px;
  background: var(--ink); color: var(--bg); font-size: 14px; cursor: pointer;
  font-family: var(--font-body);
}
.s2b-next:disabled { opacity: 0.4; cursor: not-allowed; }

@media (max-width: 720px) {
  .s2b-anchor { grid-template-columns: 1fr; }
  .s2b-cards { grid-template-columns: 1fr; }
}
</style>