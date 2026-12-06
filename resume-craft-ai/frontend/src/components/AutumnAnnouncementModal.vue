<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'

const props = defineProps<{
  totalCount?: number
}>()

const router = useRouter()
const show = ref(false)
const STORAGE_KEY = 'dashboard_autumn_notice_dismissed_v1'

onMounted(() => {
  try {
    const dismissed = localStorage.getItem(STORAGE_KEY)
    if (!dismissed) show.value = true
  } catch {
    show.value = true
  }
})

function dismiss() {
  show.value = false
  try {
    localStorage.setItem(STORAGE_KEY, '1')
  } catch {
    /* localStorage 被禁：不持久化，不影响功能 */
  }
}

function goAutumnSource() {
  dismiss()
  router.push('/autumn-source')
}
</script>

<template>
  <Teleport to="body">
    <Transition name="cj-modal">
      <div
        v-if="show"
        class="cj-modal-mask"
        role="dialog"
        aria-modal="true"
        aria-labelledby="dash-autumn-title"
        @click.self="dismiss"
      >
        <article class="cj-modal">
          <!-- 纸面切口 / 角标 -->
          <div class="cj-modal-corner cj-modal-corner-tl" aria-hidden="true"></div>
          <div class="cj-modal-corner cj-modal-corner-tr" aria-hidden="true"></div>
          <div class="cj-modal-corner cj-modal-corner-bl" aria-hidden="true"></div>
          <div class="cj-modal-corner cj-modal-corner-br" aria-hidden="true"></div>

          <!-- 头部 -->
          <header class="cj-modal-head">
            <div class="cj-modal-head-left">
              <div class="cj-modal-eyebrow">
                <span class="cj-modal-eyebrow-slash">/</span>
                <span class="mono-tag mono-tag-accent">秋招信息源</span>
                <span class="mono-tag">2026 / 07 通知</span>
              </div>
              <h2 id="dash-autumn-title" class="cj-modal-title font-display">
                秋 招 信 息 源
              </h2>
              <p class="cj-modal-subtitle mono-tag">
                FRESUME · 2026 · 7 · 秋招提前批进行中 · 每日更新
              </p>
            </div>
            <button
              class="cj-modal-close"
              type="button"
              aria-label="关闭"
              @click="dismiss"
            >
              ✕
            </button>
          </header>

          <!-- 主体：左 70% 内容 / 右 30% 数据条 -->
          <div class="cj-modal-body">
            <div class="cj-modal-content">
              <p class="cj-modal-lead">
                <span class="cj-modal-pill">27 届秋招提前批</span>
                已开启，我们为你实时聚合各厂招聘信息。
              </p>

              <p class="cj-modal-text">
                每日更新<strong class="cj-modal-strong">大厂官方招聘截图</strong> +
                <strong class="cj-modal-strong">直达投递链接</strong>，
                <span class="cj-modal-hl">一键跳转官网</span>，不再满网搜寻。
              </p>

              <p class="cj-modal-text cj-modal-pain">
                从此不再<span class="cj-modal-strike">满网搜 JD</span>、
                <span class="cj-modal-strike">纠结方向</span>、
                <span class="cj-modal-strike">错过 deadline</span>。
              </p>

              <!-- 功能亮点 -->
              <div class="cj-modal-roadmap">
                <div class="cj-modal-roadmap-head">
                  <span class="mono-tag mono-tag-accent">功能亮点</span>
                  <span class="mono-tag">截图 · 链接 · 截止日</span>
                </div>
                <ol class="cj-modal-steps">
                  <li>
                    <span class="cj-modal-step-ix mono-tag">01</span>
                    <div>
                      <h4>截图直击</h4>
                      <p>官方招聘页面截图，一眼看清岗位要求</p>
                    </div>
                  </li>
                  <li>
                    <span class="cj-modal-step-ix mono-tag">02</span>
                    <div>
                      <h4>直达投递</h4>
                      <p>点击卡片直达官网投递入口，无需中转</p>
                    </div>
                  </li>
                  <li>
                    <span class="cj-modal-step-ix mono-tag">03</span>
                    <div>
                      <h4>截止提醒</h4>
                      <p>标注截止日期，即将到期的优先展示</p>
                    </div>
                  </li>
                </ol>
              </div>
            </div>

            <!-- 右侧：统计侧栏 -->
            <aside class="cj-modal-aside">
              <div class="cj-modal-stat">
                <span class="cj-modal-stat-eyebrow mono-tag">收录状态</span>
                <span class="cj-modal-stat-num font-display">{{ totalCount ?? '—' }}</span>
                <span class="cj-modal-stat-meta mono-tag">持续更新中</span>
              </div>
              <div class="cj-modal-stat cj-modal-stat-warm">
                <span class="cj-modal-stat-eyebrow mono-tag">当前阶段</span>
                <span class="cj-modal-stat-num-sm font-display">提前批</span>
                <span class="cj-modal-stat-meta mono-tag">8 月正式批开启</span>
              </div>
              <div class="cj-modal-tip">
                <span class="mono-tag mono-tag-accent">TIP</span>
                <p>
                  建议先<strong>完成简历上传与解析</strong>，
                  后续可结合画像获取个性化大厂推荐。
                </p>
              </div>
            </aside>
          </div>

          <!-- 底部：操作 -->
          <footer class="cj-modal-foot">
            <div class="cj-modal-foot-left mono-tag">
              本次提醒会在浏览器中记录一次 · 再次进入不再打扰
            </div>
            <div class="cj-modal-foot-right">
              <button
                type="button"
                class="btn btn-ghost"
                @click="dismiss"
              >
                <span>我知道了</span>
              </button>
              <button
                type="button"
                class="btn"
                @click="goAutumnSource"
              >
                <span>查看秋招信息源</span>
                <span class="arrow">→</span>
              </button>
            </div>
          </footer>
        </article>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
/* ============================================================
   秋招信息源 · 弹窗（纸色 Modal）
   —— 与 globals.css 纸面色板保持一致：bg / ink / accent
   ============================================================ */

/* —— 蒙层 —— */
.cj-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: rgba(10, 14, 26, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
}

/* —— 弹窗主体（纸面）—— */
.cj-modal {
  position: relative;
  width: 100%;
  max-width: 820px;
  max-height: calc(100vh - 48px);
  overflow-y: auto;
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--ink);
  box-shadow: 8px 8px 0 var(--ink);
  background-image:
    radial-gradient(900px 380px at 95% -10%, rgba(230, 74, 31, .08), transparent 60%),
    radial-gradient(700px 320px at -10% 110%, rgba(14, 124, 102, .06), transparent 60%),
    url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='220' height='220'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 0.05  0 0 0 0 0.05  0 0 0 0 0.05  0 0 0 0 0.5 0'/></filter><rect width='100%25' height='100%25' filter='url(%23n)' opacity='.18'/></svg>");
}

/* —— 四角「对位」标线 —— */
.cj-modal-corner {
  position: absolute;
  width: 16px;
  height: 16px;
  border-color: var(--accent);
  border-style: solid;
  border-width: 0;
}
.cj-modal-corner-tl { top: 10px;    left: 10px;    border-top-width: 1px;    border-left-width: 1px; }
.cj-modal-corner-tr { top: 10px;    right: 10px;   border-top-width: 1px;    border-right-width: 1px; }
.cj-modal-corner-bl { bottom: 10px; left: 10px;    border-bottom-width: 1px; border-left-width: 1px; }
.cj-modal-corner-br { bottom: 10px; right: 10px;   border-bottom-width: 1px; border-right-width: 1px; }

/* —— 头部 —— */
.cj-modal-head {
  position: relative;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  padding: 36px 40px 24px;
  border-bottom: 1px solid var(--line);
}
.cj-modal-head-left { min-width: 0; }
.cj-modal-eyebrow {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.cj-modal-eyebrow-slash {
  font-family: var(--font-mono);
  color: var(--accent);
  font-weight: 700;
  font-size: 18px;
  line-height: 1;
}
.cj-modal-title {
  margin: 0 0 6px;
  font-size: 42px;
  font-weight: 700;
  letter-spacing: 0.18em;
  line-height: 1.1;
  color: var(--ink);
}
.cj-modal-subtitle {
  color: var(--muted);
  margin: 0;
}
.cj-modal-close {
  flex-shrink: 0;
  width: 40px;
  height: 40px;
  border: 1px solid var(--ink);
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
  font-size: 16px;
  font-family: var(--font-mono);
  transition: background .2s, color .2s, transform .2s;
}
.cj-modal-close:hover {
  background: var(--ink);
  color: var(--bg);
  transform: rotate(90deg);
}

/* —— 主体两栏 —— */
.cj-modal-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 0;
}
.cj-modal-content {
  padding: 28px 40px 24px;
  border-right: 1px solid var(--line);
}
.cj-modal-aside {
  padding: 28px 28px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  background: var(--bg-deep);
}

@media (max-width: 760px) {
  .cj-modal-body { grid-template-columns: 1fr; }
  .cj-modal-content { border-right: 0; border-bottom: 1px solid var(--line); }
  .cj-modal-head { padding: 28px 24px 20px; }
  .cj-modal-content { padding: 24px; }
  .cj-modal-aside { padding: 24px; }
  .cj-modal-title { font-size: 32px; letter-spacing: 0.14em; }
}

/* —— 正文排版 —— */
.cj-modal-lead {
  font-size: 16px;
  line-height: 1.85;
  color: var(--ink);
  margin: 0 0 18px;
  font-weight: 500;
}
.cj-modal-text {
  font-size: 14px;
  line-height: 1.9;
  color: var(--ink-soft);
  margin: 0 0 14px;
}
.cj-modal-pain {
  margin-top: 18px;
  padding-top: 18px;
  border-top: 1px dashed var(--line);
}
.cj-modal-num {
  display: inline-block;
  font-family: var(--font-mono);
  font-weight: 700;
  color: var(--accent);
  font-size: 1.1em;
  padding: 0 2px;
}
.cj-modal-strong {
  color: var(--ink);
  font-weight: 700;
  border-bottom: 1px solid var(--accent);
  padding-bottom: 1px;
}
.cj-modal-hl {
  color: var(--accent);
  font-weight: 600;
  font-style: normal;
}
.cj-modal-strike {
  color: var(--muted);
  text-decoration: line-through;
  text-decoration-color: var(--accent);
  text-decoration-thickness: 1.5px;
  font-style: normal;
}
.cj-modal-pill {
  display: inline-block;
  padding: 1px 8px;
  margin: 0 2px;
  font-size: 13px;
  font-weight: 600;
  color: var(--bg);
  background: var(--accent);
  border-radius: 2px;
  letter-spacing: 0.02em;
}

/* —— 路线图 —— */
.cj-modal-roadmap {
  margin-top: 24px;
  padding-top: 22px;
  border-top: 1px solid var(--line);
}
.cj-modal-roadmap-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}
.cj-modal-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0;
}
.cj-modal-steps li {
  display: grid;
  grid-template-columns: 60px 1fr;
  gap: 14px;
  align-items: start;
  padding: 14px 0;
  border-top: 1px solid var(--line-soft);
}
.cj-modal-steps li:first-child { border-top: 0; padding-top: 0; }
.cj-modal-step-ix {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  align-self: start;
  margin-top: 2px;
  padding: 4px 8px;
  border: 1px solid var(--ink);
  color: var(--ink);
  font-weight: 600;
  letter-spacing: 0.18em;
  background: var(--bg);
}
.cj-modal-steps h4 {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
}
.cj-modal-steps p {
  margin: 0;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.7;
}

/* —— 侧栏统计卡 —— */
.cj-modal-stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px 14px;
  border: 1px solid var(--ink);
  background: var(--bg);
}
.cj-modal-stat-eyebrow {
  color: var(--muted);
}
.cj-modal-stat-num {
  font-size: 56px;
  line-height: 1;
  font-weight: 700;
  color: var(--ink);
  margin: 2px 0;
}
.cj-modal-stat-num-sm {
  font-size: 22px;
  line-height: 1.1;
  font-weight: 700;
  color: var(--ink);
  margin: 2px 0;
  letter-spacing: 0.04em;
}
.cj-modal-stat-warm {
  background: var(--accent);
  border-color: var(--accent);
}
.cj-modal-stat-warm .cj-modal-stat-eyebrow,
.cj-modal-stat-warm .cj-modal-stat-meta {
  color: var(--bg);
  opacity: 0.85;
}
.cj-modal-stat-warm .cj-modal-stat-num-sm {
  color: var(--bg);
}
.cj-modal-stat-meta {
  color: var(--muted);
}

.cj-modal-tip {
  padding: 14px;
  border: 1px dashed var(--line);
  background: var(--bg);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cj-modal-tip p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-soft);
}
.cj-modal-tip strong {
  color: var(--accent);
  font-weight: 700;
}

/* —— 底部操作 —— */
.cj-modal-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 18px 40px 28px;
  border-top: 1px solid var(--line);
  background: var(--bg);
}
.cj-modal-foot-left {
  color: var(--muted);
  letter-spacing: 0.16em;
  font-size: 10.5px;
}
.cj-modal-foot-right {
  display: flex;
  align-items: center;
  gap: 10px;
}
@media (max-width: 760px) {
  .cj-modal-foot { padding: 18px 24px 24px; }
  .cj-modal-foot-left { width: 100%; }
}

/* —— 进 / 出动画 —— */
.cj-modal-enter-active,
.cj-modal-leave-active {
  transition: opacity .26s ease;
}
.cj-modal-enter-active .cj-modal,
.cj-modal-leave-active .cj-modal {
  transition: transform .28s cubic-bezier(.2, .7, .2, 1), opacity .28s ease;
}
.cj-modal-enter-from,
.cj-modal-leave-to {
  opacity: 0;
}
.cj-modal-enter-from .cj-modal,
.cj-modal-leave-to .cj-modal {
  transform: translateY(14px) scale(0.98);
  opacity: 0;
}
</style>
