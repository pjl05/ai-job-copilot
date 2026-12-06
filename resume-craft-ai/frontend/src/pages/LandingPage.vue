<script setup lang="ts">
/**
 * LandingPage — 产品宣传页（极简纸色风）
 *
 * 自上而下：
 *   1. 顶部 Nav（固定）：logo + 开始使用
 *   2. 视频介绍区（首屏）：16:9 视频占位框，videoSrc 为空时显示占位
 *   3. 功能介绍区：3 张功能卡片
 *   4. 底部 CTA + Footer
 *
 * 全程纸色背景（--bg），Fraunces 标题 + Manrope 正文，无深色区、无水墨装饰。
 * 视频地址预留：后续给 videoSrc 赋值即可自动渲染 <video>。
 */
import { onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useResumeStore } from '@/stores/resume'

const router = useRouter()
const authStore = useAuthStore()
const resumeStore = useResumeStore()

// 预留：视频地址。填入后自动渲染 <video controls>，为空时显示占位框。
const videoSrc = ref('')

// —— 滚动 reveal（极轻 fade-up）——
let observer: IntersectionObserver | null = null
onMounted(() => {
  observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) entry.target.classList.add('visible')
      })
    },
    { threshold: 0.1, rootMargin: '0px 0px -40px 0px' },
  )
  document.querySelectorAll('.lp-reveal').forEach((el) => observer?.observe(el))
})
onUnmounted(() => observer?.disconnect())

// —— CTA 跳转 ——
async function startNow() {
  if (authStore.isLoggedIn) {
    if (!resumeStore.checked) {
      try {
        await resumeStore.fetchMyResumes()
      } catch {
        /* 忽略，直接跳上传页 */
      }
    }
    router.push(resumeStore.hasResume ? '/workspace' : '/upload')
  } else {
    router.push('/login')
  }
}

const features = [
  { title: '简历解析', desc: 'AI 结构化拆解每段经历，洞察技能、项目与短板。' },
  { title: '岗位匹配', desc: '上传 JD，精算匹配度，逐条对比差距并给补强建议。' },
  { title: '面试指南', desc: '针对目标公司生成专属指南，高频问题与回答思路。' },
]
</script>

<template>
  <div class="lp">
    <!-- NAV -->
    <nav class="lp-nav">
      <div class="lp-logo">FRESUME</div>
      <button class="lp-btn" @click="startNow">开始使用</button>
    </nav>

    <!-- 视频介绍区（首屏，纯视频占位） -->
    <section class="lp-video">
      <div class="lp-video-frame lp-reveal">
        <video v-if="videoSrc" :src="videoSrc" controls class="lp-video-el"></video>
        <div v-else class="lp-video-placeholder">
          <span class="lp-play" aria-hidden="true"></span>
          <span class="lp-play-label">视频介绍</span>
        </div>
      </div>
    </section>

    <!-- 功能介绍区 -->
    <section class="lp-features" id="features">
      <div class="lp-sec-head lp-reveal">
        <h2>核心功能</h2>
        <p>从解析到投递，一站式精修你的简历。</p>
      </div>
      <div class="lp-features-grid">
        <button
          v-for="f in features"
          :key="f.title"
          class="lp-feature-card lp-reveal"
          type="button"
          @click="startNow"
        >
          <h3>{{ f.title }}</h3>
          <p>{{ f.desc }}</p>
        </button>
      </div>
    </section>

    <!-- 底部 CTA -->
    <section class="lp-cta">
      <p class="lp-cta-text lp-reveal">让每一份经历被看见。</p>
      <button class="lp-btn lp-reveal" @click="startNow">
        开始使用 <span class="arrow">→</span>
      </button>
    </section>

    <!-- FOOTER -->
    <footer class="lp-footer">
      <div class="lp-footer-logo">FRESUME</div>
      <span>© 2026 FRESUME · 保留所有权利</span>
    </footer>
  </div>
</template>

<style scoped>
/* ============================================================
   极简纸色风 · 全局 design tokens，无深色区、无水墨装饰
   ============================================================ */
.lp {
  background: var(--bg);
  color: var(--ink);
  font-family: var(--font-body);
  min-height: 100vh;
  -webkit-font-smoothing: antialiased;
}

/* —— NAV —— */
.lp-nav {
  position: fixed;
  top: 0; left: 0; right: 0;
  z-index: 100;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 18px 40px;
  background: rgba(242, 237, 227, 0.85);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--line);
}
.lp-logo {
  font-family: var(--font-display);
  font-size: 1.3rem;
  font-weight: 600;
  letter-spacing: 0.05em;
  color: var(--ink);
}

/* —— 通用按钮 —— */
.lp-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 10px 22px;
  background: var(--ink);
  color: var(--bg);
  border: 1px solid var(--ink);
  border-radius: 999px;
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.05em;
  cursor: pointer;
  transition: background 0.2s, border-color 0.2s, transform 0.2s;
}
.lp-btn:hover {
  background: var(--accent);
  border-color: var(--accent);
  transform: translateY(-1px);
}
.lp-btn .arrow {
  font-family: var(--font-display);
  font-size: 16px;
}

/* —— 视频介绍区 —— */
.lp-video {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 100px 0 60px;
}
.lp-video-frame {
  width: 100%;
  aspect-ratio: 16 / 9;
  background: var(--paper);
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.lp-video-el {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.lp-video-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  color: var(--muted);
}
.lp-play {
  width: 64px;
  height: 64px;
  border-radius: 50%;
  border: 1px solid var(--ink);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: background 0.2s, border-color 0.2s;
}
.lp-play::before {
  content: '';
  display: block;
  width: 0;
  height: 0;
  border-style: solid;
  border-width: 9px 0 9px 14px;
  border-color: transparent transparent transparent var(--ink);
  margin-left: 4px;
  transition: border-color 0.2s;
}
.lp-video-frame:hover .lp-play {
  background: var(--ink);
}
.lp-video-frame:hover .lp-play::before {
  border-color: transparent transparent transparent var(--bg);
}
.lp-play-label {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.2em;
  text-transform: uppercase;
  color: var(--muted);
}

/* —— 功能介绍区 —— */
.lp-features {
  max-width: 1200px;
  margin: 0 auto;
  padding: 80px 40px;
}
.lp-sec-head {
  margin-bottom: 48px;
}
.lp-sec-head h2 {
  font-family: var(--font-display);
  font-size: clamp(1.8rem, 3vw, 2.6rem);
  font-weight: 500;
  letter-spacing: -0.01em;
  margin: 0 0 12px;
  color: var(--ink);
}
.lp-sec-head p {
  font-size: 15px;
  color: var(--muted);
  margin: 0;
}
.lp-features-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 20px;
}
.lp-feature-card {
  text-align: left;
  padding: 32px 28px;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 10px;
  cursor: pointer;
  transition: border-color 0.2s, transform 0.2s, background 0.2s;
}
.lp-feature-card:hover {
  border-color: var(--ink);
  transform: translateY(-2px);
  background: var(--bg);
}
.lp-feature-card h3 {
  font-family: var(--font-display);
  font-size: 1.25rem;
  font-weight: 600;
  margin: 0 0 12px;
  color: var(--ink);
}
.lp-feature-card p {
  font-size: 14px;
  line-height: 1.7;
  color: var(--muted);
  margin: 0;
}

/* —— 底部 CTA —— */
.lp-cta {
  text-align: center;
  padding: 100px 40px;
  border-top: 1px solid var(--line);
}
.lp-cta-text {
  font-family: var(--font-display);
  font-size: clamp(1.5rem, 2.5vw, 2.2rem);
  font-weight: 500;
  color: var(--ink);
  margin: 0 0 32px;
  letter-spacing: -0.01em;
}

/* —— FOOTER —— */
.lp-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 28px 40px;
  border-top: 1px solid var(--line);
  flex-wrap: wrap;
  gap: 12px;
}
.lp-footer-logo {
  font-family: var(--font-display);
  font-size: 1.1rem;
  font-weight: 600;
  letter-spacing: 0.05em;
  color: var(--ink);
}
.lp-footer span {
  font-size: 12px;
  color: var(--muted);
  letter-spacing: 0.05em;
}

/* —— reveal 入场 —— */
.lp-reveal {
  opacity: 0;
  transform: translateY(20px);
  transition: opacity 0.7s ease, transform 0.7s cubic-bezier(0.2, 0.7, 0.2, 1);
}
.lp-reveal.visible {
  opacity: 1;
  transform: translateY(0);
}

/* —— 响应式 —— */
@media (max-width: 768px) {
  .lp-nav { padding: 14px 20px; }
  .lp-video { padding: 90px 0 40px; }
  .lp-features { padding: 60px 20px; }
  .lp-features-grid { grid-template-columns: 1fr; }
  .lp-cta { padding: 60px 20px; }
  .lp-footer {
    padding: 20px;
    flex-direction: column;
    text-align: center;
  }
}

@media (prefers-reduced-motion: reduce) {
  .lp-reveal {
    opacity: 1;
    transform: none;
    transition: none;
  }
  .lp-btn,
  .lp-feature-card,
  .lp-play { transition: none; }
}
</style>
