<script setup lang="ts">
/**
 * JobRecommendationPanel — v3 工作区右侧面板（设计文档 5.6）
 *
 * 由 v2 JobRecommendationPage 适配而来。适配原则（设计文档 5.6）：
 *   - 不重写业务逻辑，保留 stores + API 调用 + 表单状态 + 预填/提交/导出逻辑
 *   - 移除 v2 TopBar / Hero / 右侧浮动 Job Rail / site-footer（由 PanelShell 承担）
 *   - Hero 统计迁移为 PanelShell header-actions chips（双视图切换）
 *   - 两阶段视图（form ↔ result）由 ?stage= query 控制
 *   - 保留重新分析确认 modal、分析中遮罩、底部操作栏（均 Teleport to body）
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import { useResumeStore } from '@/stores/resume'
import { useJobRecommendationStore } from '@/stores/jobRecommendation'
import FormField from '@/components/FormField.vue'
import {
  buildJobRecommendationDocx,
  downloadBlob,
} from '@/utils/jobRecommendationExport'
import PanelShell from './PanelShell.vue'

interface PersonalInfoForm {
  name: string
  school: string
  major: string
  grade: string
  email: string
  phone: string
}

interface EducationForm {
  school: string
  major: string
  degree: string
  gpa: string
  period: string
}

const router = useRouter()
const route = useRoute()
const resumeStore = useResumeStore()
const jobRecStore = useJobRecommendationStore()

const explicitStage = computed<'form' | 'result' | null>(() => {
  const s = route.query?.stage
  return s === 'form' || s === 'result' ? s : null
})

const showResultView = computed(() => explicitStage.value === 'result')
const showFormView = computed(() => explicitStage.value === 'form')

// ----- form state -----
const resumeId = ref<string>('')
const personalInfo = ref<PersonalInfoForm>({
  name: '',
  school: '',
  major: '',
  grade: '',
  email: '',
  phone: '',
})
const education = ref<EducationForm>({
  school: '',
  major: '',
  degree: '',
  gpa: '',
  period: '',
})
const skills = ref<string[]>([])
const courses = ref<string[]>([])
const experiences = ref<string[]>([])

// Loading flags
const prefilling = ref(false)
const submitting = ref(false)
const submitError = ref<string>('')
const prefilled = ref(false)
const prefillStatus = ref<'no_resume' | 'not_parsed' | 'fetch_error' | 'ok' | null>(null)
const prefillDetail = ref<string>('')
const hasResume = computed(() => !!resumeId.value)

// Confirmation modal state
const showReanalyzeConfirm = ref(false)

// Download state
const downloading = ref(false)

onMounted(async () => {
  jobRecStore.loadFromStorage()
  await jobRecStore.syncFromServer()

  if (!explicitStage.value && jobRecStore.result) {
    router.replace({ path: '/workspace/job-recommendation', query: { stage: 'result' } })
  }

  prefilling.value = true
  try {
    await resumeStore.fetchMyResumes()
    const latest = resumeStore.latestResume
    if (!latest) {
      prefillStatus.value = 'no_resume'
      prefillDetail.value = '你的账号下还没有简历记录。'
      return
    }
    resumeId.value = latest.id
    if (!latest.parsed_json || typeof latest.parsed_json !== 'object') {
      prefillStatus.value = 'not_parsed'
      prefillDetail.value = `简历 ${latest.id} 已上传但尚未被解析。`
      return
    }
    applyPrefill(latest.parsed_json)
    prefilled.value = true
    prefillStatus.value = 'ok'
  } catch (e: any) {
    prefillStatus.value = 'fetch_error'
    prefillDetail.value = e?.response?.data?.message || e?.message || '加载简历数据失败'
  } finally {
    prefilling.value = false
  }
})

function applyPrefill(parsed: unknown): void {
  if (!parsed || typeof parsed !== 'object') return
  const p = parsed as Record<string, unknown>

  const basic = (p.basic_info && typeof p.basic_info === 'object' ? p.basic_info as Record<string, unknown> : {})
  personalInfo.value.name = stringOrEmpty(basic.name)
  personalInfo.value.email = stringOrEmpty(basic.email)
  personalInfo.value.phone = stringOrEmpty(basic.phone)

  const edu = Array.isArray(p.education) && p.education.length > 0 ? p.education[0] as Record<string, unknown> : {}
  personalInfo.value.school = stringOrEmpty(edu.school)
  personalInfo.value.major = stringOrEmpty(edu.major)
  const startYear = stringOrEmpty(edu.start_year)
  personalInfo.value.grade = startYear ? `${startYear} 入学` : ''

  education.value.school = personalInfo.value.school
  education.value.major = personalInfo.value.major
  education.value.degree = stringOrEmpty(edu.degree)
  const endYear = stringOrEmpty(edu.end_year)
  education.value.period = startYear && endYear ? `${startYear} - ${endYear}` : ''

  if (Array.isArray(p.skills)) {
    skills.value = p.skills
      .map((s) => {
        if (!s || typeof s !== 'object') return ''
        const sk = s as Record<string, unknown>
        const name = stringOrEmpty(sk.name)
        if (!name) return ''
        const level = stringOrEmpty(sk.level)
        const years = sk.years !== undefined && sk.years !== null ? String(sk.years) : ''
        const tail = [level && `${level}`, years && `${years}年`].filter(Boolean).join('，')
        return tail ? `${name}（${tail}）` : name
      })
      .filter(Boolean)
  }

  if (Array.isArray(p.projects)) {
    experiences.value = p.projects
      .map((proj) => {
        if (!proj || typeof proj !== 'object') return ''
        const pp = proj as Record<string, unknown>
        const name = stringOrEmpty(pp.name)
        const role = stringOrEmpty(pp.role)
        const header = [name, role && `（${role}）`].filter(Boolean).join('')
        const desc = stringOrEmpty(pp.description) || firstHighlight(pp.highlights)
        if (!header) return ''
        return desc ? `${header}：${desc}` : header
      })
      .filter(Boolean)
  }
}

function stringOrEmpty(v: unknown): string {
  return (v === null || v === undefined) ? '' : String(v)
}

function firstHighlight(v: unknown): string {
  if (Array.isArray(v) && v.length > 0 && typeof v[0] === 'string') {
    return v[0]
  }
  return ''
}

function addSkill() { skills.value.push('') }
function removeSkill(i: number) { skills.value.splice(i, 1) }
function addCourse() { courses.value.push('') }
function removeCourse(i: number) { courses.value.splice(i, 1) }
function addExperience() { experiences.value.push('') }
function removeExperience(i: number) { experiences.value.splice(i, 1) }

async function submit() {
  if (!resumeId.value) {
    submitError.value = '尚未加载到你的简历数据，请先在首页上传简历。'
    return
  }
  submitting.value = true
  submitError.value = ''
  startAnalyzingAnim()
  try {
    const payload = {
      resume_id: resumeId.value,
      personal_info: { ...personalInfo.value },
      education: { ...education.value },
      courses: courses.value.map((s) => s.trim()).filter(Boolean),
      skills: skills.value.map((s) => s.trim()).filter(Boolean),
      experiences: experiences.value.map((s) => s.trim()).filter(Boolean),
    }
    const { data } = await axios.post('/api/v1/job-recommendations', payload)
    jobRecStore.setResult(data as Parameters<typeof jobRecStore.setResult>[0])
    await router.push({ path: '/workspace/job-recommendation', query: { stage: 'result' } })
  } catch (e: unknown) {
    submitError.value = extractError(e, '提交失败')
  } finally {
    submitting.value = false
    stopAnalyzingAnim()
  }
}

function onRequestReanalyze() {
  if (jobRecStore.result) {
    showReanalyzeConfirm.value = true
  } else {
    goToForm()
  }
}

// ----- 提交分析时的等待动画 -----
// 岗位推荐是一次同步 LLM 调用，通常耗时 30-60 秒。
// 通过阶段推进 + 趣味文案轮播缓解用户等待焦虑。
const analyzingStages = [
  { label: '画像建模', desc: '解析技能树与经历密度' },
  { label: '图谱对齐', desc: '匹配行业岗位特征库' },
  { label: '推荐生成', desc: '撰写岗位卡片与投递策略' },
]
const analyzingTips = [
  '正在阅读你的技能与经历…',
  '比对行业图谱与岗位特征…',
  '推演职业演进的多种可能…',
  '精挑细选适配方向…',
  '撰写匹配证据与投递策略…',
  '别急，好方向值得这几秒…',
]
const analyzingTipIdx = ref(0)
const analyzingStageIdx = ref(0)
let analyzingTimer: ReturnType<typeof setInterval> | null = null

function startAnalyzingAnim() {
  analyzingTipIdx.value = 0
  analyzingStageIdx.value = 0
  let tick = 0
  analyzingTimer = setInterval(() => {
    tick++
    analyzingTipIdx.value = tick % analyzingTips.length
    // 每 ~7 秒推进一个阶段
    if (tick % 2 === 0 && analyzingStageIdx.value < analyzingStages.length - 1) {
      analyzingStageIdx.value++
    }
  }, 3500)
}

function stopAnalyzingAnim() {
  if (analyzingTimer) {
    clearInterval(analyzingTimer)
    analyzingTimer = null
  }
}

async function confirmReanalyze() {
  showReanalyzeConfirm.value = false
  try {
    await jobRecStore.clear()
  } catch (e) {
    console.warn('clear cached record failed', e)
  }
  goToForm()
}

function cancelReanalyze() {
  showReanalyzeConfirm.value = false
}

function goToForm() {
  router.push({ path: '/workspace/job-recommendation', query: { stage: 'form' } })
}

function goToResult() {
  router.push({ path: '/workspace/job-recommendation', query: { stage: 'result' } })
}

async function downloadAsWord() {
  if (!jobRecStore.result || downloading.value) return
  downloading.value = true
  try {
    const blob = await buildJobRecommendationDocx(jobRecStore.result)
    const stamp = new Date().toISOString().slice(0, 10)
    downloadBlob(blob, `岗位推荐分析_${stamp}.docx`)
  } catch (e) {
    console.error('download docx failed', e)
    submitError.value = '文档生成失败，请稍后重试'
  } finally {
    downloading.value = false
  }
}

function extractError(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string; detail?: string } } }
    return err.response?.data?.message ?? err.response?.data?.detail ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

onBeforeUnmount(() => {
  stopAnalyzingAnim()
})
</script>

<template>
  <PanelShell
    title="岗位推荐"
    subtitle="Job Recommendation · 职业演进方向"
    index-label="§ 03"
    back-to="/workspace"
    :body-fill="false"
  >
    <template #header-actions>
      <div class="jr-stats">
        <template v-if="showResultView">
          <span class="jr-stat">
            <span class="mono-tag jr-stat-label">岗位</span>
            <span class="jr-stat-val">{{ String(jobRecStore.result?.jobs?.length || 0).padStart(2, '0') }}</span>
          </span>
        </template>
        <template v-else>
          <span class="jr-stat">
            <span class="mono-tag jr-stat-label">画像</span>
            <span class="jr-stat-val jr-stat-val--status">
              <span class="status-dot" :class="{ 'is-on': prefilled }"></span>
              {{ prefilled ? 'OK' : (prefilling ? '...' : 'IDLE') }}
            </span>
          </span>
          <span class="jr-stat">
            <span class="mono-tag jr-stat-label">技能</span>
            <span class="jr-stat-val">{{ String(skills.length).padStart(2, '0') }}</span>
          </span>
          <span class="jr-stat">
            <span class="mono-tag jr-stat-label">经验</span>
            <span class="jr-stat-val">{{ String(experiences.length).padStart(2, '0') }}</span>
          </span>
        </template>
      </div>
    </template>

    <!-- ===== RESULT VIEW ===== -->
    <template v-if="showResultView">
      <!-- Toolbar -->
      <div class="jr-toolbar reveal">
        <div class="toolbar-left">
          <button class="btn btn-ghost" @click="onRequestReanalyze">
            ← 调整信息
          </button>
        </div>
        <div class="export-cell">
          <button
            class="btn btn-primary btn-export"
            :disabled="downloading || !jobRecStore.result"
            @click="downloadAsWord"
          >
            <span class="btn-export-dot"></span>
            <span v-if="downloading" class="btn-spin"></span>
            <span v-else>↓</span>
            <span>{{ downloading ? '生成中…' : '导出 Word' }}</span>
          </button>
        </div>
      </div>

      <template v-if="jobRecStore.result">
        <!-- AI Summary -->
        <section class="jr-summary reveal">
          <div class="summary-head">
            <span class="mono-tag summary-meta">核心画像综述</span>
          </div>
          <p class="summary-text font-display">{{ jobRecStore.result.summary }}</p>
        </section>

        <!-- Reasoning path -->
        <section v-if="jobRecStore.result.reasoning_path?.length" class="jr-reason reveal">
          <header class="sec-head">
            <span class="ix mono-tag-accent mono-tag">§ 02</span>
            <h2 class="sec-title font-display">推导决策 <em>路径</em></h2>
            <span class="mono-tag sec-desc">Reasoning Path · {{ jobRecStore.result.reasoning_path.length }} Steps</span>
          </header>
          <ol class="reason-list">
            <li
              v-for="(node, i) in jobRecStore.result.reasoning_path"
              :key="i"
              class="reason-item"
              :class="{ 'is-accent': node.isAccent }"
            >
              <span class="reason-num mono-tag-accent mono-tag">{{ String(i + 1).padStart(2, '0') }}</span>
              <div class="reason-body">
                <span class="reason-label mono-tag">{{ node.label }}</span>
                <h3 class="reason-text">{{ node.text }}</h3>
                <p v-if="node.sub" class="reason-sub">{{ node.sub }}</p>
              </div>
            </li>
          </ol>
        </section>

        <!-- Jobs -->
        <section class="jr-jobs reveal">
          <header class="sec-head">
            <span class="ix mono-tag-accent mono-tag">§ 03</span>
            <h2 class="sec-title font-display">精选推荐 <em>岗位</em></h2>
            <span class="mono-tag sec-desc">{{ jobRecStore.result.jobs.length }} Roles</span>
          </header>

          <div class="jobs-list">
            <article
              v-for="(job, i) in jobRecStore.result.jobs"
              :key="i"
              class="job-card sticker-sm"
              :class="{ 'is-top': job.stars >= 4 }"
              :data-job-idx="i"
            >
              <span class="job-bar" aria-hidden="true"></span>

              <header class="job-head">
                <div class="job-rank">
                  <span class="mono-tag rank-label">RANK</span>
                  <span class="rank-num font-display">#{{ String(i + 1).padStart(2, '0').slice(-2) }}</span>
                </div>
                <div class="job-title-wrap">
                  <h3 class="job-title font-display">{{ job.name }}</h3>
                  <p v-if="job.shortRole" class="job-short">{{ job.shortRole }}</p>
                </div>
                <div class="job-fit">
                  <div class="stars" :aria-label="`适配度 ${job.stars}/5`">
                    <span
                      v-for="n in 5"
                      :key="n"
                      class="star"
                      :class="{ 'is-on': n <= job.stars }"
                    >★</span>
                  </div>
                  <span class="mono-tag fit-label">适配度</span>
                </div>
              </header>

              <div class="job-chips">
                <span v-if="job.salary" class="chip">
                  <span class="chip-icon">¥</span>{{ job.salary }}
                </span>
                <span v-if="job.entryLevel" class="chip">
                  <span class="chip-icon">⚡</span>难度 {{ job.entryLevel }}
                </span>
                <span v-if="job.workNature" class="chip">
                  <span class="chip-icon">✦</span>{{ job.workNature }}
                </span>
              </div>

              <div class="job-body">
                <div v-if="job.evidence" class="callout callout-accent">
                  <span class="callout-label mono-tag-accent mono-tag">
                    <span class="callout-mark">✓</span> 匹配度佐证
                  </span>
                  <p>{{ job.evidence }}</p>
                </div>

                <div v-if="job.tip" class="callout callout-warn">
                  <span class="callout-label mono-tag callout-warn-label">
                    <span class="callout-mark">!</span> 针对性投递策略
                  </span>
                  <p>{{ job.tip }}</p>
                </div>

                <div v-if="job.forWho || job.companies" class="job-meta">
                  <div v-if="job.forWho">
                    <span class="mono-tag meta-label">适合人群</span>
                    <p>{{ job.forWho }}</p>
                  </div>
                  <div v-if="job.companies">
                    <span class="mono-tag meta-label">行业代表公司</span>
                    <p class="meta-companies">{{ job.companies }}</p>
                  </div>
                </div>

                <div
                  v-if="job.responsibilities?.length || job.pros?.length || job.cons?.length"
                  class="job-grid"
                >
                  <section v-if="job.responsibilities?.length" class="grid-block">
                    <span class="grid-label mono-tag-accent mono-tag">
                      <span class="grid-dot"></span> 战术核心任务
                    </span>
                    <ul class="grid-list">
                      <li v-for="(r, idx) in job.responsibilities" :key="idx">{{ r }}</li>
                    </ul>
                  </section>

                  <section v-if="job.pros?.length || job.cons?.length" class="grid-block">
                    <div v-if="job.pros?.length" class="grid-sub">
                      <span class="grid-label pros-label mono-tag">
                        <span class="grid-mark pros-mark">+</span> 演进红利
                      </span>
                      <ul class="grid-list pros-list">
                        <li v-for="(p, idx) in job.pros" :key="idx">{{ p }}</li>
                      </ul>
                    </div>
                    <div v-if="job.cons?.length" class="grid-sub">
                      <span class="grid-label cons-label mono-tag">
                        <span class="grid-mark cons-mark">−</span> 潜在瓶颈
                      </span>
                      <ul class="grid-list cons-list">
                        <li v-for="(c, idx) in job.cons" :key="idx">{{ c }}</li>
                      </ul>
                    </div>
                  </section>
                </div>
              </div>
            </article>
          </div>

          <div class="jr-recalc">
            <p class="mono-tag">想换一组推荐方向？随时可调整信息并重新演算。</p>
            <button class="btn btn-ghost" @click="onRequestReanalyze">
              调整信息重新分析 <span class="arrow">→</span>
            </button>
          </div>
        </section>
      </template>

      <template v-else>
        <div class="state-card sticker-sm reveal">
          <span class="mono-tag-accent mono-tag">§ Notice</span>
          <h2 class="state-title font-display">尚未捕获 <em>计算序列</em></h2>
          <p class="state-desc">请返回表单页激活提交。</p>
          <button class="btn btn-primary" @click="goToForm">
            ← 回到表单
          </button>
        </div>
      </template>
    </template>

    <!-- ===== FORM VIEW ===== -->
    <template v-else-if="showFormView || (!showResultView && !jobRecStore.result)">
      <!-- Form header -->
      <div v-if="jobRecStore.result" class="form-back reveal">
        <button class="btn btn-ghost" @click="goToResult">
          ← 返回查看分析结果
        </button>
      </div>

      <!-- Prefill status banners -->
      <div v-if="prefilling" class="banner banner-info reveal">
        <span class="banner-dot"></span>
        <span class="mono-tag-accent banner-text">正在从简历智能反填中…</span>
      </div>
      <div v-else-if="prefilled" class="banner banner-ok reveal">
        <span class="banner-dot"></span>
        <span class="mono-tag-accent banner-text">✓ SYNC COMPLETE · 模型解析就绪，底层字段已映射，可随时干预。</span>
      </div>
      <div v-else-if="prefillStatus === 'no_resume'" class="banner banner-warn reveal">
        <span class="banner-dot"></span>
        <span class="mono-tag-accent banner-text">{{ prefillDetail }} 请优先前往总控制台投放你的数字简历，或在下方完全手动组装。</span>
      </div>
      <div v-else-if="prefillStatus === 'not_parsed'" class="banner banner-warn reveal">
        <div class="banner-row">
          <span class="banner-dot"></span>
          <span class="mono-tag-accent banner-text">{{ prefillDetail }}</span>
        </div>
        <div class="banner-actions">
          <button class="btn btn-ghost" @click="router.push('/canvas')">
            前往视觉画布解析 <span class="arrow">→</span>
          </button>
          <span class="mono-tag banner-hint">或者直接在下方完成录入</span>
        </div>
      </div>
      <div v-else-if="prefillStatus === 'fetch_error'" class="banner banner-error reveal">
        <span class="banner-dot"></span>
        <span class="mono-tag-accent banner-text">远程同步失败：{{ prefillDetail }}。底层进入离线容灾，请切换为全手动填写。</span>
      </div>

      <!-- Form sections -->
      <div class="form-stack reveal">
        <!-- 个人信息 -->
        <section class="form-card sticker-sm">
          <header class="form-card-head">
            <span class="mono-tag-accent mono-tag">§ 01</span>
            <h2 class="form-card-title font-display">个人信息 <em>架构</em></h2>
            <span class="mono-tag form-card-meta">Personal Info</span>
          </header>
          <div class="form-grid">
            <FormField label="姓名" v-model="personalInfo.name" placeholder="输入姓名" />
            <FormField label="邮箱" v-model="personalInfo.email" placeholder="you@example.com" type="email" />
            <FormField label="电话" v-model="personalInfo.phone" placeholder="138xxxxxxxx" />
            <FormField label="学校" v-model="personalInfo.school" placeholder="就读院校" />
            <FormField label="专业" v-model="personalInfo.major" placeholder="所学专业" />
            <FormField label="年级标签" v-model="personalInfo.grade" placeholder="如：2022 入学" />
          </div>
        </section>

        <!-- 教育 -->
        <section class="form-card sticker-sm">
          <header class="form-card-head">
            <span class="mono-tag-accent mono-tag">§ 02</span>
            <h2 class="form-card-title font-display">教育资历 <em>背景</em></h2>
            <span class="mono-tag form-card-meta">Education</span>
          </header>
          <div class="form-grid">
            <FormField label="学校全称" v-model="education.school" placeholder="与证件对齐" />
            <FormField label="专业方向" v-model="education.major" placeholder="细分方向" />
            <FormField label="学术学位" v-model="education.degree" placeholder="本科/硕士/博士" />
            <FormField label="绩点 GPA" v-model="education.gpa" placeholder="例如 3.8/4.0" />
            <div class="form-grid-full">
              <FormField
                label="在校学制时间跨度"
                v-model="education.period"
                placeholder="如 2022 - 2026"
              />
            </div>
          </div>
        </section>

        <!-- 技能 -->
        <section class="form-card sticker-sm">
          <header class="form-card-head">
            <span class="mono-tag-accent mono-tag">§ 03</span>
            <h2 class="form-card-title font-display">核心工程 <em>硬技能</em></h2>
            <span class="mono-tag form-card-meta">Skills · #{{ skills.length }}</span>
            <button class="form-add" @click="addSkill">
              <span>+</span> 添加技能
            </button>
          </header>
          <div v-if="skills.length === 0" class="form-empty mono-tag">
            暂无注入的技术堆栈，请使用右上方接口进行动态新增。
          </div>
          <ul v-else class="form-list">
            <li v-for="(_, i) in skills" :key="i" class="form-list-row">
              <span class="form-list-num mono-tag-accent mono-tag">{{ String(i + 1).padStart(2, '0') }}</span>
              <FormField
                :model-value="skills[i]"
                @update:model-value="(v) => skills[i] = v"
                placeholder="例如：Golang（熟练，3年微服务研发）"
                class-on-wrapper="flex-1"
              />
              <button class="form-remove" title="释放这一项" @click="removeSkill(i)">×</button>
            </li>
          </ul>
        </section>

        <!-- 课程 -->
        <section class="form-card sticker-sm">
          <header class="form-card-head">
            <span class="mono-tag-accent mono-tag">§ 04</span>
            <h2 class="form-card-title font-display">高阶绩点 <em>核心科目</em></h2>
            <span class="mono-tag form-card-meta">Courses · #{{ courses.length }}</span>
            <button class="form-add" @click="addCourse">
              <span>+</span> 添加科目
            </button>
          </header>
          <div v-if="courses.length === 0" class="form-empty mono-tag">
            原简历中并未捕捉到强相关的课程特征，建议在此选择性补齐以校准模型。
          </div>
          <ul v-else class="form-list">
            <li v-for="(_, i) in courses" :key="i" class="form-list-row">
              <span class="form-list-num mono-tag-accent mono-tag">{{ String(i + 1).padStart(2, '0') }}</span>
              <FormField
                :model-value="courses[i]"
                @update:model-value="(v) => courses[i] = v"
                placeholder="如：高级分布式操作系统原理"
                class-on-wrapper="flex-1"
              />
              <button class="form-remove" title="释放这一项" @click="removeCourse(i)">×</button>
            </li>
          </ul>
        </section>

        <!-- 经历 -->
        <section class="form-card sticker-sm">
          <header class="form-card-head">
            <span class="mono-tag-accent mono-tag">§ 05</span>
            <h2 class="form-card-title font-display">高价值 <em>核心经历</em></h2>
            <span class="mono-tag form-card-meta">Experience · #{{ experiences.length }}</span>
            <button class="form-add" @click="addExperience">
              <span>+</span> 添加经历
            </button>
          </header>
          <div v-if="experiences.length === 0" class="form-empty mono-tag">
            暂无高密度的工程或实训流水，建议填充 1~2 项核心经历。
          </div>
          <ul v-else class="form-list">
            <li v-for="(_, i) in experiences" :key="i" class="form-list-row">
              <span class="form-list-num mono-tag-accent mono-tag">{{ String(i + 1).padStart(2, '0') }}</span>
              <FormField
                :model-value="experiences[i]"
                @update:model-value="(v) => experiences[i] = v"
                placeholder="如：大型网关重构项目（核心研发）：通过无锁队列使吞吐提升180%"
                class-on-wrapper="flex-1"
              />
              <button class="form-remove" title="释放这一项" @click="removeExperience(i)">×</button>
            </li>
          </ul>
        </section>

        <div v-if="submitError" class="banner banner-error reveal">
          <span class="banner-dot"></span>
          <span class="mono-tag-accent banner-text">[SUBMIT_ERROR] → {{ submitError }}</span>
        </div>
      </div>
    </template>

    <!-- ===== STICKY BOTTOM ACTION BAR (form view only) ===== -->
    <Teleport to="body">
      <div
        v-if="showFormView || (!showResultView && !jobRecStore.result)"
        class="jr-actionbar"
      >
        <div class="actionbar-inner">
          <button
            class="btn btn-primary btn-lg"
            :disabled="submitting || !hasResume"
            @click="submit"
          >
            <span v-if="submitting" class="btn-spin"></span>
            <span v-else>▶</span>
            <span>{{ submitting ? '正在分析' : (jobRecStore.result ? '重新分析' : '开始分析') }}</span>
          </button>
          <button
            v-if="jobRecStore.result"
            class="btn btn-ghost"
            @click="goToResult"
          >
            返回结果
          </button>
          <button
            v-else
            class="btn btn-ghost"
            @click="router.back()"
          >
            BACK
          </button>
          <span class="mono-tag actionbar-meta"><FRESUME class="V1"></FRESUME></span>
        </div>
      </div>
    </Teleport>

    <!-- ===== REANALYZE CONFIRM MODAL ===== -->
    <Teleport to="body">
      <Transition name="fade">
        <div
          v-if="showReanalyzeConfirm"
          class="modal-mask"
          @click.self="cancelReanalyze"
        >
          <div class="modal sticker-sm">
            <header class="modal-head">
              <span class="mono-tag-accent mono-tag">§ Notice</span>
              <h2 class="modal-title font-display">确认 <em>重新分析？</em></h2>
            </header>
            <div class="modal-body">
              <p class="modal-text">
                你已有一次岗位推荐分析结果。返回补充信息并重新提交将
                <em>覆盖之前的所有分析数据</em>
                （包括 AI 综述、推导路径与岗位卡片）。
              </p>
              <p class="modal-sub mono-tag">
                如需保留当前结果，请点击「取消」，或先在结果页点击「↓ 导出 Word」保存到本地后再继续。
              </p>
            </div>
            <footer class="modal-foot">
              <button class="btn btn-ghost" @click="cancelReanalyze">取消</button>
              <button class="btn btn-primary btn-warn" @click="confirmReanalyze">
                确认覆盖，继续 <span class="arrow">→</span>
              </button>
            </footer>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- ===== ANALYZING OVERLAY ===== -->
    <!-- 岗位推荐是一次同步 LLM 调用，耗时较长。提交期间显示全屏遮罩，
         用阶段推进 + 趣味文案缓解等待焦虑，并明确告知预估耗时。 -->
    <Teleport to="body">
      <Transition name="fade">
        <div v-if="submitting" class="analyze-mask">
          <div class="analyze-card sticker-sm">
            <div class="analyze-orbit" aria-hidden="true">
              <span class="analyze-orbit-core"></span>
              <span class="analyze-orbit-ring"></span>
              <span class="analyze-orbit-dot"></span>
            </div>

            <header class="analyze-head">
              <span class="mono-tag-accent mono-tag">§ Analyzing</span>
              <h2 class="analyze-title font-display">
                正在为你 <em>演算</em> 职业方向
              </h2>
            </header>

            <!-- 三阶段进度 -->
            <ul class="analyze-stages">
              <li
                v-for="(s, i) in analyzingStages"
                :key="i"
                class="analyze-stage"
                :class="{
                  'is-done': i < analyzingStageIdx,
                  'is-active': i === analyzingStageIdx,
                  'is-pending': i > analyzingStageIdx,
                }"
              >
                <span class="analyze-stage-mark">
                  <template v-if="i < analyzingStageIdx">✓</template>
                  <template v-else-if="i === analyzingStageIdx">
                    <span class="analyze-stage-spin"></span>
                  </template>
                  <template v-else>{{ String(i + 1).padStart(2, '0') }}</template>
                </span>
                <div class="analyze-stage-body">
                  <p class="analyze-stage-label">{{ s.label }}</p>
                  <p class="analyze-stage-desc mono-tag">{{ s.desc }}</p>
                </div>
              </li>
            </ul>

            <p class="analyze-tip">{{ analyzingTips[analyzingTipIdx] }}</p>

            <p class="analyze-meta mono-tag">
              通常需要 30-60 秒 · 请勿关闭页面
            </p>
          </div>
        </div>
      </Transition>
    </Teleport>
  </PanelShell>
</template>

<style scoped>
/* ===== header-actions 统计 chips（由 hero-stats 迁移而来，双视图切换） ===== */
.jr-stats {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.jr-stat {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper-warm);
}
.jr-stat-label {
  color: var(--gray-mid);
  font-size: 10px;
  letter-spacing: 0.15em;
}
.jr-stat-val {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.jr-stat-val--status {
  font-size: 11px;
}

/* status dot（header chip 内使用，保留 v2 行为） */
.status-dot {
  display: inline-block;
  width: 8px; height: 8px;
  border-radius: 50%;
  background: var(--line);
  flex-shrink: 0;
}
.status-dot.is-on {
  background: var(--accent);
  box-shadow: 0 0 0 3px rgba(230, 74, 31, .18);
  animation: jr-pulse 1.6s ease-in-out infinite;
}

/* ===== toolbar (result view) ===== */
.jr-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 32px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--gray-faint);
  flex-wrap: wrap;
}
.jr-toolbar .toolbar-left,
.jr-toolbar .export-cell {
  display: flex;
  align-items: center;
}

/* ===== AI summary ===== */
.jr-summary {
  margin-bottom: 48px;
  padding: 32px 28px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  position: relative;
}
.jr-summary::before {
  content: "";
  position: absolute;
  left: 0; top: 16px; bottom: 16px;
  width: 3px;
  background: var(--accent);
  border-radius: 2px;
}
.summary-head {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--gray-faint);
}
.summary-meta { color: var(--muted); }
.summary-text {
  font-size: clamp(16px, 1.8vw, 20px);
  font-weight: 500;
  font-style: italic;
  line-height: 1.6;
  color: var(--ink);
  margin: 0;
}

/* ===== section header ===== */
.sec-head {
  display: flex;
  align-items: baseline;
  gap: 16px;
  margin-bottom: 24px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--gray-faint);
}
.sec-title {
  flex: 1;
  margin: 0;
  font-size: clamp(24px, 2.8vw, 36px);
  font-weight: 500;
  letter-spacing: -0.025em;
  color: var(--ink);
  line-height: 1;
}
.sec-title em { color: var(--accent); font-style: italic; font-weight: 400; }
.sec-desc { color: var(--muted); }

/* ===== reasoning path ===== */
.jr-reason { margin-bottom: 56px; }
.reason-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.reason-item {
  display: grid;
  grid-template-columns: 50px 1fr;
  gap: 16px;
  padding: 18px 22px;
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  background: var(--paper);
  transition: border-color .2s ease, transform .2s ease;
}
.reason-item:hover {
  border-color: var(--ink);
  transform: translate(-1px, -1px);
  box-shadow: 4px 4px 0 var(--ink);
}
.reason-item.is-accent {
  border-color: var(--accent);
  background: rgba(230, 74, 31, .03);
}
.reason-item.is-accent:hover {
  box-shadow: 4px 4px 0 var(--accent);
}
.reason-num {
  align-self: start;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 28px;
}
.reason-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.reason-label { color: var(--muted); }
.reason-text {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--ink);
  line-height: 1.3;
}
.reason-sub {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ink-soft);
}

/* ===== jobs ===== */
.jr-jobs { margin-bottom: 48px; }
.jobs-list { display: flex; flex-direction: column; gap: 24px; }

.job-card {
  position: relative;
  background: var(--paper);
  border: 1px solid var(--ink);
  padding: 28px 32px 24px;
  transition: transform .25s ease, box-shadow .25s ease;
}
.job-card:hover {
  transform: translate(-2px, -2px) rotate(-.2deg);
  box-shadow: 8px 8px 0 var(--ink);
}
.job-card.is-top:hover { box-shadow: 8px 8px 0 var(--accent); }
.job-bar {
  position: absolute;
  left: -1px; top: 16px; bottom: 16px;
  width: 4px;
  background: var(--line);
  border-radius: 2px;
}
.job-card.is-top .job-bar { background: var(--accent); }

.job-head {
  display: grid;
  grid-template-columns: 64px 1fr auto;
  gap: 18px;
  align-items: center;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--gray-faint);
  margin-bottom: 16px;
}
.job-rank {
  width: 60px; height: 60px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: var(--paper);
}
.rank-label { font-size: 9px; color: var(--muted); margin-bottom: 2px; }
.rank-num {
  font-size: 22px;
  font-weight: 600;
  color: var(--accent);
  letter-spacing: -0.03em;
  line-height: 1;
}
.job-title-wrap { min-width: 0; }
.job-title {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.2;
}
.job-short {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.5;
  color: var(--ink-soft);
  font-family: var(--font-display);
  font-style: italic;
}
.job-fit {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
}
.stars { display: flex; gap: 2px; }
.star {
  font-size: 16px;
  color: var(--line);
}
.star.is-on { color: var(--accent); }
.fit-label { color: var(--muted); }

.job-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  padding: 5px 12px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper);
  color: var(--ink);
  font-weight: 500;
}
.chip-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px; height: 16px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
}

.job-body { display: flex; flex-direction: column; gap: 14px; }
.callout {
  padding: 14px 18px;
  border-left: 3px solid;
  border-radius: 0 4px 4px 0;
  background: var(--paper);
}
.callout p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink);
}
.callout-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}
.callout-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px; height: 16px;
  border-radius: 50%;
  font-size: 10px;
  font-weight: 700;
  line-height: 1;
}
.callout-accent {
  border-color: var(--accent);
  background: rgba(230, 74, 31, .04);
}
.callout-accent .callout-mark {
  background: var(--accent);
  color: #fff;
}
.callout-warn {
  border-color: #B89048;
  background: rgba(184, 144, 72, .06);
}
.callout-warn .callout-mark {
  background: #B89048;
  color: #fff;
}

.job-meta {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--gray-faint);
}
.job-meta p {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ink);
}
.meta-label { color: var(--muted); }
.meta-companies {
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.05em;
  color: var(--ink);
}

.job-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 16px;
  padding-top: 14px;
  border-top: 1px dashed var(--gray-faint);
}
.grid-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.grid-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 700;
}
.grid-dot {
  display: inline-block;
  width: 4px; height: 12px;
  background: var(--accent);
  border-radius: 2px;
}
.grid-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px; height: 16px;
  border-radius: 50%;
  font-size: 12px;
  font-weight: 700;
  color: #fff;
}
.pros-mark { background: #0E7C66; }
.cons-mark { background: #6b5d4f; }
.pros-label { color: #0E7C66; }
.cons-label { color: #6b5d4f; }

.grid-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.grid-list li {
  font-size: 13px;
  line-height: 1.55;
  color: var(--ink-soft);
  padding-left: 14px;
  position: relative;
}
.grid-list li::before {
  content: "·";
  position: absolute;
  left: 4px;
  color: var(--accent);
  font-weight: 700;
}
.grid-sub {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

/* ===== footer recalc ===== */
.jr-recalc {
  margin-top: 36px;
  padding-top: 24px;
  border-top: 1px solid var(--gray-faint);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 16px;
  flex-wrap: wrap;
  color: var(--muted);
}

/* ===== state card ===== */
.state-card {
  max-width: 520px;
  margin: 40px auto;
  padding: 36px 36px 32px;
  background: var(--paper);
  display: flex;
  flex-direction: column;
  gap: 14px;
  align-items: flex-start;
}
.state-title {
  font-size: 26px;
  font-weight: 600;
  letter-spacing: -0.025em;
  color: var(--ink);
  margin: 0;
  line-height: 1.15;
}
.state-title em { color: var(--accent); font-style: italic; font-weight: 400; }
.state-desc {
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0;
}

/* ===== form view ===== */
.form-back { margin-bottom: 24px; }
.form-stack { display: flex; flex-direction: column; gap: 24px; padding-bottom: 120px; }

/* banners */
.banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 18px;
  border: 1px solid var(--gray-faint);
  border-left-width: 3px;
  border-radius: 4px;
  background: var(--paper);
  margin-bottom: 24px;
}
.banner-info { border-left-color: var(--accent); }
.banner-ok { border-left-color: var(--accent); background: rgba(230, 74, 31, .04); }
.banner-warn { border-left-color: #B89048; background: rgba(184, 144, 72, .06); }
.banner-error { border-left-color: #c0392b; background: rgba(192, 57, 43, .05); }
.banner-dot {
  display: inline-block;
  width: 8px; height: 8px;
  border-radius: 50%;
  background: var(--accent);
  flex-shrink: 0;
  animation: jr-pulse 1.4s ease-in-out infinite;
}
.banner-warn .banner-dot { background: #B89048; }
.banner-error .banner-dot { background: #c0392b; animation: none; }
.banner-text {
  flex: 1;
  font-size: 11.5px;
  line-height: 1.55;
  letter-spacing: 0.06em;
  color: var(--ink);
}
.banner-row {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
}
.banner-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 12px;
  flex-wrap: wrap;
}
.banner-hint { color: var(--muted); }

/* form cards */
.form-card {
  background: var(--paper);
  border: 1px solid var(--ink);
  padding: 26px 28px 24px;
}
.form-card-head {
  display: flex;
  align-items: baseline;
  gap: 14px;
  padding-bottom: 14px;
  margin-bottom: 18px;
  border-bottom: 1px solid var(--gray-faint);
  flex-wrap: wrap;
}
.form-card-title {
  flex: 1;
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.15;
}
.form-card-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.form-card-meta { color: var(--muted); }
.form-add {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  font-weight: 700;
  background: transparent;
  color: var(--accent);
  border: 1px solid var(--accent);
  padding: 6px 14px;
  border-radius: 999px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  transition: background .2s ease, color .2s ease;
}
.form-add:hover {
  background: var(--accent);
  color: #fff;
}
.form-add span { font-size: 13px; line-height: 1; }

.form-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 14px;
}
.form-grid-full { grid-column: 1 / -1; }
@media (max-width: 760px) {
  .form-grid { grid-template-columns: 1fr; }
}

.form-empty {
  text-align: center;
  padding: 28px;
  border: 1px dashed var(--gray-faint);
  border-radius: 4px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.5;
}

.form-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.form-list-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.form-list-num {
  flex-shrink: 0;
  min-width: 28px;
  text-align: right;
}
.form-remove {
  flex-shrink: 0;
  width: 32px; height: 32px;
  border: 1px solid var(--gray-faint);
  background: transparent;
  border-radius: 4px;
  cursor: pointer;
  color: var(--muted);
  font-size: 18px;
  line-height: 1;
  transition: all .2s ease;
}
.form-remove:hover {
  border-color: #c0392b;
  color: #c0392b;
  background: rgba(192, 57, 43, .05);
}

/* ===== sticky bottom action bar (form view only) ===== */
.jr-actionbar {
  position: fixed;
  bottom: 0; left: 0; right: 0;
  z-index: 30;
  background: linear-gradient(to top, var(--bg) 0%, var(--bg) 60%, rgba(242, 237, 227, 0) 100%);
  padding: 24px 40px 20px;
  pointer-events: none;
}
.actionbar-inner {
  max-width: var(--container);
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  background: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 999px;
  box-shadow: 0 -10px 30px rgba(10, 14, 26, .08);
  pointer-events: auto;
}
.actionbar-meta {
  margin-left: auto;
  color: var(--muted);
}
.btn-lg {
  padding: 14px 28px;
  font-size: 12px;
}
.btn-spin {
  display: inline-block;
  width: 12px; height: 12px;
  border: 2px solid rgba(255, 255, 255, .35);
  border-top-color: #fff;
  border-radius: 50%;
  animation: jr-spin .8s linear infinite;
}

/* ===== reanalyze modal ===== */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, .6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.modal {
  width: 100%;
  max-width: 480px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
}
.modal-head {
  padding: 26px 28px 18px;
  border-bottom: 1px solid var(--gray-faint);
}
.modal-title {
  margin: 10px 0 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.modal-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.modal-body { padding: 18px 28px 22px; }
.modal-text {
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink);
  margin: 0 0 12px;
}
.modal-text em {
  font-family: var(--font-display);
  font-style: italic;
  color: var(--accent);
  font-weight: 500;
}
.modal-sub {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
  margin: 0;
}
.modal-foot {
  padding: 14px 28px 20px;
  border-top: 1px solid var(--gray-faint);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}
.btn-warn { background: #B89048; border-color: #B89048; color: #fff; }
.btn-warn:hover { background: var(--ink); border-color: var(--ink); }

/* ===== analyzing overlay ===== */
.analyze-mask {
  position: fixed;
  inset: 0;
  z-index: 998;
  background: rgba(10, 14, 26, .62);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.analyze-card {
  width: 100%;
  max-width: 460px;
  background: var(--bg);
  border: 1px solid var(--ink);
  padding: 36px 36px 30px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}

/* orbit 动效：核心 + 旋转环 + 公转点 */
.analyze-orbit {
  position: relative;
  width: 72px; height: 72px;
  margin-bottom: 22px;
}
.analyze-orbit-core {
  position: absolute;
  left: 50%; top: 50%;
  width: 14px; height: 14px;
  transform: translate(-50%, -50%);
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 0 6px rgba(230, 74, 31, .15);
  animation: jr-pulse 1.4s ease-in-out infinite;
}
.analyze-orbit-ring {
  position: absolute;
  inset: 6px;
  border: 1.5px solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: jr-spin 1.1s linear infinite;
}
.analyze-orbit-dot {
  position: absolute;
  left: 50%; top: -2px;
  width: 8px; height: 8px;
  margin-left: -4px;
  border-radius: 50%;
  background: var(--accent);
  transform-origin: 4px 38px;
  animation: jr-spin 1.1s linear infinite;
}

.analyze-head {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  margin-bottom: 24px;
}
.analyze-title {
  margin: 0;
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.15;
}
.analyze-title em {
  font-style: italic;
  color: var(--accent);
  font-weight: 400;
}

/* 三阶段进度 */
.analyze-stages {
  list-style: none;
  padding: 0;
  margin: 0 0 22px;
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.analyze-stage {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 16px;
  border: 1px solid var(--gray-faint);
  border-radius: 4px;
  background: var(--paper);
  text-align: left;
  transition: border-color .25s ease, background .25s ease, opacity .25s ease;
}
.analyze-stage.is-pending { opacity: .45; }
.analyze-stage.is-active {
  border-color: var(--accent);
  background: rgba(230, 74, 31, .04);
}
.analyze-stage.is-done {
  border-color: rgba(14, 124, 102, .35);
  background: rgba(14, 124, 102, .04);
}
.analyze-stage-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px; height: 28px;
  border-radius: 50%;
  border: 1px solid var(--gray-faint);
  flex-shrink: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  color: var(--muted);
}
.analyze-stage.is-active .analyze-stage-mark {
  border-color: var(--accent);
  color: var(--accent);
}
.analyze-stage.is-done .analyze-stage-mark {
  border-color: #0E7C66;
  background: #0E7C66;
  color: #fff;
}
.analyze-stage-spin {
  display: inline-block;
  width: 12px; height: 12px;
  border: 2px solid rgba(230, 74, 31, .25);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: jr-spin .8s linear infinite;
}
.analyze-stage-body { flex: 1; min-width: 0; }
.analyze-stage-label {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.2;
}
.analyze-stage.is-pending .analyze-stage-label { color: var(--muted); }
.analyze-stage-desc {
  margin: 2px 0 0;
  font-size: 10.5px;
  color: var(--muted);
}

.analyze-tip {
  margin: 0 0 14px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ink-soft);
  font-family: var(--font-display);
  font-style: italic;
  min-height: 20px;
}
.analyze-meta {
  margin: 0;
  font-size: 10.5px;
  color: var(--muted);
  letter-spacing: 0.12em;
}

/* ===== transitions ===== */
.fade-enter-active,
.fade-leave-active { transition: opacity .2s ease; }
.fade-enter-from,
.fade-leave-to { opacity: 0; }

/* ===== keyframes（jr- 前缀避免全局冲突） ===== */
@keyframes jr-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .6; transform: scale(.85); }
}
@keyframes jr-spin {
  to { transform: rotate(360deg); }
}

/* ===== 响应式：窄屏单列回退 ===== */
@media (max-width: 600px) {
  .jr-stats {
    flex-wrap: wrap;
    gap: 8px;
  }
  .jr-toolbar {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }
  .jr-toolbar .toolbar-left,
  .jr-toolbar .export-cell {
    justify-content: center;
  }
  .jr-summary {
    padding: 24px 20px;
    margin-bottom: 32px;
  }
  .reason-item {
    grid-template-columns: 1fr;
    gap: 8px;
    padding: 16px 18px;
  }
  .job-card {
    padding: 20px 18px 18px;
  }
  .job-head {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  .job-rank {
    width: 48px; height: 48px;
  }
  .job-fit {
    flex-direction: row;
    align-items: center;
    justify-content: flex-start;
  }
  .job-grid {
    grid-template-columns: 1fr;
  }
  .job-meta {
    grid-template-columns: 1fr;
  }
  .form-grid {
    grid-template-columns: 1fr;
  }
  .form-card {
    padding: 20px 18px 18px;
  }
  .jr-actionbar {
    padding: 16px 16px 12px;
  }
  .actionbar-inner {
    padding: 10px 14px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .reason-item,
  .job-card,
  .analyze-stage { transition: none; }
}
</style>
