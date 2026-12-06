<script setup lang="ts">
/**
 * SectionsPanel — v3 工作区右侧面板（设计文档 5.6）
 *
 * 由 v2 ResumeSectionsPage 适配而来。适配原则（设计文档 5.6）：
 *   - 不重写业务逻辑，保留 resumeStore + sections API + SectionChatPanel 集成
 *   - 移除 v2 TopBar 与全屏 hero（由 PanelShell 头部承担）
 *   - 移除右侧浮动目录 rail（与工作区 RightEdgeSidebar 冲突；
 *     左栏列表本身已可滚动，rail 在面板内冗余）
 *   - 2 栏布局（段落列表 + 内联聊天）填满面板高度，
 *     聊天 footer 贴底，左栏内部滚动
 *   - 详情弹窗、关注点列表、原始文本折叠保留
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import axios from 'axios'
import { useAuthStore } from '@/stores/auth'
import { useResumeStore } from '@/stores/resume'
import PanelShell from './PanelShell.vue'
import SectionChatPanel from './SectionChatPanel.vue'

const API_BASE = '/api/v1'
const router = useRouter()
const auth = useAuthStore()
const resumeStore = useResumeStore()

const loading = ref(false)
const errorMsg = ref('')
const sections = ref<SectionRow[]>([])
const selectedSectionId = ref<string | null>(null)
const detailSectionId = ref<string | null>(null)

interface FocusPoint {
  id: string
  point_text: string
  point_type: string
  source_quote: string | null
  order: number
}
interface SectionRow {
  id: string
  section_type: string
  category: string | null
  raw_text: string
  analysis_text: string
  focus_count: number
  order: number
  focus_points: FocusPoint[]
}

const SECTION_TYPE_LABEL: Record<string, string> = {
  PERSONAL_INFO: '个人信息',
  EDUCATION: '教育背景',
  TECH_STACK: '技术栈',
  INTERNSHIP: '实习经历',
  PROJECT: '项目经历',
  CERTIFICATE: '证书',
  AWARD: '荣誉',
  SKILL: '技能',
  EXPERIENCE: '经验',
  OTHER: '其他',
}

const SECTION_TYPE_EN: Record<string, string> = {
  PERSONAL_INFO: 'Personal',
  EDUCATION: 'Education',
  TECH_STACK: 'Tech Stack',
  INTERNSHIP: 'Internship',
  PROJECT: 'Project',
  CERTIFICATE: 'Certificate',
  AWARD: 'Award',
  SKILL: 'Skill',
  EXPERIENCE: 'Experience',
  OTHER: 'Other',
}

function sectionLabel(t: string): string {
  return SECTION_TYPE_LABEL[t] || t
}
function sectionEn(t: string): string {
  return SECTION_TYPE_EN[t] || t
}

const myResume = computed(() => resumeStore.resumes[0] ?? null)
const selectedSection = computed(
  () => sections.value.find((s) => s.id === selectedSectionId.value) ?? null,
)
const detailSection = computed(
  () => sections.value.find((s) => s.id === detailSectionId.value) ?? null,
)

const stats = computed(() => {
  const totalFocus = sections.value.reduce((acc, s) => acc + (s.focus_count ?? 0), 0)
  return {
    count: sections.value.length,
    focus: totalFocus,
    locked: sections.value.length === 0,
  }
})

async function loadSections() {
  if (!myResume.value) return
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await axios.get(`${API_BASE}/resumes/${myResume.value.id}/sections`, {
      headers: { Authorization: `Bearer ${auth.token}` },
    })
    sections.value = res.data
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.message || e?.message || '加载 section 失败'
  } finally {
    loading.value = false
  }
}

function selectSection(id: string) {
  selectedSectionId.value = id
}

function openDetail(id: string, e: Event) {
  e.stopPropagation()
  detailSectionId.value = id
}

function closeDetail() {
  detailSectionId.value = null
}

function goCanvas() {
  router.push('/canvas')
}

onMounted(async () => {
  if (!resumeStore.checked) {
    try {
      await resumeStore.fetchMyResumes()
    } catch {
      /* 401 由全局拦截器处理 */
    }
  }
  await loadSections()
})

watch(
  () => myResume.value?.id,
  async (newId, oldId) => {
    if (newId && newId !== oldId) await loadSections()
  },
)

// 当 sections 加载完成后，默认选中第一段（避免进入面板时空白聊天区）
watch(
  sections,
  (list) => {
    if (list.length > 0 && !selectedSectionId.value) {
      nextTick(() => {
        if (!selectedSectionId.value) selectedSectionId.value = list[0].id
      })
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  // 重置选中状态，避免下次进入面板时残留旧选择
  selectedSectionId.value = null
})
</script>

<template>
  <PanelShell
    title="简历分析"
    subtitle="Resume Sections · 段落深度解析"
    index-label="§ 01"
    back-to="/workspace"
    :body-fill="true"
  >
    <template #header-actions>
      <div class="sp-stats">
        <span class="sp-stat">
          <span class="mono-tag sp-stat-label">段落</span>
          <span class="sp-stat-val">{{ String(stats.count).padStart(2, '0') }}</span>
        </span>
        <span class="sp-stat">
          <span class="mono-tag sp-stat-label">关注点</span>
          <span class="sp-stat-val">{{ stats.focus }}</span>
        </span>
        <button class="sp-canvas-btn" type="button" @click="goCanvas">
          画布 <span class="arrow">↗</span>
        </button>
      </div>
    </template>

    <!-- ===== 状态分支（无简历 / 加载 / 错误 / 空） ===== -->
    <section v-if="!loading && !myResume" class="sp-state">
      <div class="sp-state-card">
        <span class="mono-tag sp-state-tag">§ Notice</span>
        <h3 class="sp-state-title">尚未上传 <em>简历</em></h3>
        <p class="sp-state-desc">
          你还没有上传简历，无法查看 section 分析结果。<br />
          先去上传一份 Word/PDF 简历，让 AI 帮你拆解段落。
        </p>
        <button class="btn btn-primary" @click="router.push('/upload')">
          去上传简历 <span class="arrow">↑</span>
        </button>
      </div>
    </section>

    <section v-else-if="loading" class="sp-state">
      <div class="sp-state-card">
        <span class="mono-tag sp-state-tag">§ Loading</span>
        <h3 class="sp-state-title">正在 <em>解析</em></h3>
        <p class="sp-state-desc">
          <span class="loading-dot"></span>
          正在加载 section 列表…
        </p>
      </div>
    </section>

    <section v-else-if="errorMsg" class="sp-state">
      <div class="sp-state-card is-error">
        <span class="mono-tag sp-state-tag">§ Error</span>
        <h3 class="sp-state-title">加载 <em>失败</em></h3>
        <p class="sp-state-desc">加载失败：{{ errorMsg }}</p>
        <button class="btn btn-primary" @click="loadSections">
          重试 <span class="arrow">↻</span>
        </button>
      </div>
    </section>

    <section v-else-if="sections.length === 0" class="sp-state">
      <div class="sp-state-card">
        <span class="mono-tag sp-state-tag">§ Empty</span>
        <h3 class="sp-state-title">暂无 <em>section</em></h3>
        <p class="sp-state-desc">
          这份简历还没有 section 分析结果。<br />
          打开画布完成一次"画框 → 重构 → 深度分析"流程后，这里会出现内容。
        </p>
        <button class="btn btn-primary" @click="goCanvas">
          打开画布 <span class="arrow">→</span>
        </button>
      </div>
    </section>

    <!-- ===== 2 栏主区：段落列表 + 内联聊天 ===== -->
    <main v-else class="sp-main">
      <!-- 左：段落列表 -->
      <section class="sp-list-pane">
        <div class="sp-list-head">
          <span class="mono-tag sp-list-tag">§ Sections</span>
          <span class="mono-tag sp-list-count">{{ stats.count }} 段</span>
        </div>

        <div class="sp-list">
          <button
            v-for="section in sections"
            :key="section.id"
            type="button"
            class="sp-card"
            :class="{ 'is-active': selectedSectionId === section.id }"
            @click="selectSection(section.id)"
          >
            <header class="sp-card-head">
              <span class="mono-tag sp-card-num">§ {{ String(section.order + 1).padStart(2, '0') }}</span>
              <span class="mono-tag sp-card-type">{{ sectionEn(section.section_type) }}</span>
            </header>

            <h4 class="sp-card-title">{{ sectionLabel(section.section_type) }}</h4>

            <p class="sp-card-excerpt">
              {{
                (section.raw_text || section.analysis_text || '（暂无内容）').slice(0, 80)
              }}<span
                v-if="(section.raw_text || section.analysis_text || '').length > 80"
                >…</span
              >
            </p>

            <footer class="sp-card-foot">
              <span class="mono-tag sp-card-focus">
                <span class="dot"></span>
                {{ section.focus_count }} 关注点
              </span>
              <button
                type="button"
                class="sp-card-detail"
                @click="openDetail(section.id, $event)"
              >
                详情 <span class="arrow">↗</span>
              </button>
            </footer>

            <span class="sp-card-marker"></span>
          </button>
        </div>
      </section>

      <!-- 右：内联聊天（贴底 footer） -->
      <section class="sp-chat-pane">
        <div v-if="!selectedSectionId" class="sp-chat-empty">
          <span class="mono-tag sp-chat-tag">§ Tip</span>
          <p class="empty-title">从左侧选择一个 <em>section</em></p>
          <p class="empty-sub">AI 会基于该 section 的分析文本与简历内容回答问题。</p>
        </div>

        <SectionChatPanel
          v-else
          :open="true"
          :section-id="selectedSectionId"
          :section-type="selectedSection?.section_type ?? ''"
          :section-label="selectedSection ? sectionLabel(selectedSection.section_type) : ''"
          :focus-points="selectedSection?.focus_points ?? []"
          mode="inline"
        />
      </section>
    </main>

    <!-- ===== 详情弹窗（关注点列表 + 原始文本） ===== -->
    <Teleport to="body">
      <Transition name="fade">
        <div v-if="detailSection" class="modal-mask" @click.self="closeDetail">
          <div class="modal sticker-sm">
            <header class="modal-head">
              <div class="modal-head-top">
                <span class="mono-tag modal-tag">§ {{ detailSection.section_type }}</span>
                <span class="mono-tag modal-meta">
                  #{{ String(detailSection.order + 1).padStart(2, '0') }} ·
                  {{ detailSection.focus_count }} 个关注点
                </span>
              </div>
              <h2 class="modal-title font-display">
                {{ sectionLabel(detailSection.section_type) }} <em>· 关注点详情</em>
              </h2>
            </header>

            <div class="modal-body">
              <div v-if="detailSection.focus_points?.length">
                <div class="modal-sub">
                  <span class="mono-tag">关注点 · {{ detailSection.focus_points.length }}</span>
                  <span class="mono-tag">按提取顺序</span>
                </div>

                <ul class="focus-list">
                  <li
                    v-for="(fp, idx) in detailSection.focus_points"
                    :key="fp.id"
                    class="focus-item"
                  >
                    <div class="focus-head">
                      <span class="mono-tag focus-num">{{ String(idx + 1).padStart(2, '0') }}</span>
                      <span class="mono-tag focus-type">{{ fp.point_type || 'fact' }}</span>
                    </div>
                    <p class="focus-text">{{ fp.point_text }}</p>
                    <p
                      v-if="fp.source_quote && fp.source_quote.trim() !== fp.point_text.trim()"
                      class="focus-quote"
                    >
                      <span class="qmark">"</span>{{ fp.source_quote }}
                    </p>
                  </li>
                </ul>
              </div>

              <div v-else class="modal-empty mono-tag">这部分还没有提取出关注点。</div>

              <details v-if="detailSection.raw_text" class="raw-details">
                <summary class="mono-tag">
                  <span class="caret">›</span>
                  查看原始文本
                </summary>
                <pre class="raw-text">{{ detailSection.raw_text }}</pre>
              </details>
            </div>

            <footer class="modal-foot">
              <button class="btn btn-ghost" @click="closeDetail">关闭</button>
              <button
                class="btn btn-primary"
                @click="selectSection(detailSection.id); closeDetail()"
              >
                打开聊天 <span class="arrow">→</span>
              </button>
            </footer>

            <button class="modal-close" aria-label="关闭" @click="closeDetail">×</button>
          </div>
        </div>
      </Transition>
    </Teleport>
  </PanelShell>
</template>

<style scoped>
/* ===== 顶栏右侧统计区 ===== */
.sp-stats {
  display: inline-flex;
  align-items: center;
  gap: 14px;
}
.sp-stat {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper-warm);
}
.sp-stat-label {
  color: var(--gray-mid);
  font-size: 10px;
  letter-spacing: 0.15em;
}
.sp-stat-val {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
}
.sp-canvas-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 6px 12px;
  border: 1px solid var(--gray-faint);
  border-radius: 999px;
  background: var(--paper);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.18s;
}
.sp-canvas-btn:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.sp-canvas-btn .arrow {
  font-family: var(--font-display);
}

/* ===== 状态分支（无简历 / 加载 / 错误 / 空） ===== */
.sp-state {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px;
  overflow-y: auto;
}
.sp-state-card {
  width: 100%;
  max-width: 480px;
  padding: 32px 32px 28px;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  display: flex;
  flex-direction: column;
  gap: 12px;
  align-items: flex-start;
}
.sp-state-card.is-error {
  border-color: var(--accent);
}
.sp-state-tag {
  color: var(--accent);
  font-size: 10.5px;
  letter-spacing: 0.2em;
}
.sp-state-title {
  font-family: var(--font-serif-cn);
  font-size: 24px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--ink);
  margin: 0;
  line-height: 1.15;
}
.sp-state-title em {
  color: var(--accent);
  font-style: italic;
  font-weight: 400;
}
.sp-state-desc {
  font-family: var(--font-body);
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0 0 8px;
}
.loading-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  margin-right: 6px;
  vertical-align: middle;
  animation: sp-pulse 1.2s ease-in-out infinite;
}
@keyframes sp-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(0.8); }
}

/* ===== 2 栏主区 ===== */
.sp-main {
  flex: 1;
  display: grid;
  grid-template-columns: minmax(260px, 1fr) 1.6fr;
  gap: 0;
  min-height: 0;
  border-top: 1px solid var(--gray-faint);
  background: var(--paper);
}
@media (max-width: 980px) {
  .sp-main {
    grid-template-columns: 1fr;
    grid-template-rows: auto 1fr;
  }
}

/* —— 左：段落列表 —— */
.sp-list-pane {
  border-right: 1px solid var(--gray-faint);
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}
@media (max-width: 980px) {
  .sp-list-pane {
    border-right: none;
    border-bottom: 1px solid var(--gray-faint);
    max-height: 240px;
  }
}
.sp-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px 12px;
  border-bottom: 1px solid var(--gray-faint);
  background: var(--paper-warm);
  flex-shrink: 0;
}
.sp-list-tag {
  color: var(--accent);
  font-size: 10.5px;
  letter-spacing: 0.2em;
  font-weight: 700;
}
.sp-list-count {
  color: var(--gray-mid);
  font-size: 10.5px;
  letter-spacing: 0.15em;
}

.sp-list {
  flex: 1;
  overflow-y: auto;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sp-card {
  position: relative;
  text-align: left;
  background: var(--paper);
  border: 1px solid var(--gray-faint);
  padding: 14px 16px 12px;
  cursor: pointer;
  transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease,
    background 0.2s ease;
  display: flex;
  flex-direction: column;
  gap: 7px;
  width: 100%;
  border-radius: var(--r-sm);
}
.sp-card:hover {
  border-color: var(--ink);
  transform: translate(-1px, -1px);
  box-shadow: 4px 4px 0 var(--ink);
}
.sp-card.is-active {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: 4px 4px 0 var(--accent);
}
.sp-card-marker {
  position: absolute;
  left: -1px;
  top: 14px;
  bottom: 14px;
  width: 3px;
  background: transparent;
  border-radius: 2px;
  transition: background 0.2s ease;
}
.sp-card.is-active .sp-card-marker {
  background: var(--accent);
}

.sp-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.sp-card-num {
  font-weight: 700;
  color: var(--accent);
  font-size: 10px;
  letter-spacing: 0.18em;
}
.sp-card-type {
  color: var(--gray-mid);
  font-size: 9.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.sp-card-title {
  font-family: var(--font-serif-cn);
  font-size: 15.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--ink);
  margin: 0;
  line-height: 1.2;
}

.sp-card-excerpt {
  font-family: var(--font-body);
  font-size: 12px;
  line-height: 1.55;
  color: var(--ink-soft);
  margin: 0;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.sp-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 7px;
  border-top: 1px dashed var(--gray-faint);
}
.sp-card-focus {
  color: var(--ink);
  font-size: 10px;
  letter-spacing: 0.12em;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.sp-card-focus .dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent);
}
.sp-card-detail {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  background: transparent;
  border: none;
  cursor: pointer;
  padding: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  color: var(--accent);
}
.sp-card-detail:hover {
  text-decoration: underline;
}

/* —— 右：内联聊天（深色控制台） —— */
.sp-chat-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #0f141f;
  color: rgba(232, 225, 210, 0.85);
  overflow: hidden;
}
/* 让 SectionChatPanel(inline 模式) 撑满右栏，footer 贴底 */
.sp-chat-pane :deep(> div) {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

/* ===== SectionChatPanel / PanelBody 深色控制台覆盖 =====
   组件原本是黑底荧光绿 + 各种 text-zinc-* 类。在 #0F141F 深色
   控制台里要让前景清晰可读：文字米白、边框半透明白、气泡半透明白、
   荧光绿/蓝色统一换暖橙。错误红保持。 */
.sp-chat-pane :deep(.border-white\/10) { border-color: rgba(232, 225, 210, 0.12) !important; }
.sp-chat-pane :deep(.border-white\/15) { border-color: rgba(232, 225, 210, 0.18) !important; }
.sp-chat-pane :deep(.border-white\/30) { border-color: rgba(232, 225, 210, 0.28) !important; }
.sp-chat-pane :deep(.hover\:border-white\/30:hover) { border-color: rgba(232, 225, 210, 0.32) !important; }
.sp-chat-pane :deep(.text-\[\#00ffcc\]),
.sp-chat-pane :deep(.text-\[\#00ffcc\]\/90),
.sp-chat-pane :deep(.text-\[\#00ffcc\]\/80) {
  color: var(--accent) !important;
}
.sp-chat-pane :deep(.border-\[\#00ffcc\]\/25),
.sp-chat-pane :deep(.border-\[\#00ffcc\]\/30),
.sp-chat-pane :deep(.border-\[\#00ffcc\]\/40),
.sp-chat-pane :deep(.border-\[\#00ffcc\]\/50),
.sp-chat-pane :deep(.border-\[\#00ffcc\]\/60) {
  border-color: rgba(230, 74, 31, 0.45) !important;
}
.sp-chat-pane :deep(.bg-\[\#00ffcc\]\/\[0\.04\]) { background-color: rgba(230, 74, 31, 0.06) !important; }
.sp-chat-pane :deep(.bg-\[\#00ffcc\]\/10) { background-color: rgba(230, 74, 31, 0.12) !important; }
.sp-chat-pane :deep(.bg-\[\#00ffcc\]\/15) { background-color: rgba(230, 74, 31, 0.18) !important; }
.sp-chat-pane :deep(.bg-\[\#00ffcc\]\/20) { background-color: rgba(230, 74, 31, 0.22) !important; }
.sp-chat-pane :deep(.hover\:bg-\[\#00ffcc\]\/10:hover),
.sp-chat-pane :deep(.hover\:bg-\[\#00ffcc\]\/15:hover),
.sp-chat-pane :deep(.hover\:bg-\[\#00ffcc\]\/\[0\.06\]:hover) {
  background-color: rgba(230, 74, 31, 0.14) !important;
}
.sp-chat-pane :deep(.hover\:text-\[\#00ffcc\]:hover),
.sp-chat-pane :deep(.hover\:border-\[\#00ffcc\]\/40:hover),
.sp-chat-pane :deep(.hover\:border-\[\#00ffcc\]\/60:hover) {
  color: var(--accent) !important;
  border-color: rgba(230, 74, 31, 0.55) !important;
}
.sp-chat-pane :deep(.bg-\[\#00ffcc\]) { background-color: var(--accent) !important; }
.sp-chat-pane :deep(.text-zinc-100) { color: #f2ede3 !important; }
.sp-chat-pane :deep(.text-zinc-200) { color: rgba(232, 225, 210, 0.92) !important; }
.sp-chat-pane :deep(.text-zinc-300) { color: rgba(232, 225, 210, 0.82) !important; }
.sp-chat-pane :deep(.text-zinc-400) { color: rgba(232, 225, 210, 0.68) !important; }
.sp-chat-pane :deep(.text-zinc-500) { color: rgba(232, 225, 210, 0.55) !important; }
.sp-chat-pane :deep(.text-zinc-600) { color: rgba(232, 225, 210, 0.45) !important; }
.sp-chat-pane :deep(.hover\:text-white:hover),
.sp-chat-pane :deep(.hover\:text-zinc-100:hover) { color: #f2ede3 !important; }
.sp-chat-pane :deep(.bg-zinc-900\/60) { background-color: rgba(255, 255, 255, 0.04) !important; }
.sp-chat-pane :deep(.bg-zinc-950\/95) { background-color: rgba(15, 20, 31, 0.9) !important; }
.sp-chat-pane :deep(.bg-white\/\[0\.04\]) { background-color: rgba(232, 225, 210, 0.04) !important; }
.sp-chat-pane :deep(.bg-white\/\[0\.03\]) { background-color: rgba(232, 225, 210, 0.03) !important; }
.sp-chat-pane :deep(.hover\:bg-white\/5:hover) { background-color: rgba(232, 225, 210, 0.08) !important; }
.sp-chat-pane :deep(.chat-md-body strong) { color: #f2ede3 !important; }
.sp-chat-pane :deep(.chat-md-body em) { color: rgba(232, 225, 210, 0.85) !important; }
.sp-chat-pane :deep(.chat-md-body code) { color: var(--accent); }

.sp-chat-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px;
  text-align: center;
  gap: 8px;
}
.sp-chat-tag {
  color: var(--accent);
  font-size: 10.5px;
  letter-spacing: 0.2em;
}
.sp-chat-empty .empty-title {
  font-family: var(--font-serif-cn);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: #f2ede3;
  margin: 8px 0 0;
}
.sp-chat-empty .empty-title em {
  font-style: italic;
  color: var(--accent);
  font-weight: 400;
}
.sp-chat-empty .empty-sub {
  font-family: var(--font-body);
  font-size: 13px;
  color: rgba(232, 225, 210, 0.55);
  max-width: 320px;
  margin: 0;
}

/* ===== 详情弹窗 ===== */
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, 0.6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.modal {
  position: relative;
  width: 100%;
  max-width: 620px;
  max-height: 85vh;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.modal-close {
  position: absolute;
  top: 14px;
  right: 14px;
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 999px;
  cursor: pointer;
  color: var(--ink);
  font-size: 18px;
  line-height: 1;
  transition: all 0.2s ease;
}
.modal-close:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}
.modal-head {
  padding: 26px 30px 20px;
  border-bottom: 1px solid var(--line);
}
.modal-head-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.modal-tag {
  color: var(--accent);
  font-size: 10.5px;
  letter-spacing: 0.2em;
  font-weight: 700;
}
.modal-meta {
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.15em;
}
.modal-title {
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: 0;
  line-height: 1.15;
}
.modal-title em {
  font-style: italic;
  color: var(--accent);
  font-weight: 400;
}

.modal-body {
  flex: 1;
  overflow-y: auto;
  padding: 20px 30px;
}
.modal-sub {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--line);
}
.modal-sub .mono-tag {
  color: var(--ink);
  font-size: 10.5px;
  letter-spacing: 0.18em;
}
.modal-sub .mono-tag:last-child {
  color: var(--muted);
}

.focus-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.focus-item {
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--bg);
  transition: border-color 0.2s ease;
}
.focus-item:hover {
  border-color: var(--accent);
}
.focus-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.focus-num {
  font-weight: 700;
  color: var(--accent);
  font-size: 10.5px;
  letter-spacing: 0.18em;
}
.focus-type {
  color: var(--muted);
  font-size: 10px;
  letter-spacing: 0.15em;
}
.focus-text {
  font-family: var(--font-body);
  font-size: 14px;
  line-height: 1.55;
  color: var(--ink);
  margin: 0 0 6px;
}
.focus-quote {
  font-size: 12.5px;
  font-style: italic;
  color: var(--ink-soft);
  border-left: 2px solid var(--line);
  padding-left: 12px;
  margin: 6px 0 0;
  line-height: 1.55;
}
.focus-quote .qmark {
  font-family: var(--font-display);
  color: var(--accent);
  margin-right: 2px;
}

.modal-empty {
  text-align: center;
  padding: 40px;
  color: var(--muted);
}

.raw-details {
  margin-top: 20px;
  padding-top: 18px;
  border-top: 1px dashed var(--line);
}
.raw-details summary {
  cursor: pointer;
  list-style: none;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  user-select: none;
}
.raw-details summary::-webkit-details-marker {
  display: none;
}
.raw-details summary .caret {
  display: inline-block;
  width: 16px;
  height: 16px;
  text-align: center;
  line-height: 14px;
  border: 1px solid var(--line);
  border-radius: 3px;
  font-size: 11px;
  transition: transform 0.2s ease;
}
.raw-details[open] summary .caret {
  transform: rotate(90deg);
}
.raw-details summary:hover {
  color: var(--ink);
}
.raw-text {
  margin: 12px 0 0;
  padding: 14px 16px;
  background: var(--bg-deep);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--ink-soft);
  white-space: pre-wrap;
  word-break: break-word;
}

.modal-foot {
  padding: 16px 30px;
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  background: var(--bg);
}

/* —— 过渡 —— */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

/* —— 滚动条 —— */
.sp-list::-webkit-scrollbar,
.modal-body::-webkit-scrollbar {
  width: 6px;
}
.sp-list::-webkit-scrollbar-thumb,
.modal-body::-webkit-scrollbar-thumb {
  background: rgba(184, 144, 72, 0.3);
  border-radius: 999px;
}
.sp-list::-webkit-scrollbar-thumb:hover,
.modal-body::-webkit-scrollbar-thumb:hover {
  background: rgba(230, 74, 31, 0.5);
}
.sp-list,
.modal-body {
  scrollbar-width: thin;
  scrollbar-color: rgba(184, 144, 72, 0.3) transparent;
}
</style>
