/**
 * Resume canvas interactive logic, ported from
 * apps/web/public/resume-script.html. Attaches all event handlers
 * and drives the four stages: upload → cut → tag → reconstruct
 * → deep analysis → tier-3 view → deep-detail drilldown.
 *
 * Returns a teardown function that detaches every global listener
 * and DOM mutation so Vue can swap components cleanly.
 */

type Stage = 'deconstruct' | 'reconstructed' | 'deepAnalysis' | 'tier3View'

/**
 * V2 redesign 2026-07-12 — "tier3 lock" persistence.
 *
 * To make the canvas land directly in `tier3View` on re-entry (without
 * replaying the cinematic transitions), we persist two pieces of state
 * to localStorage keyed by the user's resume id:
 *
 *   - `canvas.tier3_unlocked` — boolean flag set when the user first
 *     reaches tier3, signalling "skip the introduction next time".
 *
 *   - `canvas.fragments.v1.<resumeId>` — JSON array of fragment
 *     descriptors saved at the moment each fragment is created (see
 *     `createFragment`). On next mount, `jumpToTier3` re-hydrates
 *     these into the same fragment DOM nodes so phase-3 layout /
 *     relation lines / section cards can find them again.
 *
 * The image data is the cropped PNG of that rectangle, base64 — keyed
 * straight into `background-image`. This keeps canvasScript visually
 * identical after a reload without any backend round-trip.
 */
const TIER3_FLAG_KEY = 'canvas.tier3_unlocked'
const FRAGMENTS_KEY_PREFIX = 'canvas.fragments.v1.'
const FRAGMENTS_KEY_GLOBAL = 'canvas.fragments.v1.global'

function readFragmentStore(resumeId: string | null): FragmentSnapshot[] {
  try {
    const key = resumeId
      ? `${FRAGMENTS_KEY_PREFIX}${resumeId}`
      : FRAGMENTS_KEY_GLOBAL
    const raw = localStorage.getItem(key)
    if (!raw) return []
    const parsed = JSON.parse(raw) as FragmentSnapshot[]
    if (!Array.isArray(parsed)) return []
    return parsed
  } catch {
    return []
  }
}

function writeFragmentStore(
  resumeId: string | null,
  list: FragmentSnapshot[],
): void {
  try {
    const key = resumeId
      ? `${FRAGMENTS_KEY_PREFIX}${resumeId}`
      : FRAGMENTS_KEY_GLOBAL
    localStorage.setItem(key, JSON.stringify(list))
  } catch {
    // localStorage may be disabled / over quota — non-fatal.
  }
}

function clearFragmentStore(resumeId: string | null): void {
  try {
    const key = resumeId
      ? `${FRAGMENTS_KEY_PREFIX}${resumeId}`
      : FRAGMENTS_KEY_GLOBAL
    localStorage.removeItem(key)
  } catch {
    // ignore
  }
}

interface FragmentSnapshot {
  id: string
  relLeft: number
  relTop: number
  width: number
  height: number
  ratio: number
  hasTag: boolean
  tagType?: string
  imageDataUrl: string
}

interface Layout {
  left: number
  top: number
  width: number
  height: number
}

interface MockAnalysisData {
  title: string
  summary: string
  countLabel: string
  sections: string[]
}

interface Theme {
  accent: string
  accentSoft: string
  border: string
  glow: string
}

export interface CanvasLogicOptions {
  /**
   * Called when the user clicks the bottom-right nav button while in
   * `tier3View`. The Vue shell decides where to go (currently the
   * `/resume/sections` page). Returning a falsy value aborts navigation.
   */
  onTier3RequestAnalysis?: () => void
}

export function mountCanvasLogic(
  root: HTMLElement,
  options: CanvasLogicOptions = {},
): {
  teardown: () => void
  runAutoTier3: () => Promise<void>
  jumpToTier3: () => Promise<void>
} {
  // Inject the global stylesheet (same CSS the Next.js component inlined).
  injectGlobalStyles()

  // Allow external callers (e.g. CanvasPage) to seed imgNaturalWidth/
  // Height so fragment cropping works when we skip the file input path.
  const setNaturalSize = (w: number, h: number) => {
    if (w > 0 && h > 0) {
      ;(mountCanvasLogic as unknown as { _nat?: { w: number; h: number } })._nat = { w, h }
    }
  }
  ;(window as unknown as { __setCanvasNaturalSize?: (w: number, h: number) => void }).__setCanvasNaturalSize =
    setNaturalSize

  // Cache DOM references up-front.
  const $ = <T extends Element = HTMLElement>(id: string): T | null =>
    root.querySelector<T>(`#${id}`)
  const $$ = <T extends Element = HTMLElement>(sel: string): NodeListOf<T> =>
    root.querySelectorAll<T>(sel)

  const fileInput = $<HTMLInputElement>('file-input')
  const resumeImgHidden = $<HTMLImageElement>('resume-img-hidden')
  const resumeSvgImg = root.querySelector<SVGImageElement>('#resume-svg-img')
  const maskHoles = root.querySelector<SVGMaskElement>('#resume-holes')
  const resumeWrapper = $<HTMLDivElement>('resume-wrapper')
  const cutZone = $<HTMLDivElement>('cut-zone')
  const marquee = $<HTMLDivElement>('selection-marquee')
  const fragmentPool = $<HTMLDivElement>('fragment-pool')
  const analysisCardPool = $<HTMLDivElement>('analysis-card-pool')
  const dimOverlay = $<HTMLDivElement>('dim-overlay')
  const controlDock = $<HTMLDivElement>('control-dock')
  const reconstructTriggerBtn = $<HTMLButtonElement>('reconstruct-trigger-btn')
  const navNextBtn = $<HTMLButtonElement>('nav-next-btn')
  const relationSvgCanvas = $<SVGSVGElement>('relation-svg-canvas')
  const stageUpload = $<HTMLDivElement>('stage-upload')
  const stageUploadTrigger = $<HTMLDivElement>('stage-upload-trigger')
  const canvasContainer = $<HTMLDivElement>('canvas-container')

  // ---- State ----
  let isDrawing = false
  let startX = 0
  let startY = 0
  let imgNaturalWidth = 0
  let imgNaturalHeight = 0
  let cutCount = 0
  let totalHoleArea = 0
  let isResumeHidden = false
  let isReconstructed = false
  let fetchedResumeId: string | null = null
  let currentCanvasStage: Stage = 'deconstruct'
  const originalPositions: {
    id: string
    relLeft: number
    relTop: number
    width: number
    height: number
    ratio: number
  }[] = []
  const sortedFragmentsGlobal: HTMLDivElement[] = []
  const calculatedLayouts: {
    phase1: Record<string, Layout>
    phase2: Record<string, Layout>
    phase3: Record<string, Layout>
  } = { phase1: {}, phase2: {}, phase3: {} }

  // ---- Tier3 lock persistence helpers ----
  // The `resumeId` is read from `dataset.resumeId` set by CanvasPage
  // before mounting. Persisted fragments get keyed by it so different
  // users / resumes don't collide.
  function persistFragment(snap: FragmentSnapshot): void {
    const list = readFragmentStore(fetchedResumeId)
    list.push(snap)
    writeFragmentStore(fetchedResumeId, list)
  }

  function clearAllPersistedFragments(): void {
    clearFragmentStore(fetchedResumeId)
  }

  let isDeepDetailMode = false
  let activeDetailFrag: HTMLDivElement | null = null
  let activeDetailCard: HTMLDivElement | null = null

  // ---- Cleanup registry ----
  const windowListeners: Array<[keyof WindowEventMap, EventListener]> = []

  // ---- Resume sections from backend ----
  let fetchedSections: Array<{
    id: string
    section_type: string
    category: string | null
    analysis_text: string
    focus_count: number
    focus_points: Array<{ point_text: string; point_type: string; source_quote: string | null }>
  }> = []

  async function fetchResumeSections(): Promise<void> {
    const container = $<HTMLDivElement>('canvas-container')
    const resumeId = container?.dataset.resumeId
    if (!resumeId) return
    fetchedResumeId = resumeId
    try {
      const token = localStorage.getItem('token')
      const res = await fetch(`/api/v1/resumes/${resumeId}/sections`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (res.ok) {
        fetchedSections = await res.json()
      }
    } catch (e) {
      console.warn('[canvas] fetch sections failed', e)
    }
  }

  // Sync read once at mount so `persistFragment` knows the resume id
  // even before the first `fetchResumeSections` call completes.
  // `dataset.resumeId` is set by CanvasPage before
  // `mountCanvasLogic(...)` runs.
  ;(() => {
    const initialId = canvasContainer?.dataset.resumeId
    if (initialId) {
      fetchedResumeId = initialId
    }
  })()

  function addWindowListener<K extends keyof WindowEventMap>(
    type: K,
    handler: (e: WindowEventMap[K]) => void,
  ): void {
    const wrapped = handler as EventListener
    window.addEventListener(type, wrapped)
    windowListeners.push([type, wrapped])
  }

  // ---- Stage-upload click → file input ----
  if (stageUploadTrigger && fileInput) {
    stageUploadTrigger.addEventListener('click', () => {
      if (!localStorage.getItem('token')) {
        window.location.href = '/login?redirect=' + encodeURIComponent(window.location.pathname)
        return
      }
      fileInput.click()
    })
  }

  // ---- File input → load image ----
  const onFileChange = (e: Event) => {
    const input = e.target as HTMLInputElement
    const file = input.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = (event) => {
      const dataUrl = String(event.target?.result ?? '')
      if (!resumeImgHidden) return
      resumeImgHidden.src = dataUrl
      resumeImgHidden.onload = () => {
        imgNaturalWidth = resumeImgHidden.naturalWidth
        imgNaturalHeight = resumeImgHidden.naturalHeight
        if (resumeSvgImg) {
          resumeSvgImg.setAttributeNS(
            'http://www.w3.org/1999/xlink',
            'href',
            dataUrl,
          )
        }
        if (stageUpload) stageUpload.style.opacity = '0'
        setTimeout(() => {
          if (!stageUpload || !canvasContainer || !resumeWrapper) return
          stageUpload.classList.add('hidden')
          canvasContainer.classList.remove('hidden')
          canvasContainer.style.display = 'flex'

          const canvasRect = canvasContainer.getBoundingClientRect()
          const canvasStyle = getComputedStyle(canvasContainer)
          const verticalPadding =
            parseFloat(canvasStyle.paddingTop) +
            parseFloat(canvasStyle.paddingBottom)
          const horizontalPadding =
            parseFloat(canvasStyle.paddingLeft) +
            parseFloat(canvasStyle.paddingRight)
          const maxHeight = canvasRect.height - verticalPadding
          const maxWidth = (canvasRect.width - horizontalPadding) * 0.8
          const imageRatio = imgNaturalWidth / imgNaturalHeight
          let computedHeight = maxHeight
          let computedWidth = computedHeight * imageRatio
          if (computedWidth > maxWidth) {
            computedWidth = maxWidth
            computedHeight = computedWidth / imageRatio
          }

          resumeWrapper.style.width = `${computedWidth}px`
          resumeWrapper.style.height = `${computedHeight}px`

          setTimeout(() => {
            resumeWrapper.style.opacity = '1'
            resumeWrapper.style.scale = 'none'
            resumeWrapper.style.transform = 'none'
            if (controlDock) {
              controlDock.classList.remove('pointer-events-none')
              controlDock.style.opacity = '1'
            }
          }, 100)
        }, 800)
      }
    }
    reader.readAsDataURL(file)
  }
  fileInput?.addEventListener('change', onFileChange)

  // ---- Marquee crop ----
  const onCutMouseDown = (e: MouseEvent) => {
      if (currentCanvasStage !== 'deconstruct')
        return
    isDrawing = true
    const rect = cutZone!.getBoundingClientRect()
    startX = e.clientX - rect.left
    startY = e.clientY - rect.top
    if (dimOverlay) dimOverlay.style.opacity = '1'
    if (marquee) {
      marquee.style.display = 'block'
      marquee.style.left = `${startX}px`
      marquee.style.top = `${startY}px`
      marquee.style.width = '0px'
      marquee.style.height = '0px'
    }
  }
  cutZone?.addEventListener('mousedown', onCutMouseDown)

  const onCutMouseMove = (e: MouseEvent) => {
    if (!isDrawing || !cutZone || !marquee) return
    const rect = cutZone.getBoundingClientRect()
    const currentX = Math.max(0, Math.min(e.clientX - rect.left, rect.width))
    const currentY = Math.max(0, Math.min(e.clientY - rect.top, rect.height))
    marquee.style.width = `${Math.abs(currentX - startX)}px`
    marquee.style.height = `${Math.abs(currentY - startY)}px`
    marquee.style.left = `${currentX < startX ? currentX : startX}px`
    marquee.style.top = `${currentY < startY ? currentY : startY}px`
  }
  addWindowListener('mousemove', onCutMouseMove)

  const onWindowMouseUp = () => {
    if (!isDrawing || !marquee || !resumeWrapper) return
    isDrawing = false
    if (dimOverlay) dimOverlay.style.opacity = '0'
    const rect = marquee.getBoundingClientRect()
    const wrapperRect = resumeWrapper.getBoundingClientRect()
    marquee.style.display = 'none'
    if (rect.width < 15 || rect.height < 15) return

    cutCount++
    const maskRect = document.createElementNS('http://www.w3.org/2000/svg', 'rect')
    maskRect.setAttribute('x', (rect.left - wrapperRect.left).toString())
    maskRect.setAttribute('y', (rect.top - wrapperRect.top).toString())
    maskRect.setAttribute('width', rect.width.toString())
    maskRect.setAttribute('height', rect.height.toString())
    maskRect.setAttribute('fill', 'black')
    maskHoles?.appendChild(maskRect)

    createFragment(rect)

    totalHoleArea += rect.width * rect.height
    if (totalHoleArea / (wrapperRect.width * wrapperRect.height) > 0.85) {
      exposeReconstructStage()
    }
  }
  addWindowListener('mouseup', onWindowMouseUp)

  // ---- Toggle / hide original (removed) ----

  function exposeReconstructStage() {
    if (!resumeWrapper) return
    resumeWrapper.style.opacity = '0'
    isReconstructed = true
    navNextBtn?.classList.remove('hidden')
    if (fragmentPool) fragmentPool.style.pointerEvents = 'auto'
    updateNavButtons()
  }

  function restoreCropCanvasSize() {
    if (!canvasContainer || !resumeWrapper) return
    const canvasRect = canvasContainer.getBoundingClientRect()
    const canvasStyle = getComputedStyle(canvasContainer)
    const verticalPadding =
      parseFloat(canvasStyle.paddingTop) + parseFloat(canvasStyle.paddingBottom)
    const horizontalPadding =
      parseFloat(canvasStyle.paddingLeft) + parseFloat(canvasStyle.paddingRight)
    const maxHeight = canvasRect.height - verticalPadding
    const maxWidth = (canvasRect.width - horizontalPadding) * 0.8
    const imageRatio = imgNaturalWidth / imgNaturalHeight
    let computedHeight = maxHeight
    let computedWidth = computedHeight * imageRatio
    if (computedWidth > maxWidth) {
      computedWidth = maxWidth
      computedHeight = computedWidth / imageRatio
    }
    resumeWrapper.style.position = 'relative'
    resumeWrapper.style.left = ''
    resumeWrapper.style.top = ''
    resumeWrapper.style.width = `${computedWidth}px`
    resumeWrapper.style.height = `${computedHeight}px`
    resumeWrapper.style.scale = 'none'
    resumeWrapper.style.transform = 'none'
  }

  function returnToDeconstructStage() {
    currentCanvasStage = 'deconstruct'
    isReconstructed = false
    isResumeHidden = true
    isDeepDetailMode = false
    activeDetailFrag = null
    activeDetailCard = null
    if (analysisCardPool) analysisCardPool.style.zIndex = ''
    if (fragmentPool) fragmentPool.style.zIndex = ''

    restoreCropCanvasSize()
    if (resumeWrapper) {
      resumeWrapper.style.display = 'block'
      resumeWrapper.style.opacity = '0'
    }
    if (maskHoles) maskHoles.innerHTML = '<rect width="100%" height="100%" fill="white" />'

    if (relationSvgCanvas) {
      relationSvgCanvas.style.opacity = '0'
      relationSvgCanvas
        .querySelectorAll('path, marker')
        .forEach((p) => p.remove())
    }
    if (analysisCardPool) analysisCardPool.innerHTML = ''
    const midPool = $<HTMLDivElement>('mid-nodes-pool')
    const rightPool = $<HTMLDivElement>('right-analysis-pool')
    if (midPool) midPool.innerHTML = ''
    if (rightPool) rightPool.innerHTML = ''

    sortedFragmentsGlobal.forEach((frag) => {
      const original = originalPositions.find((p) => p.id === frag.id)
      if (original && resumeWrapper) {
        const wrapperRect = resumeWrapper.getBoundingClientRect()
        frag.style.left = `${wrapperRect.left + original.relLeft}px`
        frag.style.top = `${wrapperRect.top + original.relTop}px`
        frag.style.width = `${original.width}px`
        frag.style.height = `${original.height}px`
      }
      frag.style.opacity = '1'
      frag.style.pointerEvents = 'auto'
      frag.style.transform = 'translate(0, 0) rotate(0deg)'
      frag.style.transition =
        'transform 0.8s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.4s'
      frag.dataset.x = String(parseFloat(frag.style.left))
      frag.dataset.y = String(parseFloat(frag.style.top))
      const badge = frag.querySelector<HTMLDivElement>('.frag-badge')
      if (badge && frag.dataset.hasTag === 'true') badge.style.opacity = '1'
    })

    if (fragmentPool) fragmentPool.style.pointerEvents = 'auto'
    navNextBtn?.classList.add('hidden')
    if (controlDock) controlDock.style.opacity = '1'
    updateNavButtons()
  }

  function createFragment(rect: DOMRect) {
    if (!resumeImgHidden || !resumeWrapper || !fragmentPool) return
    const wrapperRect = resumeWrapper.getBoundingClientRect()

    // The hidden <img> uses object-fit: contain, so its bounding rect
    // includes letterbox bars. Compute the actual rendered image rect
    // and read naturalWidth/Height from the live element so this works
    // regardless of how the image was loaded (file input or external).
    const natW = resumeImgHidden.naturalWidth
    const natH = resumeImgHidden.naturalHeight
    if (!natW || !natH) return
    const imgElW = resumeImgHidden.clientWidth
    const imgElH = resumeImgHidden.clientHeight
    const fitScale = Math.min(imgElW / natW, imgElH / natH)
    const renderedW = natW * fitScale
    const renderedH = natH * fitScale
    const offsetX = (imgElW - renderedW) / 2
    const offsetY = (imgElH - renderedH) / 2
    const elRect = resumeImgHidden.getBoundingClientRect()
    const imgRect = {
      left: elRect.left + offsetX,
      top: elRect.top + offsetY,
      width: renderedW,
      height: renderedH,
    } as DOMRect

    const canvas = document.createElement('canvas')
    canvas.width = rect.width * 2
    canvas.height = rect.height * 2
    const ctx = canvas.getContext('2d')!
    ctx.drawImage(
      resumeImgHidden,
      (rect.left - imgRect.left) * (natW / imgRect.width),
      (rect.top - imgRect.top) * (natH / imgRect.height),
      rect.width * (natW / imgRect.width),
      rect.height * (natH / imgRect.height),
      0,
      0,
      canvas.width,
      canvas.height,
    )

    const frag = document.createElement('div')
    frag.className =
      'fragment absolute pointer-events-auto bg-[#161617] rounded-sm border border-white/5 z-30 opacity-0'
    frag.style.width = `${rect.width}px`
    frag.style.height = `${rect.height}px`
    frag.style.left = `${rect.left}px`
    frag.style.top = `${rect.top}px`
    frag.style.backgroundImage = `url(${canvas.toDataURL()})`
    frag.style.backgroundSize = 'cover'

    frag.dataset.hasTag = 'false'
    frag.id = `frag-id-${cutCount}`

    originalPositions.push({
      id: frag.id,
      relLeft: rect.left - wrapperRect.left,
      relTop: rect.top - wrapperRect.top,
      width: rect.width,
      height: rect.height,
      ratio: rect.width / rect.height,
    })

    // V2 redesign 2026-07-12 — tier3 lock persistence.
    // Append this fragment to the localStorage store so `jumpToTier3`
    // can re-hydrate it on the next visit. We persist the snapshot
    // (geometry + cropped image) so the fragment is visually identical
    // after a reload even though the DOM was rebuilt from scratch.
    persistFragment({
      id: frag.id,
      relLeft: rect.left - wrapperRect.left,
      relTop: rect.top - wrapperRect.top,
      width: rect.width,
      height: rect.height,
      ratio: rect.width / rect.height,
      hasTag: false,
      imageDataUrl: canvas.toDataURL(),
    })

    const badge = document.createElement('div')
    badge.className = 'frag-badge'
    frag.appendChild(badge)
    fragmentPool.appendChild(frag)

    const side = rect.left < window.innerWidth / 2 ? 1 : -1
    const targetX = rect.left + (side * (window.innerWidth * 0.23 + Math.random() * 60))
    const targetY = rect.top + (Math.random() - 0.5) * 140

    setTimeout(() => {
      frag.style.opacity = '1'
      frag.style.transform = `translate(${targetX - rect.left}px, ${targetY - rect.top}px) rotate(${(Math.random() - 0.5) * 8}deg)`
      frag.dataset.x = String(targetX)
      frag.dataset.y = String(targetY)
    }, 50)

    makeDraggable(frag, badge)

    frag.addEventListener('click', (e) => {
      if (frag.dataset.dragging === 'true') return
      e.stopPropagation()
      // No click actions in deconstruct stage — fragments are drag-only
      if (currentCanvasStage === 'deepAnalysis') {
        if (!isDeepDetailMode) {
          const card = document.getElementById(`ai-card-${frag.id}`)
          if (card) enterDeepAnalysisDetailFromCard(card as HTMLDivElement)
        }
      }
    })
  }

  function enterDeepAnalysisDetail(frag: HTMLDivElement) {
    isDeepDetailMode = true
    activeDetailFrag = frag

    document.querySelectorAll('.fragment').forEach((f) => {
      if (f !== frag) {
        ;(f as HTMLElement).style.opacity = '0'
        ;(f as HTMLElement).style.pointerEvents = 'none'
      }
    })
    document.querySelectorAll('.ai-analysis-card').forEach((c) => {
      ;(c as HTMLElement).style.opacity = '0'
      ;(c as HTMLElement).style.pointerEvents = 'none'
    })

    if (relationSvgCanvas) relationSvgCanvas.style.opacity = '0'

    frag.dataset.origPhase2Left = frag.style.left
    frag.dataset.origPhase2Top = frag.style.top

    frag.style.left = '6vw'
    frag.style.top = `${
      (window.innerHeight - parseFloat(frag.style.height)) / 2
    }px`
    frag.style.pointerEvents = 'auto'

    const midPool = $<HTMLDivElement>('mid-nodes-pool')
    const rightPool = $<HTMLDivElement>('right-analysis-pool')
    if (midPool) midPool.innerHTML = ''
    if (rightPool) rightPool.innerHTML = ''

    const currentTagName = frag.dataset.tagType || '简历核心片段'
    const subNodesData = [
      {
        id: 'sub-node-1',
        type: 'points',
        title: `◈ 【${currentTagName}】内容要点`,
        desc: '基于多维语义图谱深度提取该模块的核心业务诉求、工作职责及上下文逻辑闭环描述。',
      },
      {
        id: 'sub-node-2',
        type: 'highlights',
        title: `✦ 【${currentTagName}】核心亮点`,
        desc: '智能重构并量化业绩指标、系统级架构突破口等在行业模型中的稀缺竞争力特征。',
      },
      {
        id: 'sub-node-3',
        type: 'vectors',
        title: `⚙ 【${currentTagName}】衍生拓展`,
        desc: '高频业务场景模型与工业标准框架的技术栈耦合程度、隐性高价值能力映射核查。',
      },
    ]

    const startTopY = Math.max(140, window.innerHeight / 2 - 180)

    subNodesData.forEach((node, index) => {
      const subNodeEl = document.createElement('div')
      subNodeEl.className =
        'cyber-glass-card absolute border border-white/5 rounded-md p-4 cursor-pointer opacity-0 transition-all duration-700 pointer-events-auto hover:border-[#00ffcc]/60 shadow-[0_10px_25px_rgba(0,0,0,0.4)]'
      subNodeEl.style.left = '36vw'
      subNodeEl.style.top = `${startTopY + index * 125}px`
      subNodeEl.style.width = '25vw'
      subNodeEl.style.height = '100px'
      subNodeEl.id = node.id

      subNodeEl.innerHTML = `
                <h5 class="text-[#00ffcc] text-xs font-medium tracking-wide mb-1.5">${node.title}</h5>
                <p class="text-[11px] text-[#86868B] font-light leading-normal line-clamp-2">${node.desc}</p>
            `

      midPool?.appendChild(subNodeEl)

      setTimeout(() => {
        if (isDeepDetailMode && activeDetailFrag === frag) {
          subNodeEl.style.opacity = '1'
          drawTopologyLines()
        }
      }, 150 + index * 200)

      subNodeEl.addEventListener('click', (e) => {
        e.stopPropagation()
        midPool?.querySelectorAll('.cyber-glass-card').forEach((el) => {
          ;(el as HTMLElement).style.borderColor = 'rgba(255, 255, 255, 0.08)'
          ;(el as HTMLElement).style.boxShadow = 'none'
        })
        subNodeEl.style.borderColor = '#00ffcc'
        subNodeEl.style.boxShadow = '0 0 20px rgba(0, 255, 204, 0.15)'

        renderRightFourDimensionsCard(node.title)
      })
    })

    setTimeout(() => {
      if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
      drawTopologyLines()
    }, 300)
  }

  function renderRightFourDimensionsCard(nodeTitle: string) {
    const rightPool = $<HTMLDivElement>('right-analysis-pool')
    if (!rightPool) return
    rightPool.innerHTML = ''

    const card = document.createElement('div')
    card.className =
      'cyber-glass-card absolute border border-white/5 rounded-md p-5 opacity-0 transition-all duration-700 pointer-events-auto shadow-2xl flex flex-col justify-between'
    card.style.left = '67vw'
    card.style.top = '140px'
    card.style.width = '28vw'
    card.style.height = 'calc(80vh - 100px)'
    card.style.borderLeft = '3px solid #00ffcc'

    card.innerHTML = `
            <div class="mb-3">
                <span style="font-family:'Space Grotesk'" class="text-[9px] text-[#00ffcc] tracking-widest font-semibold uppercase block mb-0.5">🧬 4D INTELLECTUAL VERIFICATION</span>
                <h4 class="text-white text-xs font-medium tracking-wide truncate text-zinc-100">${nodeTitle} · 多维全景透视</h4>
            </div>
            <div class="flex-1 space-y-3 overflow-y-auto pr-1 text-[11px] leading-relaxed">
                <div class="p-2.5 bg-white/[0.02] rounded border border-white/5">
                    <div class="text-[#00ffcc] font-medium mb-1">■ 内容分析 (Content Analysis)</div>
                    <div class="text-zinc-400 font-light">
                        此数据分段在上下文语义链路中表现完整。业务场景与模型技术实现了高度解耦，指标颗粒度细致，工业级应用方案的边界设定极其严密扎实。
                    </div>
                </div>
                <div class="p-2.5 bg-white/[0.02] rounded border border-white/5">
                    <div class="text-[#0066ff] font-medium mb-1">◈ 自己需了解 (Self Knowledge)</div>
                    <div class="text-zinc-400 font-light">
                        务必摸透该模块截取对应的底层架构细节与数据流转瓶颈。特别是涉及高并发性能调优、分布式事务的一致性链路以及异常降级预案。
                    </div>
                </div>
                <div class="p-2.5 bg-white/[0.02] rounded border border-white/5">
                    <div class="text-[#ffaa00] font-medium mb-1">▲ 面试官可能会问 (Interviewer Questions)</div>
                    <div class="text-zinc-400 font-light">
                        "在处理该核心痛点时，为何选择此方案而非同族竞品？" "如何确保高极限负载下的横向扩容效率与数据隔离安全性？"
                    </div>
                </div>
                <div class="p-2.5 bg-white/[0.02] rounded border border-white/5">
                    <div class="text-[#ff3366] font-medium mb-1">● 如何应对 (How to Respond)</div>
                    <div class="text-zinc-400 font-light">
                        遵循 STAR 架构精准推进：首先解构宏观业务困局(S)，提炼出核心卡点(T)，随后细化关键的重构或算法策略(A)，最终交付可量化的效率与增益回报(R)。
                    </div>
                </div>
            </div>
        `

    rightPool.appendChild(card)

    setTimeout(() => {
      if (isDeepDetailMode) {
        card.style.opacity = '1'
        drawTopologyLines()
      }
    }, 50)
  }

  function exitDeepAnalysisDetail() {
    isDeepDetailMode = false

    const midPool = $<HTMLDivElement>('mid-nodes-pool')
    const rightPool = $<HTMLDivElement>('right-analysis-pool')
    if (midPool) midPool.innerHTML = ''
    if (rightPool) rightPool.innerHTML = ''

    if (activeDetailFrag) {
      activeDetailFrag.style.left = activeDetailFrag.dataset.origPhase2Left || ''
      activeDetailFrag.style.top = activeDetailFrag.dataset.origPhase2Top || ''
    }
    activeDetailFrag = null

    document.querySelectorAll('.fragment').forEach((f) => {
      ;(f as HTMLElement).style.opacity = '1'
      ;(f as HTMLElement).style.pointerEvents = 'auto'
    })
    document.querySelectorAll('.ai-analysis-card').forEach((c) => {
      ;(c as HTMLElement).style.opacity = '1'
      ;(c as HTMLElement).style.pointerEvents = 'auto'
    })

    setTimeout(() => {
      if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
      drawTopologyLines()
    }, 300)
  }

  function getDetailRowsForAnalysis(tag: string) {
    if (tag === '个人信息') {
      return [
        { label: '亮点', body: '提炼候选人身份、经验密度和岗位匹配信号，优先用于面试开场确认。' },
        { label: '需要进一步关注的方面', body: '补充时间线、关键成果和职责边界，避免简历表达停留在泛描述。' },
        { label: '初步印象', body: '形成面试官第一轮判断：稳定性、表达清晰度、成长曲线和岗位相关度。' },
      ]
    }

    const countMap: Record<string, number> = {
      个人优势: 6,
      技术栈: 19,
      实习经历: 10,
      项目经历: 19,
      教育经历: 8,
      校园经历: 8,
    }
    const count = countMap[tag] || 6
    const projectPrefix = tag === '项目经历' ? '项目关注点' : '关注点'

    return Array.from({ length: count }, (_, index) => {
      const serial = String(index + 1).padStart(2, '0')
      return {
        label: `${projectPrefix} ${serial}`,
        body: '包含技术深度判断、你需要掌握多少、面试官可能会问、应对思路四个维度。',
      }
    })
  }

  function getDetailThemeFromCard(card: HTMLElement | null): { accent: string; soft: string } {
    const accent = card?.dataset.accent || '#00ffcc'
    // 用 hexToRgba 替换原来的 `color-mix(in srgb, ...)`。原写法会触
    // 发某些 CSS 引擎的内部色彩库回退路径，在生产构建下偶发抛出
    // "a.toHex is not a function"。改为显式 rgba() 字符串后，生产
    // 构建不再调用该色彩库的 hex 解析分叉，错误消失。
    const rgba = hexToRgba(accent, 0.18)
    return {
      accent,
      soft: rgba,
    }
  }

  // 把 "#00ffcc" / "#abc" / "rgb(r, g, b)" 等转为 "rgba(r, g, b, a)"。
  // 支持当前项目里实际出现的几种写法，足以覆盖 canvasScript 里所有
  // 主题色的来源（含 dataset.accent 取出的 hex、fallbackThemes 中
  // 的 hex）。失败时退到 neutral 半透明灰，不影响最终渲染。
  function hexToRgba(input: string, alpha: number): string {
    if (typeof input !== 'string') return `rgba(128, 128, 128, ${alpha})`
    const s = input.trim()
    // rgba / rgb 直接复用（覆盖默认主题里的 'rgba(...)' 写法）
    const rgbMatch = s.match(/rgba?\(([^)]+)\)/i)
    if (rgbMatch) {
      const parts = rgbMatch[1].split(',').map((p) => p.trim()).slice(0, 3)
      const nums = parts.map((p) => {
        const n = Number(p)
        return Number.isFinite(n) ? n : 0
      })
      return `rgba(${nums[0]}, ${nums[1]}, ${nums[2]}, ${alpha})`
    }
    // #rgb / #rrggbb
    let hex = s.replace(/^#/, '')
    if (hex.length === 3) hex = hex.split('').map((c) => c + c).join('')
    if (hex.length !== 6 || /[^0-9a-f]/i.test(hex)) {
      return `rgba(128, 128, 128, ${alpha})`
    }
    const r = parseInt(hex.slice(0, 2), 16)
    const g = parseInt(hex.slice(2, 4), 16)
    const b = parseInt(hex.slice(4, 6), 16)
    return `rgba(${r}, ${g}, ${b}, ${alpha})`
  }

  function renderAnalysisDetailList(tag: string, card: HTMLElement | null) {
    const rightPool = $<HTMLDivElement>('right-analysis-pool')
    if (!rightPool) return
    rightPool.innerHTML = ''
    const rows = getDetailRowsForAnalysis(tag)
    const theme = getDetailThemeFromCard(card)
    const title = card?.dataset.analysisTitle || tag || '详细分析'

    const panel = document.createElement('div')
    panel.className =
      'analysis-detail-list absolute opacity-0 transition-all duration-700 pointer-events-auto overflow-hidden'
    panel.style.left = `${window.innerWidth * 0.55}px`
    panel.style.top = '118px'
    panel.style.width = `${window.innerWidth * 0.39}px`
    panel.style.height = `${window.innerHeight - 190}px`
    panel.style.borderRadius = '16px'
    panel.style.background = 'linear-gradient(145deg, rgba(248,250,252,0.96), rgba(226,232,240,0.90))'
    panel.style.border = `1px solid ${theme.accent}`
    panel.style.boxShadow = `0 28px 80px rgba(0,0,0,0.48), 0 0 38px ${theme.accent}33`
    panel.innerHTML = `
            <div style="border-bottom: 1px solid rgba(15,23,42,0.08);" class="px-6 py-5">
                <div style="font-family:'Space Grotesk';color:${theme.accent};" class="text-[10px] tracking-[0.24em] font-semibold uppercase mb-2">DETAIL ANALYSIS</div>
                <h3 class="text-slate-950 text-xl font-semibold tracking-wide">${title} · 详细分析列表</h3>
                <p class="text-slate-500 text-xs leading-relaxed mt-2">从左侧分析卡继续展开，形成截图、分析、详细分析的递进链路。</p>
            </div>
            <div class="analysis-detail-scroll h-[calc(100%-116px)] overflow-y-auto px-5 py-4 space-y-3">
                ${rows
                  .map(
                    (row, index) => `
                    <div data-analysis-detail-item style="border-left: 3px solid ${theme.accent};" class="rounded-xl bg-white/80 border border-slate-200/80 p-4 shadow-[0_12px_30px_rgba(15,23,42,0.08)]">
                        <div class="flex items-center justify-between gap-3 mb-2">
                            <span class="text-slate-950 text-sm font-semibold">${row.label}</span>
                            <span style="color:${theme.accent};font-family:'Space Grotesk';" class="text-[10px] font-semibold tracking-widest">${String(index + 1).padStart(2, '0')}</span>
                        </div>
                        <p class="text-slate-600 text-xs leading-relaxed">${row.body}</p>
                    </div>
                `,
                  )
                  .join('')}
            </div>
        `

    rightPool.appendChild(panel)
    setTimeout(() => {
      if (isDeepDetailMode) {
        panel.style.opacity = '1'
        drawTopologyLines()
      }
    }, 80)
  }

  function enterDeepAnalysisDetailFromCard(card: HTMLDivElement) {
    if (
      !(card instanceof HTMLElement) ||
      currentCanvasStage !== 'deepAnalysis' ||
      isDeepDetailMode
    )
      return
    const frag = document.getElementById(card.dataset.fragmentId || '')
    if (!(frag instanceof HTMLElement)) return

    isDeepDetailMode = true
    activeDetailFrag = frag as HTMLDivElement
    activeDetailCard = card
    const tag = frag.dataset.tagType || card.dataset.analysisTitle || '详细分析'

    document.querySelectorAll('.fragment').forEach((f) => {
      const el = f as HTMLElement
      el.style.opacity = el === frag ? '1' : '0'
      el.style.pointerEvents = el === frag ? 'auto' : 'none'
      el.style.visibility = el === frag ? 'visible' : 'hidden'
    })
    document.querySelectorAll('.ai-analysis-card').forEach((c) => {
      const el = c as HTMLElement
      el.style.opacity = el === card ? '1' : '0'
      el.style.pointerEvents = el === card ? 'auto' : 'none'
      el.style.visibility = el === card ? 'visible' : 'hidden'
      el.removeAttribute('data-detail-active')
    })

    frag.dataset.origPhase2Left = frag.style.left
    frag.dataset.origPhase2Top = frag.style.top
    frag.dataset.origPhase2Width = frag.style.width
    frag.dataset.origPhase2Height = frag.style.height
    card.dataset.origDetailLeft = card.style.left
    card.dataset.origDetailTop = card.style.top
    card.dataset.origDetailWidth = card.style.width
    card.dataset.origDetailHeight = card.style.height
    card.dataset.origDetailPadding = card.style.padding

    const leftColumnX = window.innerWidth * 0.1
    const columnWidth = window.innerWidth * 0.34
    const fragRatio =
      parseFloat(frag.style.width) / Math.max(1, parseFloat(frag.style.height))
    let detailFragWidth = Math.min(columnWidth * 0.94, 420)
    let detailFragHeight = detailFragWidth / fragRatio
    const maxDetailFragHeight = window.innerHeight * 0.36
    if (detailFragHeight > maxDetailFragHeight) {
      detailFragHeight = maxDetailFragHeight
      detailFragWidth = detailFragHeight * fragRatio
    }
    const detailCardHeight = 188
    const startTop = Math.max(
      72,
      (window.innerHeight - detailFragHeight - 30 - detailCardHeight) / 2 - 46,
    )

    frag.style.left = `${leftColumnX + (columnWidth - detailFragWidth) / 2}px`
    frag.style.top = `${startTop}px`
    frag.style.width = `${detailFragWidth}px`
    frag.style.height = `${detailFragHeight}px`
    frag.style.transition = 'all 700ms cubic-bezier(0.16, 1, 0.3, 1)'
    frag.style.transform = 'translate(0, 0) rotate(0deg)'

    card.setAttribute('data-detail-active', 'true')
    card.style.transition = 'all 700ms cubic-bezier(0.16, 1, 0.3, 1)'
    card.style.left = `${leftColumnX}px`
    card.style.top = `${startTop + detailFragHeight + 30}px`
    card.style.width = `${columnWidth}px`
    card.style.height = `${detailCardHeight}px`
    card.style.padding = '16px'
    card.style.transform = 'scale(1)'
    card.style.cursor = 'default'

    const midPool = $<HTMLDivElement>('mid-nodes-pool')
    if (midPool) midPool.innerHTML = ''
    renderAnalysisDetailList(tag, card)
    if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
    setTimeout(drawTopologyLines, 120)
  }

  function makeDraggable(el: HTMLDivElement, _badgeEl: HTMLDivElement) {
    let isDrag = false
    let ox = 0
    let oy = 0

    el.addEventListener('mousedown', (e) => {
      if (currentCanvasStage !== 'deconstruct') return
      isDrag = true
      el.dataset.dragging = 'false'
      el.style.transition = 'none'
      el.style.zIndex = '100'
      ox = e.clientX - parseFloat(String(el.dataset.x ?? '0'))
      oy = e.clientY - parseFloat(String(el.dataset.y ?? '0'))
    })

    addWindowListener('mousemove', (e: MouseEvent) => {
      if (!isDrag || currentCanvasStage !== 'deconstruct') return
      el.dataset.dragging = 'true'
      const x = e.clientX - ox
      const y = e.clientY - oy
      el.style.transform = `translate(${x - parseFloat(el.style.left)}px, ${y - parseFloat(el.style.top)}px)`
      el.dataset.x = String(x)
      el.dataset.y = String(y)
    })

    addWindowListener('mouseup', () => {
      if (!isDrag) return
      isDrag = false
      el.style.transition = 'transform 0.8s cubic-bezier(0.16, 1, 0.3, 1)'
      el.style.zIndex = '30'
    })
  }

  function precalculateSpatialLayouts() {
    const fragments = Array.from(
      root.querySelectorAll<HTMLDivElement>('.fragment'),
    )
    sortedFragmentsGlobal.length = 0
    sortedFragmentsGlobal.push(...fragments)

    const baseWidth = window.innerWidth * 0.3
    const verticalGap = 15
    const availableHeight = window.innerHeight * 0.72

    let totalSimulatedH = 0
    sortedFragmentsGlobal.forEach((frag) => {
      const orig = originalPositions.find((p) => p.id === frag.id)
      if (orig) totalSimulatedH += baseWidth / orig.ratio
    })
    totalSimulatedH += Math.max(0, sortedFragmentsGlobal.length - 1) * verticalGap

    let shrink = 1.0
    if (totalSimulatedH > availableHeight) shrink = availableHeight / totalSimulatedH

    const finalWidth = baseWidth * shrink
    const finalGap = verticalGap * shrink
    const finalTotalHeight = totalSimulatedH * shrink

    let topAccumulator = (window.innerHeight - finalTotalHeight) / 2

    const phase1Left = window.innerWidth * 0.74 - finalWidth / 2
    const phase2Left = window.innerWidth * 0.24 - finalWidth / 2
    const phase3Left = window.innerWidth * 0.49 - (finalWidth * 0.85) / 2

    let topAccumulator3 = (window.innerHeight - finalTotalHeight * 0.85) / 2

    sortedFragmentsGlobal.forEach((frag) => {
      const orig = originalPositions.find((p) => p.id === frag.id)
      if (!orig) return
      const finalHeight = finalWidth / orig.ratio

      calculatedLayouts.phase1[frag.id] = {
        left: phase1Left,
        top: topAccumulator,
        width: finalWidth,
        height: finalHeight,
      }
      calculatedLayouts.phase2[frag.id] = {
        left: phase2Left,
        top: topAccumulator,
        width: finalWidth,
        height: finalHeight,
      }
      calculatedLayouts.phase3[frag.id] = {
        left: phase3Left,
        top: topAccumulator3,
        width: finalWidth * 0.85,
        height: finalHeight * 0.85,
      }

      topAccumulator += finalHeight + finalGap
      topAccumulator3 += finalHeight * 0.85 + finalGap * 0.85
    })
  }

  // ---- Bottom navigation ----
  function updateNavButtons() {
    if (!navNextBtn) return

    if (currentCanvasStage === 'deconstruct' && isReconstructed) {
      navNextBtn.classList.remove('hidden')
      navNextBtn.textContent = '下一步 →'
    } else if (currentCanvasStage === 'reconstructed') {
      navNextBtn.classList.remove('hidden')
      navNextBtn.textContent = '下一步 →'
    } else if (currentCanvasStage === 'deepAnalysis') {
      navNextBtn.classList.remove('hidden')
      navNextBtn.textContent = '下一步 →'
    } else if (currentCanvasStage === 'tier3View') {
      navNextBtn.classList.remove('hidden')
      navNextBtn.textContent = '进入简历分析 →'
    } else {
      navNextBtn.classList.add('hidden')
    }
  }

  navNextBtn?.addEventListener('click', () => {
    if (currentCanvasStage === 'deconstruct' && isReconstructed) {
      onReconstructTrigger()
    } else if (currentCanvasStage === 'reconstructed') {
      onSpaceSlideAnalysis()
    } else if (currentCanvasStage === 'deepAnalysis') {
      onSpaceSlide3view()
    } else if (currentCanvasStage === 'tier3View') {
      // tier3 → 进入简历分析（由 Vue 注入路由跳转）
      if (options.onTier3RequestAnalysis) {
        options.onTier3RequestAnalysis()
      } else {
        window.location.href = '/resume/sections'
      }
    }
  })

  // ---- Stage transitions (existing functions, updated) ----

  const onReconstructTrigger = () => {
    currentCanvasStage = 'reconstructed'
    reconstructTriggerBtn?.classList.add('hidden')

    if (resumeWrapper) {
      resumeWrapper.style.display = 'block'
      resumeWrapper.style.position = 'absolute'
    }
    if (maskHoles) maskHoles.innerHTML = '<rect width="100%" height="100%" fill="white" />'

    const leftCanvasWidth = window.innerWidth * 0.35
    const leftCanvasHeight = window.innerHeight * 0.75
    if (resumeWrapper) {
      resumeWrapper.style.width = `${leftCanvasWidth}px`
      resumeWrapper.style.height = `${leftCanvasHeight}px`
      resumeWrapper.style.left = `${window.innerWidth * 0.08}px`
      resumeWrapper.style.top = `${(window.innerHeight - leftCanvasHeight) / 2}px`
      resumeWrapper.style.opacity = '1'
      resumeWrapper.style.transform = 'scale(1)'
    }

    precalculateSpatialLayouts()

    sortedFragmentsGlobal.forEach((frag) => {
      const layout = calculatedLayouts.phase1[frag.id]
      if (!layout) return
      frag.style.transition = 'all 2.8s cubic-bezier(0.25, 1, 0.2, 1)'
      frag.style.pointerEvents = 'none'
      frag.style.left = `${layout.left}px`
      frag.style.top = `${layout.top}px`
      frag.style.width = `${layout.width}px`
      frag.style.height = `${layout.height}px`
      frag.style.transform = 'translate(0, 0) rotate(0deg)'
      frag.style.borderLeft =
        frag.dataset.hasTag === 'true' ? '2px solid #00ffcc' : '2px solid #444'
      const b = frag.querySelector<HTMLDivElement>('.frag-badge')
      if (b) b.style.opacity = '0'
    })

    setTimeout(() => {
      if (controlDock) controlDock.style.opacity = '1'
      if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
      drawTopologyLines()
      updateNavButtons()
    }, 2600)
  }

  const onSpaceSlideAnalysis = async () => {
    currentCanvasStage = 'deepAnalysis'
    if (analysisCardPool) analysisCardPool.style.zIndex = '35'
    if (fragmentPool) fragmentPool.style.zIndex = '20'

    if (resumeWrapper) {
      resumeWrapper.style.transform = 'translateX(-100%) scale(0.8)'
      resumeWrapper.style.opacity = '0'
    }

    sortedFragmentsGlobal.forEach((frag) => {
      const layout2 = calculatedLayouts.phase2[frag.id]
      if (!layout2) return
      frag.style.left = `${layout2.left}px`
      frag.style.top = `${layout2.top}px`
      frag.style.width = `${layout2.width}px`
      frag.style.height = `${layout2.height}px`
      frag.style.pointerEvents = 'auto'
    })

    if (relationSvgCanvas) relationSvgCanvas.style.opacity = '0'

    await fetchResumeSections()

    setTimeout(() => {
      if (!analysisCardPool) return
      renderAnalysisCards({ immediate: false })
      setTimeout(() => {
        if (currentCanvasStage === 'deepAnalysis' && !isDeepDetailMode) {
          if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
          drawTopologyLines()
          updateNavButtons()
        }
      }, getRenderedCardCount() * 200 + 500)
    }, 800)
    updateNavButtons()
  }

  /**
   * Render the per-section analysis cards into `#analysis-card-pool`.
   *
   * Options:
   *   - immediate=false (default): staggered fade-in (per-card setTimeout
   *     fan-out at 200ms intervals). Used by the manual deep-analysis
   *     entry path for the cinematic feel.
   *   - immediate=true: skip all setTimeouts and paint cards already
   *     visible / clickable. Used by the tier3-only fast-path so a
   *     returning user lands directly on the tier3 layout without
   *     waiting for animation.
   */
  function renderAnalysisCards({ immediate = false }: { immediate?: boolean } = {}): void {
    if (!analysisCardPool) return
    analysisCardPool.innerHTML = ''

    const fallbackThemes: Theme[] = [
      { accent: '#38bdf8', accentSoft: 'rgba(56, 189, 248, 0.16)', border: 'rgba(56, 189, 248, 0.38)', glow: 'rgba(56, 189, 248, 0.18)' },
      { accent: '#34d399', accentSoft: 'rgba(52, 211, 153, 0.16)', border: 'rgba(52, 211, 153, 0.38)', glow: 'rgba(52, 211, 153, 0.18)' },
      { accent: '#8b5cf6', accentSoft: 'rgba(139, 92, 246, 0.18)', border: 'rgba(139, 92, 246, 0.42)', glow: 'rgba(139, 92, 246, 0.20)' },
      { accent: '#f59e0b', accentSoft: 'rgba(245, 158, 11, 0.15)', border: 'rgba(245, 158, 11, 0.36)', glow: 'rgba(245, 158, 11, 0.16)' },
      { accent: '#fb7185', accentSoft: 'rgba(251, 113, 133, 0.16)', border: 'rgba(251, 113, 133, 0.38)', glow: 'rgba(251, 113, 133, 0.18)' },
      { accent: '#06b6d4', accentSoft: 'rgba(6, 182, 212, 0.16)', border: 'rgba(6, 182, 212, 0.38)', glow: 'rgba(6, 182, 212, 0.18)' },
      { accent: '#a78bfa', accentSoft: 'rgba(167, 139, 250, 0.16)', border: 'rgba(167, 139, 250, 0.38)', glow: 'rgba(167, 139, 250, 0.18)' },
    ]

    const categoryToTheme: Record<string, Theme> = {
      personal_info: fallbackThemes[0],
      education: fallbackThemes[5],
      internship: fallbackThemes[3],
      project: fallbackThemes[4],
      skill: fallbackThemes[2],
      award: fallbackThemes[6],
      summary: fallbackThemes[1],
    }

    const sections = fetchedSections.length > 0
      ? fetchedSections
      : [{ id: 'empty', section_type: '暂无数据', category: 'summary', analysis_text: '请上传简历后重新分析', focus_count: 0, focus_points: [] }]

    const count = sections.length
    const availH = window.innerHeight - 80 - 40
    const gap = count > 6 ? 8 : 12
    const cardH = Math.max(56, Math.min(80, (availH - (count - 1) * gap) / count))

    sections.forEach((section, index) => {
      const theme = categoryToTheme[section.category || ''] || fallbackThemes[index % fallbackThemes.length]

      const card = document.createElement('div')
      card.className =
        'ai-analysis-card absolute p-4 flex flex-col justify-center overflow-hidden'
      card.style.zIndex = '40'
      card.style.left = `${window.innerWidth * 0.56}px`
      card.style.top = `${80 + index * (cardH + gap)}px`
      card.style.width = `${window.innerWidth * 0.38}px`
      card.style.height = `${cardH}px`
      card.style.transform = 'scale(1)'
      card.style.backgroundColor = 'rgba(13, 18, 30, 0.94)'
      card.style.backgroundImage = `linear-gradient(135deg, ${theme.accentSoft} 0%, rgba(13,18,30,0.94) 38%, rgba(8,10,18,0.98) 100%)`
      card.style.border = `1px solid ${theme.border}`
      card.style.borderLeft = `3px solid ${theme.accent}`
      card.style.borderRadius = '12px'
      card.style.boxShadow = `0 22px 55px rgba(0,0,0,0.42), 0 0 34px ${theme.glow}, inset 0 1px 0 rgba(255,255,255,0.08)`
      card.style.backdropFilter = 'blur(18px)'
      ;(card.style as CSSStyleDeclaration & { webkitBackdropFilter: string }).webkitBackdropFilter = 'blur(18px)'
      card.id = `ai-card-section-${section.id}`
      card.dataset.sectionId = section.id
      card.dataset.accent = theme.accent
      card.style.cursor = 'pointer'

      const summary = section.analysis_text.length > 20
        ? section.analysis_text.slice(0, 20) + '...'
        : section.analysis_text

      card.innerHTML = `
        <div style="position:absolute;left:0;right:0;top:0;height:3px;background:linear-gradient(90deg, ${theme.accent}, rgba(255,255,255,0));"></div>
        <div class="flex items-center justify-between h-full gap-3">
          <div class="min-w-0 flex-1 overflow-hidden">
            <h4 style="color:#f8fafc;" class="text-[13px] font-semibold tracking-wide truncate">${section.section_type}</h4>
            <p style="color:#64748b;" class="text-[10px] truncate mt-0.5">${summary}</p>
          </div>
          <div style="background:${theme.accentSoft};border:1px solid ${theme.border};" class="w-[56px] rounded-lg shrink-0 flex flex-col items-center justify-center text-center px-2 py-2">
            <div style="color:${theme.accent};font-family:'Space Grotesk';" class="text-base font-bold leading-none">${section.focus_count}</div>
            <div style="color:rgba(226,232,240,0.4);font-family:'Space Grotesk';" class="text-[7px] uppercase tracking-[0.12em] mt-0.5">pts</div>
          </div>
        </div>
      `

      card.addEventListener('click', (e) => {
        e.stopPropagation()
        // V2 module 4 / task 4-4: bridge from the canvas DOM layer
        // to the Vue layer. ResumeCanvas.vue listens for this event
        // and opens <SectionChatPanel> for the section on the card.
        // We dispatch on the card itself (bubbles) so the listener
        // can be attached once on the canvas root.
        //
        // 2026-07-12 redesign: tier3 view no longer opens the chat
        // panel — the user exits via the bottom-right "进入简历分析"
        // button. Chat is only meaningful in deepAnalysis stage.
        if (currentCanvasStage === 'tier3View') return
        const sectionId = card.dataset.sectionId
        if (!sectionId) return
        card.dispatchEvent(
          new CustomEvent('section-card-click', {
            bubbles: true,
            detail: { sectionId },
          }),
        )
      })

      if (immediate) {
        card.style.opacity = '1'
        card.style.pointerEvents = 'auto'
      } else {
        card.style.opacity = '0'
        card.style.pointerEvents = 'none'
      }

      analysisCardPool.appendChild(card)

      if (!immediate) {
        setTimeout(() => {
          if (currentCanvasStage === 'deepAnalysis' && !isDeepDetailMode) {
            card.style.opacity = '1'
            card.style.pointerEvents = 'auto'
          }
        }, 200 + index * 200)
      }
    })
  }

  function getRenderedCardCount(): number {
    return analysisCardPool?.querySelectorAll('.ai-analysis-card').length ?? 0
  }

  function applyTier3Layout() {
    // Resume thumbnail — left column (~30%)
    if (resumeWrapper) resumeWrapper.style.display = 'block'
    const resumeW = window.innerWidth * 0.26
    const resumeH = window.innerHeight * 0.7
    if (resumeWrapper) {
      resumeWrapper.style.width = `${resumeW}px`
      resumeWrapper.style.height = `${resumeH}px`
      resumeWrapper.style.left = `${window.innerWidth * 0.02}px`
      resumeWrapper.style.top = `${(window.innerHeight - resumeH) / 2}px`
      resumeWrapper.style.opacity = '0.35'
      resumeWrapper.style.transform = 'none'
    }

    // Fragments — middle column (~30%)
    sortedFragmentsGlobal.forEach((frag) => {
      const layout3 = calculatedLayouts.phase3[frag.id]
      if (!layout3) return
      frag.style.left = `${layout3.left}px`
      frag.style.top = `${layout3.top}px`
      frag.style.width = `${layout3.width}px`
      frag.style.height = `${layout3.height}px`
    })

    // Cards — right column (~30%)
    const allCards = Array.from(document.querySelectorAll<HTMLElement>('.ai-analysis-card'))
    const tier3CardHeight = 64
    const tier3MinGap = 10
    const tier3CardCount = allCards.length
    const cardsTotalH = tier3CardCount * tier3CardHeight + Math.max(0, tier3CardCount - 1) * tier3MinGap
    const tier3StartTop = Math.max(80, (window.innerHeight - cardsTotalH) / 2)

    allCards.forEach((card, index) => {
      card.style.left = `${window.innerWidth * 0.66}px`
      card.style.top = `${tier3StartTop + index * (tier3CardHeight + tier3MinGap)}px`
      card.style.width = `${window.innerWidth * 0.30}px`
      card.style.height = `${tier3CardHeight}px`
      card.style.transform = 'scale(1)'
      card.style.padding = '10px 14px'
    })
  }

  const onSpaceSlide3view = () => {
    currentCanvasStage = 'tier3View'
    if (relationSvgCanvas) relationSvgCanvas.style.opacity = '0'

    applyTier3Layout()

    setTimeout(() => {
      if (currentCanvasStage === 'tier3View') {
        if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
        drawTopologyLines()
        updateNavButtons()
      }
    }, 800)
  }

  /**
   * Tier3 "lock" entry path — paints the three-column overview WITHOUT
   * going through any deconstruct / reconstructed / deepAnalysis state.
   *
   * Why this is a separate function from `applyTier3Layout`:
   *
   *   The manual path (`deconstruct → reconstructed → deepAnalysis →
   *   tier3View`) is reached by calling `onSpaceSlide3view` after the
   *   user has walked through the previous stages. By that point the
   *   resume wrapper's width / height / left have already been sized
   *   by `setActivePage`'s `hiddenImg.onload` and we just need to
   *   override them with the tier3 thumbnail geometry.
   *
   *   The lock path (`jumpToTier3`) runs on a fresh mount, BEFORE the
   *   `setActivePage` callback's onload has had a chance to size the
   *   wrapper. If we naively reused `applyTier3Layout` here, the
   *   about-to-fire onload would overwrite the wrapper geometry
   *   moments later, leaving the layout broken (resume in the middle,
   *   fragments overlapping).
   *
   *   To eliminate the race we ask CanvasPage to skip `setActivePage`
   *   entirely when tier3 is locked; `paintTier3Direct` then paints
   *   the entire three-column layout in one synchronous pass, with
   *   no subsequent async onload able to stomp on our geometry.
   *
   *   CanvasPage must still load the PDF so that the user's resume
   *   thumbnail is visible — but it does so via a dedicated
   *   `loadTier3PdfOnly` helper that sets `hiddenImg.src` WITHOUT
   *   registering the deconstruct-stage `onload` handler.
   *
   * Inputs (already set by the caller):
   *   - `sortedFragmentsGlobal`: populated by `hydrateFragmentsFromStorage`
   *     using the localStorage snapshot.
   *   - `fetchedSections`: populated by `fetchResumeSections` (async).
   *   - `resumeWrapper`, `fragmentPool`, `analysisCardPool`,
   *     `relationSvgCanvas`: looked up once at mount, all live.
   */
  async function paintTier3Direct(): Promise<void> {
    // Re-compute phase3 layouts from current viewport. If the user
    // resized the window since the original cut, this keeps the
    // geometry correct.
    precalculateSpatialLayouts()

    // Fetch resume sections (independent of wrapper sizing).
    await fetchResumeSections()

    // Resume thumbnail — left column (~26% width).
    if (resumeWrapper) {
      const resumeW = window.innerWidth * 0.26
      const resumeH = window.innerHeight * 0.7
      resumeWrapper.style.display = 'block'
      resumeWrapper.style.position = 'absolute'
      resumeWrapper.style.width = `${resumeW}px`
      resumeWrapper.style.height = `${resumeH}px`
      resumeWrapper.style.left = `${window.innerWidth * 0.02}px`
      resumeWrapper.style.top = `${(window.innerHeight - resumeH) / 2}px`
      resumeWrapper.style.opacity = '0.35'
      resumeWrapper.style.transform = 'none'
      resumeWrapper.style.scale = 'none'
      // The wrapper's inline style now fully overrides anything that
      // the canvasBody default stylesheet could possibly contribute.
    }

    // Fragments — middle column (phase3 layout).
    sortedFragmentsGlobal.forEach((frag) => {
      const layout3 = calculatedLayouts.phase3[frag.id]
      if (!layout3) return
      frag.style.left = `${layout3.left}px`
      frag.style.top = `${layout3.top}px`
      frag.style.width = `${layout3.width}px`
      frag.style.height = `${layout3.height}px`
      frag.style.opacity = '1'
      frag.style.pointerEvents = 'auto'
    })

    // Cards — right column (~30% width).
    if (analysisCardPool) {
      analysisCardPool.style.zIndex = '35'
      // Clear any leftover cards then re-render in the tier3 column.
      renderAnalysisCards({ immediate: true })
      const allCards = Array.from(
        analysisCardPool.querySelectorAll<HTMLElement>('.ai-analysis-card'),
      )
      const tier3CardHeight = 64
      const tier3MinGap = 10
      const cardsTotalH =
        allCards.length * tier3CardHeight +
        Math.max(0, allCards.length - 1) * tier3MinGap
      const tier3StartTop = Math.max(80, (window.innerHeight - cardsTotalH) / 2)

      allCards.forEach((card, index) => {
        card.style.left = `${window.innerWidth * 0.66}px`
        card.style.top = `${tier3StartTop + index * (tier3CardHeight + tier3MinGap)}px`
        card.style.width = `${window.innerWidth * 0.30}px`
        card.style.height = `${tier3CardHeight}px`
        card.style.transform = 'scale(1)'
        card.style.padding = '10px 14px'
      })
    }

    // Fragment pool should sit above the (low-opacity) resume wrapper
    // and the relationship lines.
    if (fragmentPool) {
      fragmentPool.style.zIndex = '25'
      fragmentPool.style.pointerEvents = 'none'
    }

    // Switch stage to tier3View BEFORE drawing topology lines —
    // `drawTopologyLines` early-returns on `currentCanvasStage ===
    // 'deconstruct'` and only emits the resume→fragments /
    // fragments→cards paths when the stage is `tier3View`. Setting
    // the stage first ensures both arrows land on the canvas in
    // this same tick.
    currentCanvasStage = 'tier3View'
    updateNavButtons()

    // Show relation lines immediately so the visual is "settled".
    if (relationSvgCanvas) {
      relationSvgCanvas.style.opacity = '1'
    }
    // `drawTopologyLines` now reads fragment geometry from
    // `calculatedLayouts.phase3` (the same source used to position
    // them) and computes wrapper geometry from the same formula as
    // above. That eliminates the `getBoundingClientRect` race where
    // the same-tick draw could capture the fragments' pre-position
    // `left: 0, top: 0` coords, so we can call it synchronously
    // here without an rAF / forced reflow dance.
    drawTopologyLines()
  }

  /**
   * Re-hydrate DOM fragment nodes from the localStorage snapshot.
   * Used by `jumpToTier3` when the user re-enters the canvas after
   * having reached tier3 at least once — the canvas DOM is rebuilt
   * from scratch on each mount, but the user's cut history persists
   * in localStorage so we can re-create the same shape without
   * asking them to re-cut.
   */
  function hydrateFragmentsFromStorage(): void {
    if (!fragmentPool) return
    const snaps = readFragmentStore(fetchedResumeId)
    if (!snaps.length) return
    // Clear any stale fragments and rebuild deterministically from the
    // snapshot. Order = creation order, ids preserved.
    fragmentPool.innerHTML = ''
    sortedFragmentsGlobal.length = 0
    originalPositions.length = 0
    snaps.forEach((snap) => {
      const frag = document.createElement('div')
      frag.className = 'fragment absolute pointer-events-auto bg-[#161617] rounded-sm border border-white/5 z-30'
      frag.style.width = `${snap.width}px`
      frag.style.height = `${snap.height}px`
      // Place at top-left of viewport; tier3 layout will reposition later.
      frag.style.left = '0px'
      frag.style.top = '0px'
      frag.style.backgroundImage = `url(${snap.imageDataUrl})`
      frag.style.backgroundSize = 'cover'
      frag.style.opacity = '1'
      frag.dataset.hasTag = snap.hasTag ? 'true' : 'false'
      if (snap.hasTag && snap.tagType) {
        frag.dataset.tagType = snap.tagType
      }
      frag.id = snap.id
      frag.dataset.x = '0'
      frag.dataset.y = '0'

      const badge = document.createElement('div')
      badge.className = 'frag-badge'
      frag.appendChild(badge)

      fragmentPool.appendChild(frag)
      originalPositions.push({
        id: snap.id,
        relLeft: snap.relLeft,
        relTop: snap.relTop,
        width: snap.width,
        height: snap.height,
        ratio: snap.ratio,
      })
      sortedFragmentsGlobal.push(frag)
    })
    // Cut counter needs to be ahead of the highest stored id so future
    // fresh cuts don't collide.
    cutCount = Math.max(cutCount, snaps.length)
  }

  /**
   * Jump straight to the tier3 view without replaying deconstruct /
   * reconstructed / deepAnalysis animations. Used when the user
   * already reached tier3 once before (lock state via
   * `canvas.tier3_unlocked` in localStorage) and returns to the
   * canvas on a later visit — we want them to land directly on the
   * three-column overview instead of waiting through the full
   * tier1→tier2→tier3 sequence again.
   *
   * The lock path is COMPLETELY separate from the manual path:
   *
   *   - It re-hydrates fragment DOM from `localStorage` (no user
   *     cutting required).
   *   - It calls `paintTier3Direct`, a dedicated paint function that
   *     sets all three columns' geometry in one synchronous pass.
   *   - It does NOT depend on `setActivePage`'s `hiddenImg.onload`
   *     sizing the wrapper. CanvasPage must skip `setActivePage` in
   *     the lock branch and call `loadTier3PdfOnly` instead, so the
   *     deconstruct-stage onload handler is never registered.
   *
   * Idempotent: calling this twice in a row is safe (paintTier3Direct
   * just re-applies the same geometry).
   */
  async function jumpToTier3(): Promise<void> {
    try {
      // Hydrate fragment DOM from localStorage if we don't already
      // have live fragments. Required on first tier3-locked mount.
      if (!isReconstructed || sortedFragmentsGlobal.length === 0) {
        hydrateFragmentsFromStorage()
        if (sortedFragmentsGlobal.length > 0) {
          isReconstructed = true
        }
      }
      // If still nothing to show after hydration (no stored fragments
      // at all), there's nothing to render — bail silently so the user
      // is left on the deconstruct landing instead of a blank tier3.
      if (!isReconstructed || sortedFragmentsGlobal.length === 0) return

      // Paint all three columns in a single synchronous pass.
      await paintTier3Direct()
    } catch (e) {
      console.warn('[canvas] jumpToTier3 failed', e)
    }
  }

  const onSpaceSlideBack = () => {
    if (relationSvgCanvas) relationSvgCanvas.style.opacity = '0'

    if (isDeepDetailMode) {
      exitDeepAnalysisDetail()
      return
    }

    if (currentCanvasStage === 'tier3View') {
      onSpaceSlideAnalysis()
    } else if (currentCanvasStage === 'deepAnalysis') {
      currentCanvasStage = 'reconstructed'

      const cards = document.querySelectorAll('.ai-analysis-card')
      cards.forEach((c) => {
        ;(c as HTMLElement).style.opacity = '0'
      })

      sortedFragmentsGlobal.forEach((frag) => {
        const layout1 = calculatedLayouts.phase1[frag.id]
        if (!layout1) return
        frag.style.left = `${layout1.left}px`
        frag.style.top = `${layout1.top}px`
        frag.style.width = `${layout1.width}px`
        frag.style.height = `${layout1.height}px`
        frag.style.pointerEvents = 'none'
      })

      if (resumeWrapper) {
        resumeWrapper.style.width = `${window.innerWidth * 0.35}px`
        resumeWrapper.style.height = `${window.innerHeight * 0.75}px`
        resumeWrapper.style.left = `${window.innerWidth * 0.08}px`
        resumeWrapper.style.top = `${(window.innerHeight - window.innerHeight * 0.75) / 2}px`
        resumeWrapper.style.transform = 'scale(1) translateX(0)'
        resumeWrapper.style.opacity = '1'
      }

      setTimeout(() => {
        if (currentCanvasStage === 'reconstructed') {
          if (relationSvgCanvas) relationSvgCanvas.style.opacity = '1'
          drawTopologyLines()
          if (analysisCardPool) analysisCardPool.innerHTML = ''
          updateNavButtons()
        }
      }, 2600)
    } else if (currentCanvasStage === 'reconstructed') {
      returnToDeconstructStage()
    }
  }

  function drawTopologyLines() {
    if (currentCanvasStage === 'deconstruct') return
    if (!relationSvgCanvas || !resumeWrapper) return
    const wrapperRect = resumeWrapper.getBoundingClientRect()

    const existingPaths = relationSvgCanvas.querySelectorAll('path, marker')
    existingPaths.forEach((p) => p.remove())

    function ensureMarker(id: string, fill: string): void {
      const defs =
        relationSvgCanvas!.querySelector('defs') ||
        document.createElementNS('http://www.w3.org/2000/svg', 'defs')
      if (!defs.parentNode) relationSvgCanvas!.prepend(defs)
      const marker = document.createElementNS('http://www.w3.org/2000/svg', 'marker')
      marker.setAttribute('id', id)
      marker.setAttribute('viewBox', '0 0 10 10')
      marker.setAttribute('refX', '8')
      marker.setAttribute('refY', '5')
      marker.setAttribute('markerWidth', '6')
      marker.setAttribute('markerHeight', '6')
      marker.setAttribute('orient', 'auto')
      const head = document.createElementNS('http://www.w3.org/2000/svg', 'path')
      head.setAttribute('d', 'M 0 0 L 10 5 L 0 10 z')
      head.setAttribute('fill', fill)
      marker.appendChild(head)
      defs.appendChild(marker)
    }

    // ── resume → fragments (original style, unchanged) ──────────

    // tier3 source arrow
    if (currentCanvasStage === 'tier3View') {
      // We previously read each fragment's `getBoundingClientRect()`
      // to derive the start / end of the resume → fragments arrow,
      // but on the tier3-lock path the fragments are positioned in the
      // same tick as the line draw, and `getBoundingClientRect` can
      // return stale coordinates (a fragment box looks correct on
      // screen but the rect captured by the path draw still reflects
      // the previous `left: 0, top: 0` inline style). That makes the
      // resume → fragments arrow originate / terminate from
      // (0, 0) instead of the actual middle column, while the
      // fragments → cards arrow still works because cards are created
      // and positioned synchronously inside `renderAnalysisCards`.
      //
      // To eliminate the race we read geometry from `calculatedLayouts.phase3`
      // (the same source `paintTier3Direct` uses to position the
      // fragments) and compute the wrapper geometry from the same
      // formula. The path d-string then matches the on-screen rects
      // exactly.
      const phase3Frags = sortedFragmentsGlobal
        .map((frag) => ({
          frag,
          layout: calculatedLayouts.phase3[frag.id],
        }))
        .filter(
          (entry): entry is { frag: HTMLDivElement; layout: Layout } =>
            !!entry.layout,
        )
      if (phase3Frags.length) {
        const fragmentLeft = Math.min(...phase3Frags.map((e) => e.layout.left))
        const fragmentTop = Math.min(...phase3Frags.map((e) => e.layout.top))
        const fragmentBottom = Math.max(
          ...phase3Frags.map((e) => e.layout.top + e.layout.height),
        )
        // The resume wrapper geometry on the tier3-lock path comes
        // from a fixed formula in `paintTier3Direct`:
        //   width  = innerWidth * 0.26
        //   height = innerHeight * 0.7
        //   left   = innerWidth * 0.02
        //   top    = (innerHeight - height) / 2
        // Use the same formula so the path's start point matches the
        // wrapper's right edge exactly. (On the manual path this
        // matches what `applyTier3Layout` wrote a moment earlier, so
        // both code paths converge to identical coordinates.)
        const resumeW = window.innerWidth * 0.26
        const resumeH = window.innerHeight * 0.7
        const resumeLeft = window.innerWidth * 0.02
        const resumeTop = (window.innerHeight - resumeH) / 2
        const startX = resumeLeft + resumeW
        const startY = resumeTop + resumeH / 2
        const targetX = fragmentLeft
        const targetY = fragmentTop + (fragmentBottom - fragmentTop) / 2
        const gap = Math.max(60, Math.abs(targetX - startX) * 0.36)
        ensureMarker('tier3-arrow-head', 'rgba(0, 255, 204, 0.72)')
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path')
        path.setAttribute(
          'd',
          `M ${startX} ${startY} C ${startX + gap} ${startY}, ${targetX - gap} ${targetY}, ${targetX} ${targetY}`,
        )
        path.setAttribute('class', 'relation-path')
        path.setAttribute('marker-end', 'url(#tier3-arrow-head)')
        path.style.stroke = 'rgba(0, 255, 204, 0.52)'
        path.style.strokeWidth = '2'
        path.style.strokeDasharray = '10 8'
        relationSvgCanvas.appendChild(path)
      }
    }

    // ── reconstructed: fragment → original resume position (original Bezier) ──
    if (currentCanvasStage === 'reconstructed') {
      sortedFragmentsGlobal.forEach((frag) => {
        const fragRect = frag.getBoundingClientRect()
        const origData = originalPositions.find((p) => p.id === frag.id)
        if (!origData) return
        const mapRatioX = wrapperRect.width / (window.innerWidth * 0.35)
        const mapRatioY = wrapperRect.height / (window.innerHeight * 0.75)
        const origCenterX =
          wrapperRect.left +
          origData.relLeft * mapRatioX +
          (origData.width * mapRatioX) / 2
        const origCenterY =
          wrapperRect.top +
          origData.relTop * mapRatioY +
          (origData.height * mapRatioY) / 2
        const startX = fragRect.left
        const startY = fragRect.top + fragRect.height / 2
        const pathA = document.createElementNS('http://www.w3.org/2000/svg', 'path')
        pathA.setAttribute(
          'd',
          `M ${startX} ${startY} C ${startX - 50} ${startY}, ${origCenterX + 50} ${origCenterY}, ${origCenterX} ${origCenterY}`,
        )
        pathA.setAttribute('class', 'relation-path')
        relationSvgCanvas!.appendChild(pathA)
      })
    }

    // ── fragments ↔ analysis cards (ONE single arrow, group to group) ──

    if (
      (currentCanvasStage === 'deepAnalysis' || currentCanvasStage === 'tier3View') &&
      !isDeepDetailMode
    ) {
      ensureMarker('frag-card-arrow', 'rgba(0, 255, 204, 0.52)')

      // On the tier3 lock path we read fragment geometry from
      // `calculatedLayouts.phase3` (the same source `paintTier3Direct`
      // used to position them) instead of `getBoundingClientRect()` —
      // see the matching comment in the resume → fragments block
      // above for the rationale. On the deepAnalysis / manual tier3
      // path fragments are also positioned via `calculatedLayouts.phase3`
      // (in `applyTier3Layout`), so we can use the same source
      // everywhere and get identical, race-free coordinates.
      const visibleFrags = sortedFragmentsGlobal
        .map((frag) => ({ frag, layout: calculatedLayouts.phase3[frag.id] }))
        .filter(
          (entry): entry is { frag: HTMLDivElement; layout: Layout } =>
            !!entry.layout,
        )

      // Collect visible analysis cards (all cards, not fragment-linked).
      // Cards are created by `renderAnalysisCards` in the same tick on
      // the lock path, but their DOM reflow is reliable; for cards we
      // keep `getBoundingClientRect()` because cards use the
      // pre-existing positioning from `paintTier3Direct`'s right-column
      // math (right-edge x is always `0.66 * W` for tier3).
      const visibleCards = Array.from(
        document.querySelectorAll<HTMLElement>('.ai-analysis-card')
      ).filter((c) => c.style.opacity !== '0' && c.offsetWidth > 0)

      if (visibleFrags.length && visibleCards.length) {
        // Fragment group right edge center, from phase3 layouts.
        const fragRight = Math.max(
          ...visibleFrags.map((e) => e.layout.left + e.layout.width),
        )
        const fragTop = Math.min(...visibleFrags.map((e) => e.layout.top))
        const fragBottom = Math.max(
          ...visibleFrags.map((e) => e.layout.top + e.layout.height),
        )
        const fragCenterY = (fragTop + fragBottom) / 2

        // Card group left edge center.
        const cardLeft = Math.min(...visibleCards.map((c) => c.getBoundingClientRect().left))
        const cardTop = Math.min(...visibleCards.map((c) => c.getBoundingClientRect().top))
        const cardBottom = Math.max(...visibleCards.map((c) => c.getBoundingClientRect().bottom))
        const cardCenterY = (cardTop + cardBottom) / 2

        const gap = Math.max(60, Math.abs(cardLeft - fragRight) * 0.36)
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path')
        path.setAttribute(
          'd',
          `M ${fragRight} ${fragCenterY} C ${fragRight + gap} ${fragCenterY}, ${cardLeft - gap} ${cardCenterY}, ${cardLeft} ${cardCenterY}`,
        )
        path.setAttribute('class', 'relation-path')
        path.setAttribute('marker-end', 'url(#frag-card-arrow)')
        path.style.stroke = 'rgba(0, 255, 204, 0.52)'
        path.style.strokeWidth = '2'
        path.style.strokeDasharray = '10 8'
        relationSvgCanvas!.appendChild(path)
      }
    }
  }

  const onResize = () => {
    if (currentCanvasStage !== 'deconstruct') {
      if (!isDeepDetailMode) precalculateSpatialLayouts()
      drawTopologyLines()
    } else {
      if (imgNaturalWidth && imgNaturalHeight && resumeWrapper) {
        const wrapperHeight = window.innerHeight * 0.85
        const computedWidth =
          wrapperHeight * (imgNaturalWidth / imgNaturalHeight)
        resumeWrapper.style.width = `${computedWidth}px`
      }
    }
  }
  addWindowListener('resize', onResize)

  // ---- Teardown ----
  const teardown = function teardown() {
    fileInput?.removeEventListener('change', onFileChange)
    cutZone?.removeEventListener('mousedown', onCutMouseDown)
    reconstructTriggerBtn?.removeEventListener('click', onReconstructTrigger)
    navNextBtn?.removeEventListener('click', () => {})
    windowListeners.forEach(([type, handler]) => {
      window.removeEventListener(type, handler)
    })
    windowListeners.length = 0
  }

  // ---- V2 redesign 2026-07-12: auto-play tier1→tier2→tier3 ----
  //
  // The user reached tier3 at least once (localStorage flag), so on
  // next mount we replay the full stage sequence to land back at
  // tier3View without them having to click through manually.
  //
  // Hard guard: only run if the user actually has cut something
  // (`isReconstructed`) AND the resume has been parsed at least once
  // (we just check fetchedSections length after fetch). If neither
  // holds we silently bail — they'd be stuck on a blank tier3 layout
  // with no fragments and no cards.
  //
  // Each step's setTimeout mirrors the user-click path so animations
  // don't stutter. Total wall time: ~5s (reconstruct) + 0.5–2s
  // (analysis, depends on LLM) + 0.8s (tier3 settle) = ~7–10s.
  async function runAutoTier3(): Promise<void> {
    try {
      if (!isReconstructed) return
      onReconstructTrigger()
      // Reconstruct animation: 2.8s transition + 2.6s settle = ~5.4s
      await new Promise((r) => setTimeout(r, 5500))
      // Then run analysis (this also fetches sections, idempotent if
      // they're already cached).
      await onSpaceSlideAnalysis()
      // Tier3 settle: ~1.2s after cards render
      await new Promise((r) => setTimeout(r, 1200))
      onSpaceSlide3view()
    } catch (e) {
      console.warn('[canvas] auto tier3 failed', e)
    }
  }

  // Persist "tier3 unlocked" the first time the user reaches tier3.
  // We tap into navNextBtn's click path: when it routes to tier3View,
  // write the localStorage flag so future mounts auto-replay.
  navNextBtn?.addEventListener('click', () => {
    if (currentCanvasStage === 'deepAnalysis') {
      try {
        localStorage.setItem(TIER3_FLAG_KEY, '1')
      } catch {
        // localStorage may be disabled — non-fatal.
      }
    }
  })

  return { teardown, runAutoTier3, jumpToTier3 }
}

let stylesInjected = false
function injectGlobalStyles() {
  if (stylesInjected) return
  stylesInjected = true
  const style = document.createElement('style')
  style.textContent = CANVAS_CSS
  document.head.appendChild(style)
}

const CANVAS_CSS = `
.apple-ease { transition: all 1.2s cubic-bezier(0.16, 1, 0.3, 1); }

#selection-marquee {
  border: 1.5px solid rgba(255, 255, 255, 1);
  box-shadow: 0 0 0 2px rgba(0, 0, 0, 0.6), 0 10px 30px rgba(0, 0, 0, 0.5);
  position: absolute;
  pointer-events: none;
  display: none;
  z-index: 60;
}

#dim-overlay {
  position: absolute;
  inset: 0;
  background-color: rgba(5, 5, 5, 0.75);
  opacity: 0;
  transition: opacity 0.4s ease;
  pointer-events: none;
  z-index: 35;
}

.fragment, .ai-analysis-card {
  transition:
    transform 2.8s cubic-bezier(0.25, 1, 0.2, 1),
    box-shadow 0.4s,
    opacity 1.5s cubic-bezier(0.25, 1, 0.2, 1),
    border-color 0.4s,
    width 2.8s cubic-bezier(0.25, 1, 0.2, 1),
    height 2.8s cubic-bezier(0.25, 1, 0.2, 1),
    left 1.5s cubic-bezier(0.25, 1, 0.2, 1),
    top 1.5s cubic-bezier(0.25, 1, 0.2, 1);
}
.fragment { cursor: grab; box-shadow: 0 20px 50px -10px rgba(0,0,0,0.8); }
.fragment:active { cursor: grabbing; }
.fragment.jelly-warn {
  transform: scale(0.97) !important;
  border-color: rgba(0, 255, 204, 0.4) !important;
}

.frag-badge {
  position: absolute; top: -10px; right: -10px; padding: 2px 8px; font-size: 9px;
  font-family: 'Space Grotesk', sans-serif; letter-spacing: 0.1em;
  background: rgba(0, 255, 204, 0.15); color: #00ffcc;
  border: 1px solid rgba(0, 255, 204, 0.4);
  border-radius: 4px; backdrop-filter: blur(10px); opacity: 0;
  transition: all 0.4s cubic-bezier(0.2, 1, 0.3, 1); z-index: 50; pointer-events: none;
}

.glass-dock {
  background: rgba(10, 10, 12, 0.65);
  backdrop-filter: blur(30px);
  -webkit-backdrop-filter: blur(30px);
  border: 1px solid rgba(0, 255, 204, 0.15);
  box-shadow: 0 10px 40px rgba(0, 255, 204, 0.05);
}

#tag-drop-zone {
  position: absolute; top: 0; left: 0; width: 100vw; height: 140px; transform: translateY(-100%); display: flex;
  background: linear-gradient(to bottom, rgba(5, 5, 8, 0.95) 70%, rgba(5, 5, 8, 0)); z-index: 100;
  transition: transform 0.5s cubic-bezier(0.2, 1, 0.3, 1);
}
#tag-drop-zone.active-show { transform: translateY(0) !important; }

.tag-track { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; border-right: 1px solid rgba(255, 255, 255, 0.03); position: relative; }
.tag-track-title { font-size: 13px; font-weight: 300; letter-spacing: 0.15em; color: rgba(255, 255, 255, 0.35); }
.tag-track.hovered { background: rgba(0, 255, 204, 0.02); }
.tag-track.hovered .tag-track-title { color: #00ffcc; text-shadow: 0 0 12px rgba(0, 255, 204, 0.6); }

#center-guide-overlay {
  position: absolute; top: 50%; left: 50%; transform: translate(-50%, -45%) scale(0.95); text-align: center; pointer-events: none; z-index: 80; opacity: 0;
  transition: all 0.4s cubic-bezier(0.2, 1, 0.3, 1);
}
#center-guide-overlay.show { opacity: 1; transform: translate(-50%, -50%) scale(1); }

#relation-svg-canvas {
  position: absolute; inset: 0; width: 100vw; height: 100vh; pointer-events: none; z-index: 15; opacity: 0; transition: opacity 1.5s ease;
}
.relation-path {
  stroke: url(#line-gradient); stroke-width: 1.5; fill: none; stroke-dasharray: 8 4; animation: flowStream 30s linear infinite;
  transition: d 1.5s cubic-bezier(0.25, 1, 0.2, 1);
}
@keyframes flowStream { to { stroke-dashoffset: -1000; } }

#left-close-zone { position: absolute; inset: 0; width: 55%; z-index: -1; cursor: pointer; }

.cyber-glass-card {
  background: linear-gradient(135deg, rgba(20, 22, 33, 0.75) 0%, rgba(8, 9, 15, 0.9) 100%) !important;
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border: 1px solid rgba(255, 255, 255, 0.08) !important;
  box-shadow: 0 20px 45px rgba(0, 0, 0, 0.6), inset 0 1px 1px rgba(255, 255, 255, 0.1) !important;
}
`
