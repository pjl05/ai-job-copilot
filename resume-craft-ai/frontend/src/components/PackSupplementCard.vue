<script setup lang="ts">
/**
 * PackSupplementCard — 方式A 网申包补充表单卡片
 *
 * PACK_SUPPLEMENT_CARD 消息（关联 application_pack_id）渲染：
 *   - pending：OCR + LLM 识别中（spinner + 文案）
 *   - ready：识别完成待补充
 *     - 主库 6 类（basic/education/awards/socials/experience/self_evaluation）
 *       只读预览（已从主库 + 适配简历自动填充，不让用户填）
 *     - 截图识别字段 extra_fields：可编辑，value 为空的高亮提示用户补充
 *   - done：已生成（与 APP_PACK_CARD done 同构，引导到投递专区）
 *   - failed：生成失败（错误提示 + 重试）
 *
 * mount 时若 store.supplementCards 缺数据（reload 场景），fetch
 * /application-packs/{id} 补全 pack_json + missing_fields。
 *
 * 用户点「确认生成」→ emit('submit', packJson) → 父组件调
 * store.submitPackSupplement（PATCH /supplement）。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useJobMatchingChatStore } from '@/stores/jobMatchingChat'
import axios from 'axios'

interface BasicBlock {
  name?: string
  gender?: string
  phone?: string
  email?: string
  birth?: string
  location?: string
  hometown?: string
  nationality?: string
  hukou?: string
  politics?: string
  [k: string]: string | undefined
}

interface EducationItem {
  school?: string
  degree?: string
  major?: string
  major_courses?: string
  start?: string
  end?: string
  gpa?: string
}

interface SocialItem {
  platform?: string
  account?: string
  url?: string
}

interface ExperienceItem {
  type?: string
  company?: string
  title?: string
  start?: string
  end?: string
  desc?: string
}

interface ExtraField {
  label: string
  value: string
}

interface PackJson {
  basic: BasicBlock
  education: EducationItem[]
  awards: string
  socials: SocialItem[]
  experience: ExperienceItem[]
  self_evaluation: string
  extra_fields: ExtraField[]
}

const props = defineProps<{
  packId: string
}>()

const emit = defineEmits<{
  /** 用户补充完表单后确认生成（携带完整 packJson）。 */
  submit: [packJson: PackJson]
  /** 失败重试。 */
  retry: []
}>()

const router = useRouter()
const chatStore = useJobMatchingChatStore()

/** BASIC_FIELDS 与 backend _BASIC_FIELD_KEYS 对齐。 */
const BASIC_FIELDS: { key: string; label: string }[] = [
  { key: 'name', label: '姓名' },
  { key: 'gender', label: '性别' },
  { key: 'phone', label: '手机' },
  { key: 'email', label: '邮箱' },
  { key: 'birth', label: '出生日期' },
  { key: 'location', label: '所在地点' },
  { key: 'hometown', label: '家乡' },
  { key: 'nationality', label: '国籍' },
  { key: 'hukou', label: '户口' },
  { key: 'politics', label: '政治面貌' },
]

/** 跳转到个人知识库填写主库。 */
function goKnowledgeBase() {
  router.push('/workspace/info-wall')
}

/** 本地兜底状态（reload 场景 store 缺数据时从 /application-packs/{id} 拉）。 */
const localStatus = ref<'pending' | 'ready' | 'done' | 'failed'>('ready')
const localMissing = ref<string[]>([])
const localError = ref('')
const localLabel = ref('')

const cardState = computed(() => chatStore.supplementCards[props.packId])
const status = computed(() => cardState.value?.status ?? localStatus.value)
const versionLabel = computed(
  () => cardState.value?.version_label || localLabel.value,
)
const errorMsg = computed(() => cardState.value?.error || localError.value)
const missingFields = computed(
  () => cardState.value?.missing_fields ?? localMissing.value,
)
const submitting = computed(() => cardState.value?.submitting ?? false)

/** pack_json 本地副本（编辑用，初始值来自 store 或 fetch）。 */
const pack = ref<PackJson>(emptyPackJson())

function emptyPackJson(): PackJson {
  return {
    basic: {},
    education: [],
    awards: '',
    socials: [],
    experience: [],
    self_evaluation: '',
    extra_fields: [],
  }
}

/** 标记某 basic 字段是否在 missing_fields 里（缺失高亮）。 */
function isMissing(fieldPath: string): boolean {
  return missingFields.value.includes(fieldPath)
}

/** 基本信息 6 类里是否有非空字段（用于控制只读预览是否展示）。 */
const hasBasicFilled = computed(() =>
  BASIC_FIELDS.some((f) => pack.value.basic?.[f.key]),
)

/** 主库 6 类已填充的非空字段数（用于折叠标题展示）。 */
const mainFilledCount = computed(() => {
  let n = 0
  // basic 字段
  for (const f of BASIC_FIELDS) {
    if (pack.value.basic?.[f.key]) n += 1
  }
  // education/socials/experience 列表项数
  n += pack.value.education?.length || 0
  n += pack.value.socials?.length || 0
  n += pack.value.experience?.length || 0
  // awards/self_evaluation 非空文本
  if (pack.value.awards) n += 1
  if (pack.value.self_evaluation) n += 1
  return n
})

/** 主库是否完全为空（用于显示引导：让用户先去填主库）。
 *  6 类（basic/education/awards/socials/experience/self_evaluation）全空且
 *  截图也未识别到任何 extra_fields 时，认为无可用数据。 */
const mainIsCompletelyEmpty = computed(
  () =>
    mainFilledCount.value === 0 &&
    (pack.value.extra_fields?.length || 0) === 0,
)

/** mount 时若 store 缺数据，fetch pack 详情补全 + 同步本地 pack 副本。
 *  注意：'pending' 态（OCR/LLM 识别中）跳过 fetch —— 此时后端 pack_json
 *  尚为空，提前 fetch 会把空数据写入 pack.value，导致 supplement_ready
 *  触发后 status='ready' 但 pack.value 仍空，误显示「未发现可填充的网申信息」。
 *  pending → ready 的状态切换由下方 watch 触发 fetchPack 补全 pack_json。 */
onMounted(async () => {
  const storeCard = chatStore.supplementCards[props.packId]
  if (storeCard?.status === 'ready' || storeCard?.status === 'done') {
    // store 已有 ready/done 态但 pack_json 不在 store（store 不缓存 pack_json），
    // 需 fetch /application-packs/{id} 拉取 pack_json
    await fetchPack()
  } else if (!storeCard) {
    // 完全无 store 状态（reload 场景），拉详情推断
    await fetchPack()
  }
  // 'pending' 态：等待 status → 'ready' 切换（由 watch 处理）
})

async function fetchPack() {
  try {
    const { data } = await axios.get(`/api/v1/application-packs/${props.packId}`)
    if (data?.version_label) localLabel.value = data.version_label
    if (data?.error_message) localError.value = data.error_message
    if (data?.status) {
      const st = data.status
      const mapped =
        st === 'PENDING_FILLING'
          ? 'ready'
          : st === 'DONE'
            ? 'done'
            : st === 'FAILED'
              ? 'failed'
              : st === 'GENERATING'
                ? 'pending'
                : 'ready'
      localStatus.value = mapped
      // 同步 store 状态：reload 后 store 仅凭消息文本可能误判
      // （PACK_SUPPLEMENT_CARD 消息内容不会更新；用户确认后是新增
      // APP_PACK_CARD 消息而非修改原文），以免「确认生成」按钮残留在
      // DONE 态卡片上。
      const storeCard = chatStore.supplementCards[props.packId]
      if (storeCard && storeCard.status !== mapped) {
        chatStore.supplementCards = {
          ...chatStore.supplementCards,
          [props.packId]: { ...storeCard, status: mapped },
        }
      }
    }
    // 加载 pack_json 到本地副本（编辑用）
    if (data?.pack) {
      pack.value = {
        basic: { ...(data.pack.basic || {}) },
        education: data.pack.education || [],
        awards: data.pack.awards || '',
        socials: data.pack.socials || [],
        experience: data.pack.experience || [],
        self_evaluation: data.pack.self_evaluation || '',
        extra_fields: (data.pack.extra_fields || []).map(
          (e: ExtraField) => ({ ...e }),
        ),
      }
    }
  } catch {
    // 静默：fetch 失败时卡片继续用 store 状态渲染
  }
}

/** 状态切换时按需 fetch pack_json：
 *  - pending → ready：supplement_ready 事件触发，后端 pack_json 已落库，
 *    需 fetch 补全 pack.value（否则 mainIsCompletelyEmpty 误判为 true，
 *    显示「未发现可填充的网申信息」误报）
 *  - ready → done：用户确认生成后，重新 fetch 拿到最终 pack_json */
watch(status, async (s) => {
  if (s === 'ready' || s === 'done') await fetchPack()
})

function addExtraField() {
  pack.value.extra_fields.push({ label: '', value: '' })
}
function removeExtraField(idx: number) {
  pack.value.extra_fields.splice(idx, 1)
}

function onSubmit() {
  if (submitting.value || status.value !== 'ready') return
  // 构造完整 packJson 提交（前端已合并 OCR + 主库 + 用户补充）
  emit('submit', pack.value)
}

function goDelivery() {
  router.push({ path: '/workspace/delivery', query: { tab: 'appack' } })
}

function onRetry() {
  emit('retry')
}

const expTypeLabel: Record<string, string> = {
  work: '工作经历',
  project: '项目经历',
  intern: '实习经历',
  other: '其他经历',
}
</script>

<template>
  <div
    class="psc"
    :class="{
      'psc--pending': status === 'pending',
      'psc--ready': status === 'ready',
      'psc--done': status === 'done',
      'psc--failed': status === 'failed',
    }"
  >
    <!-- 头部 -->
    <div class="psc-head">
      <span class="psc-icon">📝</span>
      <span class="psc-title">网申包补充</span>
      <span v-if="versionLabel" class="psc-tag psc-tag-version">{{ versionLabel }}</span>
      <span v-if="status === 'pending'" class="psc-tag psc-tag-gen">识别中</span>
      <span v-else-if="status === 'ready'" class="psc-tag psc-tag-ready">待补充</span>
      <span v-else-if="status === 'done'" class="psc-tag psc-tag-done">已生成</span>
      <span v-else-if="status === 'failed'" class="psc-tag psc-tag-fail">失败</span>
    </div>

    <!-- body -->
    <div class="psc-body">
      <!-- pending：OCR 识别中 -->
      <div v-if="status === 'pending'" class="psc-pending">
        <div class="psc-spinner" />
        <p class="psc-pending-text">
          正在 OCR 识别截图 + LLM 分析字段 + 与主库合并…请稍候
        </p>
      </div>

      <!-- ready：编辑表单 -->
      <div v-else-if="status === 'ready'" class="psc-ready">
        <!-- 主库完全为空 + 截图也未识别到 extra_fields：引导用户先去填主库 -->
        <div v-if="mainIsCompletelyEmpty" class="psc-empty-hint">
          <p class="psc-empty-hint-title">未发现可填充的网申信息</p>
          <p class="psc-empty-hint-text">
            你的「个人知识库」主库（基本信息 / 教育 / 奖项 / 社交账号）目前为空，
            截图也未识别到期望薪资等额外字段，所以网申包无可用内容。
          </p>
          <p class="psc-empty-hint-text">
            请先到「个人知识库」填写主库信息，再重新生成网申包。
          </p>
        </div>

        <template v-else>
        <p class="psc-ready-intro">
          以下 6 类信息已从你的主库 + 适配简历自动填充，仅需补充截图识别到
          但主库未维护的字段（如期望薪资、可入职时间等）。
        </p>

        <!-- 主库自动填充的 6 类（只读预览，引导用户去主库编辑） -->
        <details class="psc-main-preview" open>
          <summary class="psc-main-preview-summary">
            主库已自动填充（{{ mainFilledCount }} 项）
          </summary>
          <div class="psc-main-preview-body">
            <!-- 基本信息（只读） -->
            <div v-if="hasBasicFilled" class="psc-section">
              <div class="psc-section-title">基本信息</div>
              <div class="psc-grid psc-grid--readonly">
                <div
                  v-for="f in BASIC_FIELDS"
                  :key="f.key"
                  v-show="pack.basic[f.key]"
                  class="psc-field"
                >
                  <span class="psc-field-label">{{ f.label }}</span>
                  <span class="psc-field-readonly">{{ pack.basic[f.key] || '—' }}</span>
                </div>
              </div>
            </div>

            <!-- 教育经历（只读） -->
            <div v-if="pack.education.length" class="psc-section">
              <div class="psc-section-title">教育经历</div>
              <div
                v-for="(edu, idx) in pack.education"
                :key="`edu-${idx}`"
                class="psc-list-item"
              >
                <span v-if="edu.school">{{ edu.school }}</span>
                <span v-if="edu.degree"> · {{ edu.degree }}</span>
                <span v-if="edu.major"> · {{ edu.major }}</span>
                <span v-if="edu.start"> · {{ edu.start }}~{{ edu.end }}</span>
              </div>
            </div>

            <!-- 经历（只读） -->
            <div v-if="pack.experience.length" class="psc-section">
              <div class="psc-section-title">经历</div>
              <div
                v-for="(exp, idx) in pack.experience"
                :key="`exp-${idx}`"
                class="psc-list-item"
              >
                <span class="psc-list-item-type">
                  {{ expTypeLabel[exp.type || 'other'] || '经历' }}
                </span>
                <span v-if="exp.company">{{ exp.company }}</span>
                <span v-if="exp.title"> · {{ exp.title }}</span>
                <span v-if="exp.start"> · {{ exp.start }}~{{ exp.end }}</span>
              </div>
            </div>

            <!-- 个人奖项（只读） -->
            <div v-if="pack.awards" class="psc-section">
              <div class="psc-section-title">个人奖项</div>
              <p class="psc-text-readonly">{{ pack.awards }}</p>
            </div>

            <!-- 社交账号（只读） -->
            <div v-if="pack.socials.length" class="psc-section">
              <div class="psc-section-title">社交账号</div>
              <div
                v-for="(s, idx) in pack.socials"
                :key="`soc-${idx}`"
                class="psc-list-item"
              >
                <span v-if="s.platform">{{ s.platform }}</span>
                <span v-if="s.account"> · {{ s.account }}</span>
              </div>
            </div>

            <!-- 自我评价（只读） -->
            <div v-if="pack.self_evaluation" class="psc-section">
              <div class="psc-section-title">自我评价</div>
              <p class="psc-text-readonly">{{ pack.self_evaluation }}</p>
            </div>

            <p class="psc-main-preview-hint">
              如需修改上述 6 类信息，请到「个人知识库」更新主库后重新生成网申包。
            </p>
          </div>
        </details>

        <!-- 截图识别到的额外字段（可编辑，仅此项需用户补充） -->
        <div class="psc-section psc-section-extra">
          <div class="psc-section-title">
            截图识别字段
            <button class="psc-add-extra" type="button" @click="addExtraField">+ 新增</button>
          </div>
          <p v-if="missingFields.length" class="psc-missing-hint">
            识别到 {{ missingFields.length }} 项缺失字段（已标红），请补充：
          </p>
          <div v-if="pack.extra_fields.length" class="psc-extra-list">
            <div
              v-for="(e, idx) in pack.extra_fields"
              :key="`extra-${idx}`"
              class="psc-extra-row"
              :class="{ 'psc-extra-row--missing': isMissing(`extra_fields.${e.label}`) }"
            >
              <input
                v-model="e.label"
                type="text"
                class="psc-input psc-extra-label"
                placeholder="字段名"
              />
              <input
                v-model="e.value"
                type="text"
                class="psc-input psc-extra-value"
                :placeholder="isMissing(`extra_fields.${e.label}`) ? '待补充' : '字段值'"
              />
              <button
                class="psc-extra-rm"
                type="button"
                @click="removeExtraField(idx)"
              >×</button>
            </div>
          </div>
          <p v-else class="psc-extra-empty">
            未识别到截图特有字段，可直接确认生成（主库信息已自动填充）。
          </p>
        </div>
        </template>
      </div>

      <!-- done：已生成 -->
      <div v-else-if="status === 'done'" class="psc-done">
        <p class="psc-summary">
          岗位网申包已生成，包含 8 类信息源 + 截图识别到的额外字段。
        </p>
      </div>

      <!-- failed -->
      <div v-else-if="status === 'failed'" class="psc-error">
        <p class="psc-error-msg">{{ errorMsg || '生成失败，请重试' }}</p>
      </div>
    </div>

    <!-- footer -->
    <div class="psc-footer">
      <!-- ready + 主库为空 + 无 extra_fields：跳转个人知识库填写 -->
      <button
        v-if="status === 'ready' && mainIsCompletelyEmpty"
        class="psc-btn psc-btn-primary"
        @click="goKnowledgeBase"
      >前往个人知识库填写</button>
      <button
        v-else-if="status === 'ready'"
        class="psc-btn psc-btn-primary"
        :disabled="submitting"
        @click="onSubmit"
      >{{ submitting ? '提交中…' : '确认生成' }}</button>
      <button
        v-else-if="status === 'done'"
        class="psc-btn psc-btn-primary"
        @click="goDelivery"
      >前往投递专区查看 / 复制</button>
      <button
        v-else-if="status === 'failed'"
        class="psc-btn psc-btn-primary"
        @click="onRetry"
      >重新生成</button>
    </div>
  </div>
</template>

<style scoped>
.psc {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--gray-faint);
  border-radius: 12px;
  background: var(--paper);
  border-left: 3px solid var(--accent);
}
.psc--done {
  border-left-color: #0e7c66;
  background: rgba(14, 124, 102, 0.04);
}
.psc--failed {
  border-left-color: #c0392b;
}

.psc-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.psc-icon {
  font-size: 14px;
}
.psc-title {
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.03em;
}
.psc-tag {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 500;
}
.psc-tag-version {
  background: rgba(0, 0, 0, 0.05);
  color: var(--ink-light);
}
.psc-tag-gen {
  background: rgba(var(--accent-rgb, 64 121 140), 0.1);
  color: var(--accent);
}
.psc-tag-ready {
  background: rgba(180, 100, 30, 0.1);
  color: #b4641e;
}
.psc-tag-done {
  background: rgba(14, 124, 102, 0.1);
  color: #0e7c66;
}
.psc-tag-fail {
  background: rgba(192, 57, 43, 0.1);
  color: #c0392b;
}

.psc-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.psc-pending {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
}
.psc-spinner {
  width: 16px;
  height: 16px;
  border: 2px solid var(--gray-faint);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: psc-spin 0.8s linear infinite;
  flex-shrink: 0;
}
@keyframes psc-spin {
  to { transform: rotate(360deg); }
}
.psc-pending-text {
  font-size: 12px;
  color: var(--ink-light);
  margin: 0;
}

.psc-missing-hint {
  font-size: 12px;
  color: #b4641e;
  margin: 0;
  padding: 6px 10px;
  background: rgba(180, 100, 30, 0.06);
  border-radius: 6px;
}

.psc-ready-intro {
  font-size: 12px;
  color: var(--ink-light);
  margin: 0;
  padding: 8px 12px;
  background: rgba(14, 124, 102, 0.04);
  border-left: 3px solid #0e7c66;
  border-radius: 4px;
  line-height: 1.6;
}

.psc-empty-hint {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px 16px;
  background: rgba(192, 57, 43, 0.05);
  border-left: 3px solid #c0392b;
  border-radius: 4px;
}
.psc-empty-hint-title {
  margin: 0;
  font-family: var(--font-serif-cn);
  font-size: 13px;
  font-weight: 600;
  color: #c0392b;
  letter-spacing: 0.03em;
}
.psc-empty-hint-text {
  margin: 0;
  font-size: 12px;
  color: var(--ink-light);
  line-height: 1.6;
}

.psc-main-preview {
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  background: var(--bg-deep, #f8f6f0);
  overflow: hidden;
}
.psc-main-preview-summary {
  cursor: pointer;
  padding: 8px 12px;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
  user-select: none;
  list-style: none;
}
.psc-main-preview-summary::-webkit-details-marker {
  display: none;
}
.psc-main-preview-summary::before {
  content: "▾";
  display: inline-block;
  margin-right: 6px;
  color: var(--ink-light);
  transition: transform 0.18s;
}
.psc-main-preview:not([open]) .psc-main-preview-summary::before {
  transform: rotate(-90deg);
}
.psc-main-preview-body {
  padding: 8px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  border-top: 1px dashed var(--gray-faint);
}
.psc-main-preview-hint {
  font-size: 11px;
  color: var(--muted, #888);
  margin: 4px 0 0;
  font-family: var(--font-mono);
}

.psc-grid--readonly {
  gap: 4px 12px;
}
.psc-field-readonly {
  font-size: 12px;
  color: var(--ink);
  word-break: break-all;
}
.psc-text-readonly {
  font-size: 12px;
  color: var(--ink);
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.5;
}

.psc-section-extra {
  border: 1px solid rgba(180, 100, 30, 0.2);
  background: rgba(180, 100, 30, 0.03);
  padding: 10px 12px;
  border-radius: 6px;
}
.psc-extra-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.psc-extra-row--missing {
  position: relative;
}
.psc-extra-row--missing::before {
  content: "";
  position: absolute;
  left: -6px;
  top: 50%;
  transform: translateY(-50%);
  width: 3px;
  height: 60%;
  background: #b4641e;
  border-radius: 2px;
}
.psc-extra-row--missing .psc-input {
  border-color: #b4641e;
  background: rgba(180, 100, 30, 0.03);
}
.psc-extra-empty {
  font-size: 12px;
  color: var(--ink-light);
  margin: 0;
  padding: 6px 0;
}

.psc-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.psc-section-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
  display: flex;
  align-items: center;
  gap: 6px;
}
.psc-missing-mark {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(192, 57, 43, 0.1);
  color: #c0392b;
  font-weight: 500;
}

.psc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 8px;
}
.psc-field {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.psc-field--missing .psc-input {
  border-color: #b4641e;
  background: rgba(180, 100, 30, 0.03);
}
.psc-field-label {
  font-size: 11px;
  color: var(--ink-light);
}
.psc-input {
  font-family: inherit;
  font-size: 12px;
  padding: 5px 8px;
  border: 1px solid var(--gray-faint);
  border-radius: 5px;
  background: var(--paper);
  color: var(--ink);
  width: 100%;
  box-sizing: border-box;
}
.psc-input:focus {
  outline: none;
  border-color: var(--accent);
}
.psc-textarea {
  font-family: inherit;
  font-size: 12px;
  padding: 6px 8px;
  border: 1px solid var(--gray-faint);
  border-radius: 5px;
  background: var(--paper);
  color: var(--ink);
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  line-height: 1.5;
}
.psc-textarea:focus {
  outline: none;
  border-color: var(--accent);
}

.psc-list-item {
  font-size: 12px;
  color: var(--ink);
  padding: 4px 0;
  display: flex;
  gap: 4px;
}
.psc-list-item-type {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(0, 0, 0, 0.05);
  color: var(--ink-light);
  margin-right: 4px;
}

.psc-extra-row {
  display: flex;
  gap: 6px;
  align-items: center;
}
.psc-extra-label {
  flex: 0 0 30%;
}
.psc-extra-value {
  flex: 1;
}
.psc-add-extra {
  font-size: 11px;
  padding: 2px 8px;
  border: 1px dashed var(--gray-faint);
  border-radius: 4px;
  background: transparent;
  color: var(--ink-light);
  cursor: pointer;
  font-family: inherit;
}
.psc-add-extra:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.psc-extra-rm {
  width: 22px;
  height: 22px;
  border: none;
  background: transparent;
  color: var(--ink-light);
  cursor: pointer;
  border-radius: 4px;
}
.psc-extra-rm:hover {
  background: rgba(192, 57, 43, 0.08);
  color: #c0392b;
}

.psc-summary {
  font-size: 12px;
  color: var(--ink-light);
  margin: 0;
}

.psc-error-msg {
  font-size: 12px;
  color: #c0392b;
  margin: 0;
}

.psc-footer {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
.psc-btn {
  padding: 6px 14px;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
  font-family: inherit;
  transition: all 0.18s ease;
}
.psc-btn-primary {
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #fff;
}
.psc-btn-primary:hover:not(:disabled) {
  opacity: 0.9;
}
.psc-btn-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
