# FRESUME Frontend (Vue 3)

A Vue 3 + Vite + TypeScript port of the original Next.js "RESUME DECONSTRUCT" canvas.

This is a **frontend-only prototype** — no backend, no auth. You upload a local image
and the entire interaction loop runs in the browser.

## Features (parity with the original)

- "RESUME DECONSTRUCT" stage with click-to-upload
- Marquee crop on the loaded resume image
- Drag-and-drop fragments into 5 tag tracks (个人信息 / 个人优势 / 技术栈 / 实习经历 / 项目经历)
- Per-fragment "guide overlay" + side analysis panel (focus mode)
- "粒子回溯并生成关联" reconstruction stage (Phase 1 → right column)
- "深度关联分析 ➔" deep-analysis stage with per-fragment analysis cards (Phase 2)
- Per-card drilldown with three-column topology (fragment → sub-nodes → 4D card)
- "三级视图全景 ◈" tier-3 view (Phase 3, compressed)
- Animated SVG topology lines between fragments and analysis cards
- Full back-stack navigation through the four stages

## Stack

- Vue 3 (Composition API, `<script setup>`)
- TypeScript
- Vite 6
- Pinia (installed but not used — reserved for future auth)
- Tailwind v4 (via `@tailwindcss/postcss`)

## Getting started

```bash
cd D:\person_ai_projects\FRESUME\frontend
npm install
npm run dev
```

Open http://localhost:5173

## Project layout

```
src/
├── main.ts                    # Vite entry, mounts <App/>, registers Pinia
├── App.vue                    # Root layout: full-screen <ResumeCanvas/>
├── styles/
│   └── globals.css            # Tailwind + canvas container styles
└── components/
    ├── ResumeCanvas.vue       # Vue shell: container + v-html
    ├── canvasBody.ts          # Static HTML structure (ported from resume-body.html)
    └── canvasScript.ts        # Full interaction logic (ported from resume-script.html)
```

`canvasScript.ts` returns a teardown function from `mountCanvasLogic(root)` so the
component is fully reactive: unmount detaches every window listener and DOM mutation.
