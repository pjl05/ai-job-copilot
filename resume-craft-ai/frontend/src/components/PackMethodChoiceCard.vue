<script setup lang="ts">
/**
 * PackMethodChoiceCard — 岗位网申包生成方式选择卡片
 *
 * 面试指南 DONE 后插入（kind=PACK_METHOD_CHOICE），由用户点选方式A/B：
 *   - 方式A：上传岗位网申界面截图（支持多张），系统 OCR + LLM 识别后
 *     生成 pack，缺失字段在 PackSupplementCard 卡片补充
 *   - 方式B：保留原自动生成逻辑（主库快照 + 适配简历 LLM 抽取）
 *
 * 状态：
 *   - methodChoiceCard.visible=true 且 chosen=null：可点选（默认态）
 *   - chosen='auto' / 'screenshots'：已选择，卡片置灰
 *   - 方式A 选中：内嵌 ScreenshotUploader，上传完毕后 emit('choose-screenshots', keys)
 *   - 方式B 选中：直接 emit('choose-auto')
 *
 * 交互通过 emit 上抛，由 MatchingPanel 调 store action：
 *   - choose-auto → startAutoGeneratePack
 *   - choose-screenshots → startFromScreenshotsPack（传 screenshot_keys）
 */
import { computed, ref } from 'vue'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import ScreenshotUploader from './ScreenshotUploader.vue'

const props = defineProps<{
  /** jm id（用于调 store action）。 */
  jmId: string
}>()

const emit = defineEmits<{
  /** 方式B 自动生成。 */
  'choose-auto': []
  /** 方式A 上传截图识别（携带 OSS keys）。 */
  'choose-screenshots': [keys: string[]]
}>()

const chatStore = useJobMatchingChatStore()

/** 本卡片状态（直接读 store 单数）。 */
const cardState = computed(() => chatStore.methodChoiceCard)
const visible = computed(() => cardState.value.visible)
const chosen = computed(() => cardState.value.chosen)

/** 方式A 选中后展示 ScreenshotUploader；上传完毕后触发 choose-screenshots。 */
const showUploader = ref(false)

/** 是否禁用整个卡片（流式中或已选择）。 */
const disabled = computed(
  () => chatStore.phaseStreaming || !!chosen.value,
)

function chooseAuto() {
  if (disabled.value) return
  emit('choose-auto')
}

function chooseScreenshots() {
  if (disabled.value) return
  showUploader.value = true
}

/** ScreenshotUploader 上传完毕回调。 */
function onUploaded(keys: string[]) {
  if (!keys.length) {
    showUploader.value = false
    return
  }
  emit('choose-screenshots', keys)
}

/** ScreenshotUploader 取消回调。 */
function onCancelUpload() {
  showUploader.value = false
}
</script>

<template>
  <div class="pmcc" :class="{ 'pmcc--disabled': disabled, 'pmcc--chosen': !!chosen }">
    <!-- 头部 -->
    <div class="pmcc-head">
      <span class="pmcc-icon">📦</span>
      <span class="pmcc-title">岗位网申包 · 选择生成方式</span>
    </div>

    <!-- 说明 -->
    <p class="pmcc-desc">
      面试指南已生成。请选择本次岗位网申包的生成方式：
    </p>

    <!-- 默认：两按钮选择 -->
    <div v-if="!showUploader && !chosen" class="pmcc-choices">
      <button
        class="pmcc-choice"
        :disabled="disabled"
        @click="chooseScreenshots"
      >
        <div class="pmcc-choice-icon">🖼️</div>
        <div class="pmcc-choice-body">
          <div class="pmcc-choice-title">上传网申截图识别</div>
          <div class="pmcc-choice-sub">
            上传岗位网申填写界面截图（支持多张），系统 OCR 识别字段后生成网申包，缺失信息可补充
          </div>
        </div>
        <div class="pmcc-choice-arrow">›</div>
      </button>

      <button
        class="pmcc-choice"
        :disabled="disabled"
        @click="chooseAuto"
      >
        <div class="pmcc-choice-icon">✨</div>
        <div class="pmcc-choice-body">
          <div class="pmcc-choice-title">自动生成</div>
          <div class="pmcc-choice-sub">
            基于主库个人源信息 + 适配简历 LLM 抽取经历与自我评价，自动合并生成
          </div>
        </div>
        <div class="pmcc-choice-arrow">›</div>
      </button>
    </div>

    <!-- 方式A：截图上传区域 -->
    <div v-else-if="showUploader && chosen !== 'screenshots'" class="pmcc-uploader-wrap">
      <ScreenshotUploader @uploaded="onUploaded" @cancel="onCancelUpload" />
    </div>

    <!-- 已选择：置灰 + 文案 -->
    <div v-else class="pmcc-chosen">
      <span v-if="chosen === 'auto'" class="pmcc-chosen-tag pmcc-chosen-tag--auto">
        已选择：自动生成
      </span>
      <span v-else-if="chosen === 'screenshots'" class="pmcc-chosen-tag pmcc-chosen-tag--scr">
        已选择：上传截图识别
      </span>
    </div>
  </div>
</template>

<style scoped>
.pmcc {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--gray-faint);
  border-radius: 12px;
  background: var(--paper);
  border-left: 3px solid var(--accent);
}
.pmcc--disabled {
  opacity: 0.6;
}
.pmcc--chosen {
  border-left-color: #0e7c66;
  background: rgba(14, 124, 102, 0.04);
}

.pmcc-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.pmcc-icon {
  font-size: 14px;
}
.pmcc-title {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.03em;
}

.pmcc-desc {
  font-size: 12px;
  color: var(--ink-light);
  margin: 0;
  line-height: 1.6;
}

.pmcc-choices {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pmcc-choice {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 12px 14px;
  border: 1px solid var(--gray-faint);
  border-radius: 10px;
  background: var(--paper);
  cursor: pointer;
  text-align: left;
  transition: all 0.18s ease;
  font-family: inherit;
}
.pmcc-choice:hover:not(:disabled) {
  border-color: var(--accent);
  background: rgba(var(--accent-rgb, 64 121 140), 0.04);
  transform: translateY(-1px);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.04);
}
.pmcc-choice:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.pmcc-choice-icon {
  font-size: 20px;
  flex-shrink: 0;
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(var(--accent-rgb, 64 121 140), 0.08);
  border-radius: 8px;
}

.pmcc-choice-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.pmcc-choice-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}
.pmcc-choice-sub {
  font-size: 11px;
  color: var(--ink-light);
  line-height: 1.5;
}

.pmcc-choice-arrow {
  font-size: 20px;
  color: var(--ink-light);
  flex-shrink: 0;
}

.pmcc-uploader-wrap {
  margin-top: 4px;
}

.pmcc-chosen {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 8px 0;
}
.pmcc-chosen-tag {
  font-size: 12px;
  color: var(--ink-light);
  padding: 4px 10px;
  border-radius: 6px;
  background: rgba(0, 0, 0, 0.04);
}
.pmcc-chosen-tag--auto {
  background: rgba(14, 124, 102, 0.08);
  color: #0e7c66;
}
.pmcc-chosen-tag--scr {
  background: rgba(180, 100, 30, 0.08);
  color: #b4641e;
}
</style>
