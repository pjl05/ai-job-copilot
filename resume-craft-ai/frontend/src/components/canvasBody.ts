/**
 * Static HTML structure for the resume canvas, ported from
 * apps/web/public/resume-body.html. Kept as a string so it can be
 * injected into ResumeCanvas.vue via v-html exactly once.
 */
export const CANVAS_BODY_HTML = /* html */ `
<svg id="relation-svg-canvas">
  <defs>
    <linearGradient id="line-gradient" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#0066ff" stop-opacity="0.1" />
      <stop offset="50%" stop-color="#00ffcc" stop-opacity="0.7" />
      <stop offset="100%" stop-color="#00ffcc" stop-opacity="0.2" />
    </linearGradient>
  </defs>
</svg>

<button
  id="nav-next-btn"
  class="hidden fixed bottom-8 right-8 z-50 text-[#00ffcc] hover:scale-105 text-[12px] tracking-[0.2em] font-medium transition-all duration-300 bg-[#00ffcc]/10 border border-[#00ffcc]/30 px-6 py-3 rounded-full"
>
  下一步 →
</button>

<div id="stage-upload" class="z-50 text-center apple-ease cursor-pointer group">
  <input type="file" id="file-input" class="hidden" accept="image/*" />
  <div id="stage-upload-trigger" class="p-24 relative">
    <h1
      style="font-family: 'Space Grotesk', sans-serif"
      class="text-white text-3xl font-light tracking-[0.25em] opacity-90 group-hover:text-[#00ffcc] transition-all duration-500"
    >
      RESUME DECONSTRUCT
    </h1>
    <p class="text-[#86868B] text-[10px] tracking-[0.3em] uppercase mt-5 opacity-50">
      点击加载简历图像进行粒子拆解
    </p>
  </div>
</div>

<div
  id="canvas-container"
  class="z-10 hidden"
  style="position: absolute; inset: 0; display: none; align-items: center; justify-content: center; padding-top: 92px; padding-bottom: 32px; box-sizing: border-box"
>
  <div
    id="resume-wrapper"
    class="shadow-[0_40px_100px_rgba(0,0,0,0.8)]"
    style="position: relative; flex: 0 0 auto; overflow: visible; opacity: 0; transition: opacity 700ms cubic-bezier(0.16, 1, 0.3, 1), box-shadow 700ms cubic-bezier(0.16, 1, 0.3, 1)"
  >
    <div id="mask-container" class="pointer-events-none z-10" style="position: absolute; inset: 0">
      <svg id="svg-mask-root" width="100%" height="100%" style="display: block; width: 100%; height: 100%">
        <defs>
          <mask id="resume-holes">
            <rect width="100%" height="100%" fill="white" />
          </mask>
        </defs>
        <image id="resume-svg-img" width="100%" height="100%" preserveAspectRatio="xMidYMid meet" mask="url(#resume-holes)"></image>
      </svg>
    </div>
    <img
      id="resume-img-hidden"
      class="opacity-0 pointer-events-none"
      style="display: block; width: 100%; height: 100%; object-fit: contain"
      src=""
      alt=""
    />
    <div id="dim-overlay"></div>
    <div id="selection-marquee"></div>
    <div id="cut-zone" class="cursor-crosshair z-40" style="position: absolute; inset: 0"></div>
  </div>
</div>

<div id="fragment-pool" class="absolute inset-0 z-20 pointer-events-none"></div>
<div id="analysis-card-pool" class="absolute inset-0 z-20 pointer-events-none"></div>
<div id="mid-nodes-pool" class="absolute inset-0 z-20 pointer-events-none"></div>
<div id="right-analysis-pool" class="absolute inset-0 z-20 pointer-events-none"></div>
`
