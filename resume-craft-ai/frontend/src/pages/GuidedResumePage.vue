<script setup lang="ts">
/**
 * GuidedResumePage —— 从 0 生成简历（8 步表单式向导）
 * --------------------------------------------------------------
 * 全屏布局：左 50% 背景图透出区（按步切换 guidstep/stepN.png），
 *          右 50% 工作区面板（#F2EDE3，承载表单）。
 *
 * - 进入即 loadSession()：断点续作按 current_node 恢复；已锁定则跳简历预览。
 * - 顶部 8 段进度条：可点回已完成步骤，不可跳过未完成步骤。
 * - 每步变更防抖 500ms 落库；切步 / 退出立即落库。
 * - 一次性生成：Step8 生成后锁定，入口对已完成用户关闭。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useGuidedResumeStore } from '../stores/guidedResume'
import { useUserProfileSourceStore } from '../stores/userProfileSource'
import { toast } from '../utils/toast'
import step1Bg from '../assets/docs/guidstep/step1.png'
import step2Bg from '../assets/docs/guidstep/step2.png'
import step3Bg from '../assets/docs/guidstep/step3.png'
import step4Bg from '../assets/docs/guidstep/step4.png'
import step5Bg from '../assets/docs/guidstep/step5.png'
import step6Bg from '../assets/docs/guidstep/step6.png'
import step7Bg from '../assets/docs/guidstep/step7.png'
import step8Bg from '../assets/docs/guidstep/step8.png'
import Step1Confirm from '../components/guided/Step1Confirm.vue'
import Step2Direction from '../components/guided/Step2Direction.vue'
import Step3Experience from '../components/guided/Step3Experience.vue'
import Step4Star from '../components/guided/Step4Star.vue'
import Step5Soft from '../components/guided/Step5Soft.vue'
import Step6Photo from '../components/guided/Step6Photo.vue'
import Step7Preview from '../components/guided/Step7Preview.vue'
import Step8Done from '../components/guided/Step8Done.vue'

const router = useRouter()
const store = useGuidedResumeStore()
const profileStore = useUserProfileSourceStore()

const exiting = ref(false)

// —— 步骤元信息（进度条） ——
interface StepMeta {
  ix: string
  title: string
  subtitle: string
}
const STEP_META: StepMeta[] = [
  { ix: '01', title: '基础信息', subtitle: '确认你的个人画像' },
  { ix: '02', title: '画像与方向', subtitle: 'AI 分析投递方向' },
  { ix: '03', title: '经历补充', subtitle: '梳理你的实践经历' },
  { ix: '04', title: 'STAR 结构化', subtitle: '提炼亮点与成果' },
  { ix: '05', title: '软性信息', subtitle: '性格 · 愿景 · 技能' },
  { ix: '06', title: '证件照', subtitle: '上传一张证件照' },
  { ix: '07', title: '预览微调', subtitle: '调整模块与措辞' },
  { ix: '08', title: '生成与导出', subtitle: '一键生成简历' },
]

const currentStep = computed(() => store.currentStep)

// —— 左侧背景图（按步切换） ——
const STEP_BGS = [step1Bg, step2Bg, step3Bg, step4Bg, step5Bg, step6Bg, step7Bg, step8Bg]
const stepBg = computed(() => STEP_BGS[currentStep.value - 1])

// —— 各步校验（决定「下一步」是否可点） ——
const stepValid = computed<boolean>(() => {
  const s = currentStep.value
  if (s === 1) return true // 基础信息已在 onboarding 必填
  // Step2：v2 下 selected 为 [{name, source}]；至少 1 个才可进 Step3
  if (s === 2) return (store.directions.selected || []).length >= 1
  if (s === 3) return store.experiences.length >= 1
  if (s === 4) {
    const exps = store.experiences
    if (exps.length === 0) return false
    return exps.every((e) => e.star && (e.star.s || e.star.a))
  }
  if (s === 5) return true // 软性信息为增项，不阻断
  if (s === 6) return !!store.photo.url // 证件照必传
  if (s === 7) return true // 预览微调不阻断
  return true
})

const isLastStep = computed(() => currentStep.value === 8)

// —— 进度条可点回 ——
function canClickStep(step: number): boolean {
  if (store.hasGenerated) return false
  // 只能点回已到达的步骤，不可前跳未完成
  return step <= store.maxReachedStep
}
function onStepClick(step: number) {
  if (!canClickStep(step)) return
  store.goToStep(step)
}

// —— 导航 ——
async function next() {
  if (!stepValid.value || store.hasGenerated) return
  if (isLastStep.value) return // Step8 的生成由组件内部触发
  await store.flushSave()
  store.goToStep(currentStep.value + 1)
}
async function prev() {
  if (currentStep.value <= 1) return
  await store.flushSave()
  store.goToStep(currentStep.value - 1)
}

// —— 暂存退出 ——
async function exitSave() {
  if (store.hasGenerated) {
    router.replace('/wall')
    return
  }
  exiting.value = true
  try {
    await store.flushSave()
  } finally {
    exiting.value = false
    router.replace('/wall')
  }
}

// —— Step8 生成完成回调 ——
function onGenerated(resumeId: string) {
  // 跳转到简历专区并选中刚生成的简历
  router.replace({
    path: '/workspace/resume',
    query: { resumeId },
  })
}

// —— 重新生成：重置会话回第 1 步（旧简历保留在简历库） ——
async function onRegenerate() {
  if (!window.confirm('重新生成将清空当前所有进度并从第一步开始，已生成的简历会保留在简历库。确认继续？')) return
  try {
    await store.resetSession()
  } catch (e) {
    console.error('[guided] resetSession failed:', e)
    const err = e as { response?: { data?: { message?: string } } }
    toast.error(err.response?.data?.message || '重置失败，请稍后重试')
  }
}

// —— 挂载：加载会话（断点续作；已生成则停留结果页，可「重新生成」） ——
onMounted(async () => {
  // Step1 需要 profile 数据，确保已加载
  if (!profileStore.loaded) {
    try {
      await profileStore.fetchSource()
    } catch {
      // 忽略，Step1 内部会兜底
    }
  }
  try {
    await store.loadSession()
  } catch (e) {
    console.error('[guided] loadSession failed:', e)
    return
  }
  // 已生成 → 不再强制跳走，停留在 Step8 结果页，
  // 用户可选择「重新生成」（重置回 Step1）或「返回信息墙」。
})
</script>

<template>
  <div class="gr-page" :data-step="currentStep" :style="{ backgroundImage: `url(${stepBg})` }">
    <!-- 左 50% 背景图透出区（透明占位，让页面背景图显示） -->
    <div class="gr-ill-spacer" aria-hidden="true"></div>

    <!-- 右 50% 工作区 -->
    <section class="gr-workspace">
      <!-- 顶部进度条 + 退出 -->
      <header class="gr-topbar">
        <div class="gr-progress" role="tablist" aria-label="步骤进度">
          <button
            v-for="i in 8"
            :key="i"
            type="button"
            class="gr-seg"
            :class="{
              active: i === currentStep,
              done: i < currentStep,
              reachable: canClickStep(i),
            }"
            :aria-selected="i === currentStep"
            :disabled="!canClickStep(i)"
            @click="onStepClick(i)"
          >
            <span class="gr-seg-ix">{{ String(i).padStart(2, '0') }}</span>
            <span class="gr-seg-label">{{ STEP_META[i - 1].title }}</span>
          </button>
        </div>
        <div class="gr-top-actions">
          <button
            v-if="store.hasGenerated"
            class="gr-regen"
            type="button"
            :disabled="store.resetting"
            @click="onRegenerate"
          >
            {{ store.resetting ? '重置中…' : '↻ 重新生成' }}
          </button>
          <button
            class="gr-exit"
            type="button"
            :disabled="exiting"
            @click="exitSave"
          >
            {{ exiting ? '暂存中…' : (store.hasGenerated ? '返回信息墙' : '暂存退出') }}
          </button>
        </div>
      </header>

      <!-- 步骤内容 -->
      <div class="gr-content">
        <Step1Confirm v-if="currentStep === 1" />
        <Step2Direction v-else-if="currentStep === 2" />
        <Step3Experience v-else-if="currentStep === 3" />
        <Step4Star v-else-if="currentStep === 4" />
        <Step5Soft v-else-if="currentStep === 5" />
        <Step6Photo v-else-if="currentStep === 6" />
        <Step7Preview v-else-if="currentStep === 7" />
        <Step8Done v-else-if="currentStep === 8" @generated="onGenerated" />
      </div>

      <!-- 底部导航 -->
      <footer v-if="!store.hasGenerated" class="gr-nav">
        <button
          class="gr-nav-btn gr-nav-prev"
          type="button"
          :disabled="currentStep <= 1"
          @click="prev"
        >
          ← 上一步
        </button>
        <span v-if="store.saving" class="gr-saving-tag mono-tag">暂存中…</span>
        <button
          v-if="!isLastStep"
          class="gr-nav-btn gr-nav-next"
          type="button"
          :disabled="!stepValid"
          @click="next"
        >
          下一步 →
        </button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.gr-page {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background-color: #f2ede3;
  background-size: cover;
  background-position: center;
  background-repeat: no-repeat;
}

/* —— 左 50% 背景图透出区（透明占位，固定一屏不随内容撑开） —— */
.gr-ill-spacer {
  flex: 0 0 50%;
  height: 100%;
  overflow: hidden;
}

/* —— 右 50% 工作区（固定一屏，内容超出在 .gr-content 内部滚动） —— */
.gr-workspace {
  flex: 0 0 50%;
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  overflow: hidden;
  background: #f2ede3;
}

.gr-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 32px;
  border-bottom: 1px solid var(--line-soft);
  background: rgba(255, 255, 255, 0.4);
}

/* —— 进度条 8 段 —— */
.gr-progress {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1;
  min-width: 0;
}
.gr-seg {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 6px 8px;
  border: none;
  background: transparent;
  cursor: default;
  border-radius: 6px;
  transition: background 0.2s ease;
  min-width: 0;
  flex: 1;
  text-align: left;
}
.gr-seg.reachable {
  cursor: pointer;
}
.gr-seg.reachable:hover {
  background: rgba(230, 74, 31, 0.08);
}
.gr-seg-ix {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: var(--gray-light);
}
.gr-seg-label {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
.gr-seg.done .gr-seg-ix { color: var(--teal); }
.gr-seg.done .gr-seg-label { color: var(--ink-soft); }
.gr-seg.active .gr-seg-ix { color: var(--accent); }
.gr-seg.active .gr-seg-label { color: var(--ink); font-weight: 600; }
.gr-seg.active {
  background: rgba(230, 74, 31, 0.06);
}

/* —— 退出按钮 —— */
.gr-exit {
  flex-shrink: 0;
  padding: 8px 16px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: transparent;
  color: var(--muted);
  font-family: var(--font-body);
  font-size: 12px;
  cursor: pointer;
  transition: all 0.2s ease;
}
.gr-exit:hover:not(:disabled) {
  border-color: var(--ink);
  color: var(--ink);
}
.gr-exit:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* —— 顶部操作组（重新生成 + 退出/返回） —— */
.gr-top-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}
.gr-regen {
  padding: 8px 16px;
  border: none;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
}
.gr-regen:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(230, 74, 31, 0.3);
}
.gr-regen:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* —— 内容区（flex:1 + min-height:0 使其独占剩余空间并内部滚动，不撑开整页） —— */
.gr-content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 28px 40px 20px;
  scrollbar-width: thin;
  scrollbar-color: var(--line) transparent;
}
.gr-content::-webkit-scrollbar { width: 6px; }
.gr-content::-webkit-scrollbar-thumb { background: var(--line); border-radius: 3px; }
.gr-content::-webkit-scrollbar-track { background: transparent; }

/* —— 底部导航 —— */
.gr-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 40px 20px;
  border-top: 1px solid var(--line-soft);
  background: rgba(255, 255, 255, 0.4);
}
.gr-nav-btn {
  padding: 12px 24px;
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s ease;
  border: 1px solid var(--ink);
}
.gr-nav-prev {
  background: transparent;
  color: var(--ink);
}
.gr-nav-prev:hover:not(:disabled) {
  background: var(--ink);
  color: var(--bg);
}
.gr-nav-next {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.gr-nav-next:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
  transform: translateY(-1px);
}
.gr-nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  transform: none;
}
.gr-saving-tag {
  color: var(--muted);
}

/* —— 响应式：窄屏堆叠 —— */
@media (max-width: 960px) {
  .gr-page { flex-direction: column; }
  .gr-ill-spacer {
    flex: 0 0 auto;
    height: 150px;
    min-height: 0;
  }
  .gr-workspace {
    height: auto;
    flex: 1 1 auto;
  }
  .gr-content { padding: 20px; }
  .gr-nav { padding: 12px 20px 16px; }
  .gr-seg-label { display: none; }
  .gr-topbar { padding: 10px 16px; }
}
</style>
