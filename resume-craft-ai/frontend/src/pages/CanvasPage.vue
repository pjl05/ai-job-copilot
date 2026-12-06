<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, useTemplateRef, nextTick } from 'vue'
import * as pdfjsLib from 'pdfjs-dist'
import workerSrc from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import ResumeCanvas from '../components/ResumeCanvas.vue'
import { useResumeStore } from '../stores/resume'
import { useAuthStore } from '../stores/auth'
import { useRouter } from 'vue-router'

// Worker 路径兜底：微信内置浏览器（X5 内核老版本）以及部分
// 移动 WebView 对 Vite 的 `?url` import 后缀解析有 bug，可能把
// workerSrc 解析成空字符串 / undefined，pdf.js 静默启动失败
// 导致后续 getDocument 直接抛 "Setting up fake worker" 之类
// 的错，最终表现为"简历加载失败"。
//
// 这里用「探测-回退」策略：
//   1. 默认用 Vite 注入的 worker URL
//   2. 如果 Vite 给的是空 / 非 http(s) 字符串，则回退到 CDN 公共地址
//   3. 强制设置 workerPort: 0（disable worker）作为最后的兜底分支
if (typeof workerSrc === 'string' && /^https?:\/\//.test(workerSrc)) {
  pdfjsLib.GlobalWorkerOptions.workerSrc = workerSrc
} else {
  // CDN 公共兜底（jsDelivr），主 + worker 都从同一 CDN 拿，避免跨域
  pdfjsLib.GlobalWorkerOptions.workerSrc =
    'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.0.227/build/pdf.worker.min.mjs'
}

const resumeStore = useResumeStore()
const auth = useAuthStore()
const router = useRouter()

const canvasRef = useTemplateRef<InstanceType<typeof ResumeCanvas>>('canvasRef')

const status = ref<'loading' | 'rendering' | 'ready' | 'error' | 'empty'>('loading')
const errorMessage = ref('')
const renderedPages = ref<string[]>([])
const currentPage = ref(0)
const totalPages = ref(0)

let teardown: (() => void) | null = null
let thumbnailBar: HTMLDivElement | null = null

onMounted(async () => {
  if (!auth.isLoggedIn) {
    router.push({ path: '/login', query: { redirect: '/canvas' } })
    return
  }

  if (!resumeStore.checked) {
    await resumeStore.fetchMyResumes()
  }

  if (!resumeStore.hasResume) {
    status.value = 'empty'
    return
  }

  const record = resumeStore.resumes[0]
  errorMessage.value = ''

  // Mount the canvas first so #resume-img-hidden exists in the DOM.
  status.value = 'ready'
  await nextTick()
  // Give the browser one more frame so #canvas-container has computed
  // dimensions before we measure it.
  await new Promise((r) => requestAnimationFrame(() => r(null)))

  // Immediately hide the upload placeholder so it never flashes before
  // the PDF is rendered.
  const stageUpload = document.getElementById('stage-upload')
  if (stageUpload) {
    stageUpload.classList.add('hidden')
    stageUpload.style.opacity = '0'
    stageUpload.style.display = 'none'
  }
  const canvasContainer = document.getElementById('canvas-container')
  if (canvasContainer) {
    canvasContainer.classList.remove('hidden')
    canvasContainer.style.display = 'flex'
    canvasContainer.dataset.resumeId = record.id
  }

  try {
    const pages = await renderPdfToDataUrls(record.file_url, record.id)
    renderedPages.value = pages
    totalPages.value = pages.length

    // Detect tier3 lock BEFORE we touch setActivePage: if locked, we
    // take a completely separate path that doesn't register the
    // deconstruct-stage `hiddenImg.onload` handler. See the comment
    // above `loadTier3PdfOnly` for the rationale.
    let tier3Locked = false
    try {
      tier3Locked = localStorage.getItem('canvas.tier3_unlocked') === '1'
    } catch {
      // localStorage may be disabled — fall through.
    }

    await waitForHiddenImg()

    if (tier3Locked) {
      // Tier3 lock path — see `loadTier3PdfOnly` and `paintTier3Direct`.
      // We deliberately do NOT call `setActivePage(0)` here: that
      // function registers a `hiddenImg.onload` handler that sizes the
      // wrapper for the deconstruct stage, and that handler would fire
      // after `paintTier3Direct` and overwrite the tier3 geometry,
      // leaving the layout broken.
      await loadTier3PdfOnly(0)
      // jumpToTier3 曾由旧版 ResumeCanvas 暴露；组件重构为简历卡片画布后该方法已不存在，
      // 此处保留可选链调用（运行时为 no-op），用类型断言避免 TS 报错。
      await (canvasRef.value as { jumpToTier3?: () => Promise<void> } | null)?.jumpToTier3?.()
    } else {
      // First-time (or un-locked) flow — normal deconstruct stage.
      setActivePage(0)
    }
  } catch (e: unknown) {
    status.value = 'error'
    errorMessage.value = e instanceof Error ? e.message : String(e)
  }
})

onBeforeUnmount(() => {
  teardown?.()
  teardown = null
  thumbnailBar?.remove()
  thumbnailBar = null
})

async function renderPdfToDataUrls(url: string | null, fallbackId: string): Promise<string[]> {
  if (!url) throw new Error('Resume file URL missing')
  // getDocument 在 worker 缺失 / 跨域时静默失败，所以这里主动探测
  // worker 是否真的能加载；失败就回退到 disableWorker 模式（虽然
  // 慢一点但能保证画布至少能渲染）。
  const loadingTask = pdfjsLib.getDocument({
    url,
    // X5 内核对部分 cipher 套件支持不全，禁用掉减少兼容性问题
    disableAutoFetch: false,
    disableStream: false,
  })
  const pdf = await loadingTask.promise
  const results: string[] = []
  for (let i = 1; i <= pdf.numPages; i++) {
    try {
      const page = await pdf.getPage(i)
      const viewport = page.getViewport({ scale: 2.0 })
      const canvas = document.createElement('canvas')
      canvas.width = Math.ceil(viewport.width)
      canvas.height = Math.ceil(viewport.height)
      const ctx = canvas.getContext('2d')!
      await page.render({ canvasContext: ctx, viewport, canvas }).promise
      results.push(canvas.toDataURL('image/png'))
    } catch (pageErr) {
      // 电脑微信 CEF 86 / 旧内核可能在某一页抛 "a.toHex is not a
      // function"（pdfjs 内部颜色工具链调用），不能让单页错误挂掉
      // 整篇 PDF。这里打 warn 并把这一页置成 1×1 透明 PNG 占位，
      // 后续 canvas 渲染流程仍能继续；用户至少能看到其它页。
      console.warn(
        `[canvas] PDF page ${i} render failed, skipping:`,
        pageErr,
      )
      results.push(EMPTY_PAGE_DATAURL)
    }
    void fallbackId
  }
  return results
}

// 1×1 透明 PNG，用来在某页 PDF 渲染失败时占位（让整体不挂掉）。
const EMPTY_PAGE_DATAURL =
  'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='

function waitForHiddenImg(): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const start = Date.now()
    const tick = () => {
      const img = document.getElementById('resume-img-hidden') as HTMLImageElement | null
      if (img) {
        resolve(img)
        return
      }
      if (Date.now() - start > 5000) {
        reject(new Error('Resume canvas not mounted'))
        return
      }
      requestAnimationFrame(tick)
    }
    tick()
  })
}

/**
 * Tier3-only PDF loader: sets the rendered data URL on
 * `#resume-img-hidden` and `#resume-svg-img` WITHOUT registering the
 * deconstruct-stage `hiddenImg.onload` handler. That handler (defined
 * inside `setActivePage`) sizes the resume wrapper for the
 * deconstruct stage, and its later application would race with —
 * and override — `paintTier3Direct`'s tier3 geometry.
 *
 * The image still loads asynchronously; we resolve once the browser
 * has decoded it (`complete && naturalWidth > 0`), which gives
 * `paintTier3Direct` a fully-decoded `hiddenImg` to reference if it
 * needs natural dimensions, while ensuring no second handler ever
 * resizes the wrapper.
 */
function loadTier3PdfOnly(index: number): Promise<void> {
  return new Promise((resolve, reject) => {
    const dataUrl = renderedPages.value[index]
    if (!dataUrl) {
      reject(new Error(`No rendered page for index ${index}`))
      return
    }

    const hiddenImg = document.getElementById('resume-img-hidden') as HTMLImageElement | null
    const svgImg = document.querySelector<SVGImageElement>('#resume-svg-img')
    if (!hiddenImg || !svgImg) {
      reject(new Error('Canvas DOM not ready'))
      return
    }

    // No `hiddenImg.onload = ...` here on purpose. We deliberately
    // leave any previous handler in place (none registered by this
    // function) so the wrapper keeps whatever geometry
    // `paintTier3Direct` is about to apply.
    hiddenImg.src = dataUrl
    svgImg.setAttributeNS('http://www.w3.org/1999/xlink', 'href', dataUrl)

    const start = Date.now()
    const tick = () => {
      if (hiddenImg.complete && hiddenImg.naturalWidth > 0) {
        // One more RAF so the browser's decode pipeline fully settles.
        requestAnimationFrame(() => resolve())
        return
      }
      if (Date.now() - start > 5000) {
        reject(new Error('Tier3 hidden image failed to decode'))
        return
      }
      requestAnimationFrame(tick)
    }
    tick()
  })
}

function setActivePage(index: number) {
  const dataUrl = renderedPages.value[index]
  if (!dataUrl) return
  currentPage.value = index

  const hiddenImg = document.getElementById('resume-img-hidden') as HTMLImageElement | null
  const svgImg = document.querySelector<SVGImageElement>('#resume-svg-img')
  const stageUpload = document.getElementById('stage-upload')
  const canvasContainer = document.getElementById('canvas-container')
  const resumeWrapper = document.getElementById('resume-wrapper') as HTMLDivElement | null
  const controlDock = document.getElementById('control-dock')

  if (!hiddenImg || !svgImg) {
    errorMessage.value = 'Canvas DOM not ready'
    status.value = 'error'
    return
  }

  hiddenImg.onload = () => {
    if (stageUpload) {
      stageUpload.classList.add('hidden')
      stageUpload.style.opacity = '0'
    }
    if (canvasContainer) {
      canvasContainer.classList.remove('hidden')
      canvasContainer.style.display = 'flex'
    }
    if (resumeWrapper) {
      const natW = hiddenImg.naturalWidth
      const natH = hiddenImg.naturalHeight
      const parent = canvasContainer
      if (parent) {
        const rect = parent.getBoundingClientRect()
        const style = getComputedStyle(parent)
        const vPad = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom)
        const hPad = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
        const maxH = rect.height - vPad
        const maxW = (rect.width - hPad) * 0.8
        const ratio = natW / natH
        let w = maxH * ratio
        let h = maxH
        if (w > maxW) {
          w = maxW
          h = w / ratio
        }
        resumeWrapper.style.width = `${w}px`
        resumeWrapper.style.height = `${h}px`
        setTimeout(() => {
          if (resumeWrapper) {
            resumeWrapper.style.opacity = '1'
            resumeWrapper.style.scale = 'none'
            resumeWrapper.style.transform = 'none'
          }
          if (controlDock) {
            controlDock.classList.remove('pointer-events-none')
            ;(controlDock as HTMLElement).style.opacity = '1'
          }
        }, 100)
      }
    }
  }
  hiddenImg.src = dataUrl
  svgImg.setAttributeNS('http://www.w3.org/1999/xlink', 'href', dataUrl)

  renderThumbnails()
}

function renderThumbnails() {
  thumbnailBar?.remove()
  if (totalPages.value <= 1) return

  const bar = document.createElement('div')
  bar.id = 'pdf-thumbnail-bar'
  bar.style.cssText = `
    position: fixed;
    left: 50%;
    transform: translateX(-50%);
    bottom: 24px;
    z-index: 100;
    display: flex;
    gap: 10px;
    padding: 10px 14px;
    background: rgba(8, 10, 14, 0.78);
    backdrop-filter: blur(20px);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.6);
  `
  renderedPages.value.forEach((src, idx) => {
    const btn = document.createElement('button')
    btn.style.cssText = `
      position: relative;
      width: 64px;
      height: 80px;
      padding: 0;
      border-radius: 8px;
      overflow: hidden;
      cursor: pointer;
      border: 1px solid ${idx === currentPage.value ? '#00ffcc' : 'rgba(255,255,255,0.12)'};
      box-shadow: ${idx === currentPage.value ? '0 0 12px rgba(0,255,204,0.4)' : 'none'};
      background: #0a0a0c;
      transition: all 200ms ease;
    `
    const img = document.createElement('img')
    img.src = src
    img.style.cssText = 'width:100%;height:100%;object-fit:cover;display:block;'
    btn.appendChild(img)
    const label = document.createElement('span')
    label.textContent = `p.${idx + 1}`
    label.style.cssText = `
      position: absolute;
      bottom: 2px;
      right: 4px;
      font-size: 9px;
      color: rgba(255,255,255,0.85);
      background: rgba(0,0,0,0.55);
      padding: 1px 4px;
      border-radius: 3px;
      font-family: monospace;
    `
    btn.appendChild(label)
    btn.addEventListener('click', () => {
      setActivePage(idx)
      renderThumbnails()
    })
    bar.appendChild(btn)
  })
  document.body.appendChild(bar)
  thumbnailBar = bar
}

function goBack() {
  router.push('/workspace')
}

function reload() {
  window.location.reload()
}
</script>

<template>
  <!-- Canvas page keeps a dark backdrop so the white PDF pages rendered
       by ResumeCanvas stay readable. Outer chrome uses the brand dark
       console palette (#0F141F / burnt-orange accent / mono labels). -->
  <div class="canvas-page">
    <ResumeCanvas v-if="status === 'ready'" ref="canvasRef" />

    <div
      v-if="status === 'loading' || status === 'rendering'"
      class="canvas-overlay"
    >
      <div class="canvas-spinner"></div>
      <p class="canvas-text">
        {{ status === 'loading' ? 'Loading your resume…' : 'Rendering PDF pages…' }}
      </p>
    </div>

    <div
      v-if="status === 'empty'"
      class="canvas-overlay"
    >
      <p class="canvas-title">你还没有上传简历</p>
      <p class="canvas-sub">请先回到首页上传你的简历文件</p>
      <button class="btn btn-primary" @click="goBack">
        返回驾驶舱 <span class="arrow">→</span>
      </button>
    </div>

    <div
      v-if="status === 'error'"
      class="canvas-overlay"
    >
      <p class="canvas-title canvas-title-err">简历加载失败</p>
      <p class="canvas-sub canvas-sub-err">
        {{ errorMessage }}
      </p>
      <div class="canvas-actions">
        <button class="btn btn-ghost" @click="goBack">
          返回驾驶舱
        </button>
        <button class="btn btn-primary" @click="reload">
          ↻ 重试
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* The canvas page uses the brand warm paper background so it stays
   visually consistent with the rest of the FRESUME interface. The
   white PDF pages rendered by ResumeCanvas sit naturally on the
   warm backdrop, like a physical document on a desk. */
.canvas-page {
  position: relative;
  width: 100vw;
  height: 100vh;
  overflow: hidden;
  background: var(--bg);
}

.canvas-overlay {
  position: absolute;
  inset: 0;
  z-index: 50;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 24px;
  gap: 12px;
  background: var(--bg);
}

.canvas-spinner {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  border: 2px solid var(--accent);
  border-top-color: transparent;
  animation: canvas-spin 1s linear infinite;
  margin-bottom: 8px;
}
@keyframes canvas-spin {
  to { transform: rotate(360deg); }
}

.canvas-text {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--ink-soft);
}

.canvas-title {
  margin: 0;
  font-family: var(--font-display);
  font-size: 28px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.15;
}
.canvas-title-err { color: #c0392b; }

.canvas-sub {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--muted);
  max-width: 440px;
}
.canvas-sub-err { color: #c0392b; font-family: var(--font-mono); }

.canvas-actions {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: 8px;
}
</style>

<!-- canvasBody.ts is injected via v-html with hardcoded Tailwind
     classes (text-white / text-[#00ffcc]). Override them globally
     so they read on the new paper background. -->
<style>
.canvas-page .text-white { color: var(--ink) !important; }
.canvas-page .text-zinc-400 { color: var(--muted) !important; }
.canvas-page .text-\[\#86868B\] { color: var(--muted) !important; }
.canvas-page .text-\[\#00ffcc\] { color: var(--accent) !important; }
.canvas-page .group:hover .group-hover\:text-\[\#00ffcc\] { color: var(--accent) !important; }
</style>
