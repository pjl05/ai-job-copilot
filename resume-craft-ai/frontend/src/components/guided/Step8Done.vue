<script setup lang="ts">
/**
 * Step8Done —— 生成 & 导出
 * --------------------------------------------------------------
 * 点击「生成简历」→ POST /generate（LLM 整合润色 → docx → PDF/PNG → 入库 → 锁定）。
 * 生成后展示 PNG 预览 + 下载链接（docx / pdf），并 emit('generated', resumeId)
 * 通知父组件跳转简历专区。
 *
 * 一次性：生成后 hasGenerated=true，按钮消失，仅展示结果。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useGuidedResumeStore } from '../../stores/guidedResume'
import { useResumeTemplateStore } from '../../stores/resumeTemplate'
import type { GenerateResult } from '../../stores/guidedResume'

const guidedStore = useGuidedResumeStore()
const templateStore = useResumeTemplateStore()
const emit = defineEmits<{ generated: [resumeId: string] }>()

const errorMsg = ref('')
const result = ref<GenerateResult | null>(null)

// 页数偏好：null=未选(强制确认) / 'one_page' / 'two_pages_ok'
const savedPagePreference = guidedStore.state.generation?.pagePreference
const pagePreference = ref<'one_page' | 'two_pages_ok' | null>(
  savedPagePreference === 'one_page' || savedPagePreference === 'two_pages_ok'
    ? savedPagePreference
    : null,
)

const generating = computed(() => guidedStore.generateResumeLoading)
const hasResult = computed(() => !!result.value || guidedStore.hasGenerated)
const canGenerate = computed(() =>
  !!pagePreference.value && !!templateStore.selectedTemplateId && !generating.value,
)

onMounted(async () => {
  if (hasResult.value) return
  try {
    await templateStore.loadTemplates()
    const savedTemplateId = guidedStore.state.generation?.templateId
    if (savedTemplateId && templateStore.templates.some((item) => item.id === savedTemplateId)) {
      templateStore.selectedTemplateId = savedTemplateId
    }
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.message || '模板加载失败，请稍后重试'
  }
})

watch(
  [pagePreference, () => templateStore.selectedTemplateId],
  ([nextPagePreference, nextTemplateId]) => {
    if (hasResult.value) return
    guidedStore.scheduleSave({
      generation: {
        templateId: nextTemplateId,
        pagePreference: nextPagePreference,
      },
    })
  },
)

function templateAccent(item: { config_json: Record<string, unknown>; renderer_key: string }) {
  const configured = String(item.config_json?.primary_color || '')
  if (configured) return configured.startsWith('#') ? configured : `#${configured}`
  if (item.renderer_key === 'accent_single') return '#315e8a'
  if (item.renderer_key === 'compact_single') return '#2f6b59'
  return '#252525'
}

// 生成后的压缩/降级提示文案
const pageHint = computed(() => {
  if (!result.value) return ''
  const { page_count, compact_applied, content_compacted, downgraded, page_preference } = result.value
  if (page_preference === 'two_pages_ok') {
    return page_count > 1 ? `共 ${page_count} 页（可接受 2 页）` : `共 ${page_count} 页`
  }
  // one_page
  if (downgraded) {
    return '已用最紧凑排版并精简内容，仍需 2 页。可前往简历库调整，或减少经历后重新生成。'
  }
  if (content_compacted && compact_applied) {
    return `已精简内容并收紧排版，压至 ${page_count} 页。`
  }
  if (compact_applied) {
    return `已自动收紧排版，压至 ${page_count} 页。`
  }
  return `共 ${page_count} 页（已满足 1 页）`
})

// 是否需要高亮提示条（降级 / 精简 / 压缩）
const showHint = computed(() => {
  if (!result.value || result.value.page_preference !== 'one_page') return false
  return result.value.downgraded || result.value.compact_applied || result.value.content_compacted
})

// 从 store.generated 恢复（断点续作落到 Step8 已生成的情况）
if (guidedStore.generated && guidedStore.generated.resumeId) {
  result.value = {
    resume_id: guidedStore.generated.resumeId,
    preview_urls: guidedStore.generated.previewUrls,
    download_urls: guidedStore.generated.downloadUrls,
    locked: true,
    page_count: guidedStore.generated.pageCount ?? 0,
    page_preference: guidedStore.generated.pagePreference || 'two_pages_ok',
    compact_applied: guidedStore.generated.compactApplied ?? false,
    content_compacted: guidedStore.generated.contentCompacted ?? false,
    downgraded: guidedStore.generated.downgraded ?? false,
    template_id: guidedStore.generated.templateId || '',
    template_name: guidedStore.generated.templateName || '简历模板',
    template_version: guidedStore.generated.templateVersion ?? 1,
  }
}

async function doGenerate() {
  if (!pagePreference.value) {
    errorMsg.value = '请先选择页数偏好'
    return
  }
  errorMsg.value = ''
  try {
    const res = await guidedStore.generateResume(
      pagePreference.value,
      templateStore.selectedTemplateId || undefined,
    )
    result.value = res
  } catch (e: any) {
    // 后端错误体为 {code, message}；体验模式额度用尽等场景直接展示 message。
    errorMsg.value = e?.response?.data?.message || '生成失败，请稍后重试'
  }
}

function download(url: string) {
  window.open(url, '_blank')
}

function goWorkspace() {
  if (result.value) emit('generated', result.value.resume_id)
}

// —— 图片预览弹窗 ——
const previewVisible = ref(false)
const previewPage = ref(0)

function openPreview(index: number) {
  previewPage.value = index
  previewVisible.value = true
  document.addEventListener('keydown', onPreviewKeyDown)
}
function closePreview() {
  previewVisible.value = false
  document.removeEventListener('keydown', onPreviewKeyDown)
}
function prevPage() {
  if (previewPage.value > 0) previewPage.value -= 1
}
function nextPage() {
  const total = result.value?.preview_urls.length ?? 0
  if (previewPage.value < total - 1) previewPage.value += 1
}
function onPreviewKeyDown(e: KeyboardEvent) {
  if (e.key === 'Escape') closePreview()
  else if (e.key === 'ArrowLeft') prevPage()
  else if (e.key === 'ArrowRight') nextPage()
}
onUnmounted(() => {
  document.removeEventListener('keydown', onPreviewKeyDown)
})
</script>

<template>
  <div class="s8">
    <!-- 生成前 -->
    <template v-if="!hasResult">
      <header class="s8-head">
        <h2 class="s8-title">生成你的简历</h2>
        <p class="s8-desc">AI 会整合前面所有信息，润色文案并生成专业简历。一次生成即完成，之后可在简历库使用。</p>
      </header>

      <div class="s8-summary">
        <h3 class="s8-summary-title">本次将包含：</h3>
        <ul class="s8-summary-list">
          <li><span class="s8-k">投递方向</span><span class="s8-v">{{ (guidedStore.directions.selected || []).map((s) => typeof s === 'string' ? s : s.name).join(' / ') || '未选择' }}</span></li>
          <li><span class="s8-k">实践经历</span><span class="s8-v">{{ guidedStore.experiences.length }} 段</span></li>
          <li><span class="s8-k">技能标签</span><span class="s8-v">{{ guidedStore.soft.skills.length }} 个</span></li>
          <li><span class="s8-k">自我评价</span><span class="s8-v">{{ guidedStore.soft.selfEval ? '已填写' : '未填写' }}</span></li>
          <li><span class="s8-k">证件照</span><span class="s8-v">{{ guidedStore.photo.url ? '已上传' : '占位' }}</span></li>
        </ul>
      </div>

      <p v-if="errorMsg" class="s8-err">{{ errorMsg }}</p>

      <div class="s8-template-section">
        <p class="s8-pref-title">选择简历模板</p>
        <div v-if="templateStore.loading" class="s8-template-loading">正在加载模板…</div>
        <div v-else-if="templateStore.templates.length" class="s8-template-grid">
          <button
            v-for="item in templateStore.templates"
            :key="item.id"
            class="s8-template-card"
            :class="{ 'is-active': templateStore.selectedTemplateId === item.id }"
            type="button"
            @click="templateStore.selectedTemplateId = item.id"
          >
            <div class="s8-template-cover" :style="{ '--template-accent': templateAccent(item) }">
              <img v-if="item.thumbnail_url" :src="item.thumbnail_url" :alt="item.name">
              <div v-else class="s8-template-paper">
                <span class="s8-template-name-line"></span>
                <span v-for="i in 4" :key="i" class="s8-template-copy-line"></span>
              </div>
              <span v-if="item.is_default" class="s8-template-recommended">默认</span>
            </div>
            <span class="s8-template-title">{{ item.name }}</span>
            <span class="s8-template-desc">{{ item.description || '专业简历模板' }}</span>
          </button>
        </div>
        <div v-else-if="!templateStore.loading" class="s8-template-loading">暂无可用模板</div>
      </div>

      <!-- 页数偏好选择（生成前必须确认） -->
      <div class="s8-pref">
        <p class="s8-pref-title">页数偏好</p>
        <div class="s8-pref-options">
          <button
            class="s8-pref-opt"
            :class="{ 'is-active': pagePreference === 'one_page' }"
            type="button"
            @click="pagePreference = 'one_page'"
          >
            <span class="s8-pref-badge">1</span>
            <span class="s8-pref-label">1 页简历</span>
            <span class="s8-pref-desc">应届生推荐。内容超出 1 页时自动收紧排版，仍超则精简内容；极端情况下降级为 2 页。</span>
          </button>
          <button
            class="s8-pref-opt"
            :class="{ 'is-active': pagePreference === 'two_pages_ok' }"
            type="button"
            @click="pagePreference = 'two_pages_ok'"
          >
            <span class="s8-pref-badge">2</span>
            <span class="s8-pref-label">可接受 2 页</span>
            <span class="s8-pref-desc">内容较多时保留完整信息，不做压缩，生成更快。</span>
          </button>
        </div>
      </div>

      <button class="s8-generate" type="button" :disabled="!canGenerate" @click="doGenerate">
        <span v-if="generating" class="s8-spinner" />
        {{ generating ? '正在生成…' : (pagePreference ? '生成简历' : '请先选择页数偏好') }}
      </button>
      <p class="s8-note">
        {{ pagePreference === 'one_page'
          ? '1 页约束模式下，生成可能需要 30-90 秒（需多次探测页数并可能精简内容）。'
          : '生成约需 15-30 秒，过程中会调用 AI 整合润色并渲染文档。' }}
      </p>
    </template>

    <!-- 生成后 -->
    <template v-else>
      <div class="s8-done">
        <div class="s8-done-icon">✓</div>
        <h2 class="s8-done-title">简历已生成</h2>
        <p class="s8-done-desc">你的第一份简历已生成并入库，可在简历库中查看、分析与匹配。</p>
        <div v-if="result?.template_name" class="s8-pagecount">已使用：{{ result.template_name }}</div>

        <!-- 压缩/降级提示条 -->
        <div
          v-if="showHint"
          class="s8-pagehint"
          :class="{ 'is-downgraded': result?.downgraded }"
        >
          {{ pageHint }}
        </div>
        <div v-else-if="result" class="s8-pagecount">{{ pageHint }}</div>

        <!-- 预览图 -->
        <div v-if="result?.preview_urls?.length" class="s8-preview-list">
          <img
            v-for="(url, i) in result.preview_urls"
            :key="i"
            :src="url"
            class="s8-preview-img"
            :alt="`第 ${i + 1} 页，点击放大`"
            @click="openPreview(i)"
          >
        </div>
        <div v-else class="s8-preview-fallback">
          <span>预览图渲染中，可先下载文件查看</span>
        </div>

        <!-- 下载按钮 -->
        <div class="s8-downloads">
          <button
            v-if="result?.download_urls?.docx"
            class="s8-dl s8-dl-primary"
            type="button"
            @click="download(result.download_urls.docx)"
          >
            下载 Word (.docx)
          </button>
          <button
            v-if="result?.download_urls?.pdf"
            class="s8-dl"
            type="button"
            @click="download(result.download_urls.pdf)"
          >
            下载 PDF
          </button>
        </div>

        <button class="s8-goto" type="button" @click="goWorkspace">前往简历库 →</button>
      </div>
    </template>

    <!-- 预览弹窗 -->
    <div v-if="previewVisible" class="s8-modal" @click.self="closePreview">
      <div class="s8-modal-box">
        <header class="s8-modal-head">
          <span class="s8-modal-title">简历预览</span>
          <button class="s8-modal-close" type="button" @click="closePreview" aria-label="关闭">×</button>
        </header>
        <div class="s8-modal-body">
          <img
            v-if="result?.preview_urls?.[previewPage]"
            :src="result.preview_urls[previewPage]"
            class="s8-modal-img"
            :alt="`第 ${previewPage + 1} 页`"
          />
          <div v-if="result && result.preview_urls.length > 1" class="s8-modal-nav">
            <button
              class="s8-nav-btn"
              type="button"
              :disabled="previewPage === 0"
              @click="prevPage"
            >‹</button>
            <span class="s8-nav-info">
              {{ previewPage + 1 }} / {{ result.preview_urls.length }}
            </span>
            <button
              class="s8-nav-btn"
              type="button"
              :disabled="previewPage >= result.preview_urls.length - 1"
              @click="nextPage"
            >›</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.s8-head { margin-bottom: 24px; }
.s8-title { font-family: var(--font-serif-cn); font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s8-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s8-summary {
  background: var(--paper); border: 1px solid var(--line-soft); border-radius: var(--r-md);
  padding: 18px 22px; margin-bottom: 20px;
}
.s8-summary-title { font-size: 14px; font-weight: 600; color: var(--ink); margin: 0 0 12px; }
.s8-summary-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
.s8-summary-list li { display: flex; align-items: baseline; gap: 16px; }
.s8-k { font-size: 12px; color: var(--muted); font-family: var(--font-mono); letter-spacing: 0.08em; min-width: 80px; }
.s8-v { font-size: 14px; color: var(--ink-soft); }

.s8-err { color: var(--accent); font-size: 13px; margin: 0 0 16px; }

.s8-generate {
  display: inline-flex; align-items: center; gap: 10px;
  padding: 16px 36px; border: none; border-radius: 999px;
  background: var(--accent); color: #fff; font-family: var(--font-body); font-size: 16px;
  font-weight: 600; cursor: pointer; transition: all 0.2s ease;
  box-shadow: 0 6px 20px rgba(230, 74, 31, 0.3);
}
.s8-generate:hover:not(:disabled) { transform: translateY(-2px); box-shadow: 0 10px 28px rgba(230, 74, 31, 0.4); }
.s8-generate:disabled { opacity: 0.7; cursor: not-allowed; }
.s8-spinner {
  width: 16px; height: 16px; border: 2px solid rgba(255,255,255,0.4); border-top-color: #fff;
  border-radius: 50%; animation: s8-spin 0.8s linear infinite;
}
@keyframes s8-spin { to { transform: rotate(360deg); } }
.s8-note { font-size: 12px; color: var(--gray-light); margin: 12px 0 0; }

/* —— 生成后 —— */
.s8-done { text-align: center; padding: 12px 0; }
.s8-done-icon {
  width: 64px; height: 64px; border-radius: 50%; background: var(--teal); color: #fff;
  display: flex; align-items: center; justify-content: center; font-size: 32px; margin: 0 auto 16px;
  box-shadow: 0 8px 24px rgba(14, 124, 102, 0.3);
}
.s8-done-title { font-family: var(--font-serif-cn); font-size: 28px; font-weight: 600; color: var(--ink); margin: 0 0 8px; }
.s8-done-desc { font-size: 14px; color: var(--muted); margin: 0 0 24px; line-height: 1.6; }

.s8-preview-list {
  display: flex; gap: 12px; overflow-x: auto; padding: 8px 0 16px; margin-bottom: 16px;
  justify-content: center; flex-wrap: wrap;
}
.s8-preview-img {
  width: 240px; border: 1px solid var(--line); border-radius: var(--r-sm);
  box-shadow: 0 4px 12px rgba(0,0,0,0.08); cursor: zoom-in;
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}
.s8-preview-img:hover {
  transform: translateY(-2px);
  box-shadow: 0 8px 20px rgba(0,0,0,0.12);
}
.s8-preview-fallback {
  padding: 32px; color: var(--gray-light); font-size: 13px; background: var(--paper);
  border: 1px dashed var(--line); border-radius: var(--r-md); margin-bottom: 16px;
}

.s8-downloads { display: flex; gap: 12px; justify-content: center; margin-bottom: 20px; flex-wrap: wrap; }
.s8-dl {
  padding: 12px 24px; border: 1px solid var(--ink); border-radius: 999px;
  background: transparent; color: var(--ink); font-size: 14px; cursor: pointer; transition: all 0.2s ease;
}
.s8-dl:hover { background: var(--ink); color: var(--bg); }
.s8-dl-primary { background: var(--ink); color: var(--bg); }
.s8-dl-primary:hover { background: var(--accent); border-color: var(--accent); }

.s8-goto {
  padding: 12px 28px; border: none; border-radius: 999px;
  background: var(--accent); color: #fff; font-size: 14px; font-weight: 600; cursor: pointer;
}
.s8-goto:hover { transform: translateY(-1px); }

/* —— 预览弹窗 —— */
.s8-modal {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: 24px;
}
.s8-modal-box {
  background: var(--bg);
  border-radius: var(--r-md);
  max-width: 960px;
  width: 100%;
  max-height: 92vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  box-shadow: 0 20px 60px rgba(0,0,0,0.3);
}
.s8-modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 20px;
  border-bottom: 1px solid var(--line-soft);
  flex-shrink: 0;
}
.s8-modal-title {
  font-family: var(--font-serif-cn);
  font-size: 16px;
  font-weight: 600;
  color: var(--ink);
}
.s8-modal-close {
  background: none;
  border: none;
  font-size: 26px;
  line-height: 1;
  cursor: pointer;
  color: var(--muted);
  padding: 0 6px;
  border-radius: 6px;
  transition: all 0.15s ease;
}
.s8-modal-close:hover {
  color: var(--ink);
  background: var(--line-soft);
}
.s8-modal-body {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 20px;
  gap: 16px;
  background: #f7f5f0;
}
.s8-modal-img {
  max-width: 100%;
  height: auto;
  max-height: calc(92vh - 130px);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  box-shadow: 0 4px 16px rgba(0,0,0,0.1);
  background: #fff;
}
.s8-modal-nav {
  display: flex;
  align-items: center;
  gap: 14px;
  background: var(--bg);
  padding: 8px 14px;
  border-radius: 999px;
  border: 1px solid var(--line-soft);
}
.s8-nav-btn {
  width: 34px;
  height: 34px;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: var(--bg);
  cursor: pointer;
  font-size: 20px;
  color: var(--ink);
  line-height: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s ease;
}
.s8-nav-btn:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
  background: rgba(230, 74, 31, 0.06);
}
.s8-nav-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.s8-nav-info {
  font-size: 14px;
  color: var(--muted);
  font-family: var(--font-mono);
  min-width: 56px;
  text-align: center;
}

/* —— 页数偏好选择 —— */
.s8-template-section { margin-bottom: 22px; }
.s8-template-loading {
  padding: 24px; border: 1px dashed var(--line); border-radius: var(--r-md);
  color: var(--muted); text-align: center; font-size: 13px;
}
.s8-template-grid {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px;
}
.s8-template-card {
  min-width: 0; padding: 9px; border: 1.5px solid var(--line); border-radius: var(--r-md);
  background: var(--paper); cursor: pointer; text-align: left; transition: all .2s ease;
}
.s8-template-card:hover { border-color: var(--accent); transform: translateY(-1px); }
.s8-template-card.is-active { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.s8-template-cover {
  position: relative; height: 128px; margin-bottom: 8px; overflow: hidden;
  background: #e9e6df; border-radius: 5px; display: grid; place-items: center;
}
.s8-template-cover img { width: 100%; height: 100%; object-fit: cover; object-position: top; }
.s8-template-paper {
  width: 76px; height: 104px; padding: 13px 9px; background: white;
  box-shadow: 0 3px 12px rgba(0,0,0,.12); display: flex; flex-direction: column; gap: 7px;
}
.s8-template-name-line { height: 5px; width: 60%; background: var(--template-accent); align-self: center; margin-bottom: 3px; }
.s8-template-copy-line { display: block; height: 3px; background: #d4d1cb; border-left: 10px solid var(--template-accent); }
.s8-template-recommended {
  position: absolute; top: 7px; right: 7px; padding: 2px 7px; border-radius: 999px;
  background: var(--accent); color: white; font-size: 10px;
}
.s8-template-title { display: block; font-size: 14px; font-weight: 600; color: var(--ink); }
.s8-template-desc { display: block; margin-top: 3px; font-size: 11px; line-height: 1.4; color: var(--muted); }
.s8-pref { margin-bottom: 20px; }
.s8-pref-title {
  font-size: 14px; font-weight: 600; color: var(--ink); margin: 0 0 12px;
  font-family: var(--font-serif-cn);
}
.s8-pref-options { display: flex; gap: 12px; }
.s8-pref-opt {
  flex: 1; display: flex; flex-direction: column; align-items: flex-start; gap: 6px;
  padding: 14px 16px; border: 1.5px solid var(--line); border-radius: var(--r-md);
  background: var(--paper); cursor: pointer; transition: all 0.2s ease;
  text-align: left;
}
.s8-pref-opt:hover {
  border-color: var(--accent); transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(0,0,0,0.06);
}
.s8-pref-opt.is-active {
  border-color: var(--accent); background: rgba(230, 74, 31, 0.04);
  box-shadow: 0 0 0 1px var(--accent);
}
.s8-pref-badge {
  width: 28px; height: 28px; border-radius: 50%;
  background: var(--ink); color: var(--bg);
  display: flex; align-items: center; justify-content: center;
  font-size: 14px; font-weight: 700; font-family: var(--font-mono);
}
.s8-pref-opt.is-active .s8-pref-badge { background: var(--accent); }
.s8-pref-label {
  font-size: 15px; font-weight: 600; color: var(--ink);
  font-family: var(--font-serif-cn);
}
.s8-pref-desc { font-size: 12px; color: var(--muted); line-height: 1.5; }

/* —— 压缩/降级提示条 —— */
.s8-pagehint {
  display: inline-block; padding: 8px 16px; margin-bottom: 16px;
  border-radius: var(--r-sm); font-size: 13px; line-height: 1.5;
  background: rgba(14, 124, 102, 0.08); color: var(--teal);
  border: 1px solid rgba(14, 124, 102, 0.25);
}
.s8-pagehint.is-downgraded {
  background: rgba(230, 74, 31, 0.08); color: var(--accent);
  border-color: rgba(230, 74, 31, 0.3);
}
.s8-pagecount {
  font-size: 13px; color: var(--muted); margin-bottom: 16px;
  font-family: var(--font-mono);
}
@media (max-width: 780px) {
  .s8-template-grid { grid-template-columns: 1fr; }
}
</style>
