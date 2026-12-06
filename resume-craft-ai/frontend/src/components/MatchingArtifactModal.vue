<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import axios from 'axios'
import { renderMarkdown } from '@/utils/markdown'

type ArtifactKind = 'guide' | 'pack'

interface GuideDetail {
  id: string
  company_name: string | null
  position_title: string | null
  content_markdown: string | null
  status: string
}

interface PackDetail {
  id: string
  company_name: string | null
  position_title: string | null
  version_label: string
  status: string
  pack: {
    basic?: Record<string, unknown>
    education?: Array<Record<string, unknown>>
    awards?: string
    socials?: Array<Record<string, unknown>>
    experience?: Array<Record<string, unknown>>
    self_evaluation?: string
    extra_fields?: Array<{ label?: string; value?: string }>
  }
}

const props = defineProps<{
  open: boolean
  kind: ArtifactKind
  artifactId: string | null
}>()

const emit = defineEmits<{ close: [] }>()

const loading = ref(false)
const error = ref('')
const guide = ref<GuideDetail | null>(null)
const pack = ref<PackDetail | null>(null)
const exporting = ref<'docx' | 'pdf' | null>(null)
const copied = ref(false)

const title = computed(() => props.kind === 'guide' ? '面试指南' : '岗位网申包')
const subtitle = computed(() => {
  const item = props.kind === 'guide' ? guide.value : pack.value
  if (!item) return ''
  return [item.company_name, item.position_title].filter(Boolean).join(' · ')
})
const guideHtml = computed(() => renderMarkdown(guide.value?.content_markdown || ''))

const basicLabels: Record<string, string> = {
  name: '姓名', gender: '性别', birth: '出生日期', phone: '手机号', email: '邮箱',
  location: '所在地', hukou: '户口', politics: '政治面貌', nationality: '民族', hometown: '籍贯',
  school: '学校', degree: '学历', major: '专业', major_courses: '主修课程', gpa: 'GPA',
  start: '开始时间', end: '结束时间', company: '公司 / 项目', title: '职位 / 角色',
  desc: '经历描述', type: '类型', platform: '平台', account: '账号', url: '链接',
}

function displayValue(value: unknown): string {
  if (value == null || value === '') return '—'
  if (Array.isArray(value)) return value.map(displayValue).join('、') || '—'
  if (typeof value === 'object') return Object.values(value as Record<string, unknown>).map(displayValue).filter((v) => v !== '—').join(' · ') || '—'
  return String(value)
}

function fieldLabel(key: string): string {
  return basicLabels[key] || key.split('_').join(' ')
}

async function load() {
  if (!props.open || !props.artifactId) return
  loading.value = true
  error.value = ''
  guide.value = null
  pack.value = null
  try {
    if (props.kind === 'guide') {
      const { data } = await axios.get<GuideDetail>(`/api/v1/interview-guides/${props.artifactId}`)
      guide.value = data
    } else {
      const { data } = await axios.get<PackDetail>(`/api/v1/application-packs/${props.artifactId}`)
      pack.value = data
    }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { message?: string; detail?: string } } }
    error.value = err.response?.data?.message || err.response?.data?.detail || '加载结果失败'
  } finally {
    loading.value = false
  }
}

watch(() => [props.open, props.kind, props.artifactId] as const, load, { immediate: true })

function close() {
  emit('close')
}

async function exportGuide(format: 'docx' | 'pdf') {
  if (!props.artifactId || exporting.value) return
  exporting.value = format
  error.value = ''
  try {
    const { data } = await axios.get<{ url: string; filename: string }>(
      `/api/v1/interview-guides/${props.artifactId}/export`,
      { params: { format } },
    )
    const link = document.createElement('a')
    link.href = data.url
    link.download = data.filename || `interview-guide.${format}`
    link.rel = 'noopener'
    link.click()
  } catch {
    error.value = '导出失败，请稍后重试'
  } finally {
    exporting.value = null
  }
}

async function copyPack() {
  if (!pack.value?.pack) return
  try {
    await navigator.clipboard.writeText(JSON.stringify(pack.value.pack, null, 2))
    copied.value = true
    window.setTimeout(() => { copied.value = false }, 1600)
  } catch {
    error.value = '复制失败，请检查浏览器剪贴板权限'
  }
}
</script>

<template>
  <Teleport to="body">
    <Transition name="mam-fade">
      <div v-if="open" class="mam-mask" role="dialog" aria-modal="true" @click.self="close">
        <section class="mam-dialog">
          <header class="mam-head">
            <div>
              <h2>{{ title }}</h2>
              <p v-if="subtitle">{{ subtitle }}</p>
            </div>
            <button type="button" class="mam-close" aria-label="关闭" @click="close">×</button>
          </header>

          <main class="mam-body">
            <div v-if="loading" class="mam-state">正在加载…</div>
            <div v-else-if="error && !guide && !pack" class="mam-state mam-error">{{ error }}</div>

            <article v-else-if="kind === 'guide' && guide" class="mam-guide" v-html="guideHtml"></article>

            <div v-else-if="kind === 'pack' && pack" class="mam-pack">
              <section v-if="Object.keys(pack.pack.basic || {}).length" class="mam-section">
                <h3>基本信息</h3>
                <dl class="mam-grid">
                  <template v-for="(value, key) in pack.pack.basic" :key="key">
                    <dt>{{ fieldLabel(String(key)) }}</dt><dd>{{ displayValue(value) }}</dd>
                  </template>
                </dl>
              </section>

              <section v-if="pack.pack.education?.length" class="mam-section">
                <h3>教育经历</h3>
                <div v-for="(item, index) in pack.pack.education" :key="index" class="mam-record">
                  <p v-for="(value, key) in item" :key="key"><b>{{ fieldLabel(String(key)) }}</b>{{ displayValue(value) }}</p>
                </div>
              </section>

              <section v-if="pack.pack.experience?.length" class="mam-section">
                <h3>工作 / 实习 / 项目经历</h3>
                <div v-for="(item, index) in pack.pack.experience" :key="index" class="mam-record">
                  <p v-for="(value, key) in item" :key="key"><b>{{ fieldLabel(String(key)) }}</b>{{ displayValue(value) }}</p>
                </div>
              </section>

              <section v-if="pack.pack.awards" class="mam-section">
                <h3>奖项</h3><p class="mam-text">{{ pack.pack.awards }}</p>
              </section>
              <section v-if="pack.pack.socials?.length" class="mam-section">
                <h3>社交账号</h3>
                <div v-for="(item, index) in pack.pack.socials" :key="index" class="mam-record compact">
                  <p v-for="(value, key) in item" :key="key"><b>{{ fieldLabel(String(key)) }}</b>{{ displayValue(value) }}</p>
                </div>
              </section>
              <section v-if="pack.pack.self_evaluation" class="mam-section">
                <h3>自我评价</h3><p class="mam-text">{{ pack.pack.self_evaluation }}</p>
              </section>
              <section v-if="pack.pack.extra_fields?.length" class="mam-section">
                <h3>其他网申字段</h3>
                <dl class="mam-grid">
                  <template v-for="(item, index) in pack.pack.extra_fields" :key="index">
                    <dt>{{ item.label || '未命名字段' }}</dt><dd>{{ item.value || '—' }}</dd>
                  </template>
                </dl>
              </section>
            </div>
          </main>

          <footer v-if="!loading && (guide || pack)" class="mam-foot">
            <span v-if="error" class="mam-foot-error">{{ error }}</span>
            <template v-if="kind === 'guide'">
              <button type="button" :disabled="!!exporting" @click="exportGuide('docx')">{{ exporting === 'docx' ? '导出中…' : '导出 Word' }}</button>
              <button type="button" :disabled="!!exporting" @click="exportGuide('pdf')">{{ exporting === 'pdf' ? '导出中…' : '导出 PDF' }}</button>
            </template>
            <button v-else type="button" @click="copyPack">{{ copied ? '已复制' : '复制全部字段' }}</button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.mam-mask { position: fixed; inset: 0; z-index: 2200; display: grid; place-items: center; padding: 28px; background: rgba(24, 22, 20, .5); backdrop-filter: blur(3px); }
.mam-dialog { width: min(900px, 94vw); max-height: 88vh; display: flex; flex-direction: column; overflow: hidden; border: 1px solid var(--gray-faint); border-radius: 16px; background: var(--paper); box-shadow: 0 24px 70px rgba(0,0,0,.22); }
.mam-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; padding: 20px 24px 16px; border-bottom: 1px solid var(--gray-faint); }
.mam-head h2 { margin: 0; font-family: var(--font-serif-cn); font-size: 21px; color: var(--ink); }
.mam-head p { margin: 6px 0 0; color: var(--muted); font-size: 12px; }
.mam-close { border: 0; background: transparent; color: var(--muted); font-size: 26px; line-height: 1; cursor: pointer; }
.mam-body { min-height: 260px; overflow: auto; padding: 22px 26px 32px; }
.mam-state { display: grid; min-height: 260px; place-items: center; color: var(--muted); }
.mam-error, .mam-foot-error { color: #b42318; }
.mam-guide { color: var(--ink); font-size: 14px; line-height: 1.8; }
.mam-guide :deep(h1), .mam-guide :deep(h2), .mam-guide :deep(h3) { font-family: var(--font-serif-cn); }
.mam-guide :deep(h1) { font-size: 24px; }
.mam-guide :deep(h2) { margin-top: 26px; font-size: 19px; border-bottom: 1px solid var(--gray-faint); padding-bottom: 7px; }
.mam-guide :deep(h3) { margin-top: 20px; font-size: 16px; }
.mam-pack { display: grid; gap: 16px; }
.mam-section { padding: 16px 18px; border: 1px solid var(--gray-faint); border-radius: 10px; background: var(--bg); }
.mam-section h3 { margin: 0 0 12px; font-family: var(--font-serif-cn); font-size: 15px; color: var(--ink); }
.mam-grid { display: grid; grid-template-columns: 120px 1fr 120px 1fr; gap: 9px 12px; margin: 0; font-size: 12px; }
.mam-grid dt { color: var(--muted); }.mam-grid dd { margin: 0; color: var(--ink); overflow-wrap: anywhere; }
.mam-record { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 16px; padding: 12px 0; border-top: 1px dashed var(--gray-faint); }
.mam-record:first-of-type { border-top: 0; padding-top: 0; }.mam-record:last-child { padding-bottom: 0; }
.mam-record p { margin: 0; font-size: 12px; line-height: 1.6; }.mam-record b { display: inline-block; min-width: 74px; margin-right: 8px; color: var(--muted); font-weight: 500; }
.mam-text { margin: 0; white-space: pre-wrap; color: var(--ink); font-size: 13px; line-height: 1.75; }
.mam-foot { display: flex; justify-content: flex-end; align-items: center; gap: 10px; padding: 14px 24px; border-top: 1px solid var(--gray-faint); }
.mam-foot-error { margin-right: auto; font-size: 12px; }.mam-foot button { padding: 8px 14px; border: 1px solid var(--gray-faint); border-radius: 7px; background: var(--paper); color: var(--ink); cursor: pointer; }.mam-foot button:hover:not(:disabled) { border-color: var(--ink); background: var(--ink); color: var(--paper); }.mam-foot button:disabled { opacity: .55; cursor: wait; }
.mam-fade-enter-active, .mam-fade-leave-active { transition: opacity .18s ease; }.mam-fade-enter-from, .mam-fade-leave-to { opacity: 0; }
@media (max-width: 720px) { .mam-mask { padding: 10px; }.mam-dialog { width: 100%; max-height: 94vh; }.mam-grid { grid-template-columns: 100px 1fr; }.mam-record { grid-template-columns: 1fr; } }
</style>
