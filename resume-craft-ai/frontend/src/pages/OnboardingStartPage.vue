<script setup lang="ts">
/**
 * OnboardingStartPage —— 注册后开始方式选择页
 *
 * 2026-08-04 新增。注册成功后 LoginPage 跳到这里, 用户在两个路径中选一个:
 *   1. 刚开始准备求职 → /onboarding/guided (引导式生成简历)
 *   2. 已有自己的简历  → /upload
 *
 * 2026-08-27：5 项个人信息必填不再放在这里。本页只负责"选择开始方式"，
 *           必填推迟到首次进入「个人知识库 /wall/knowledge」时由路由守卫触发。
 * 不带后端调用, 不需要加载状态.
 */
import { useRouter } from 'vue-router'

const router = useRouter()

function pickGuided() {
  // 引导式生成简历：不再先强制必填
  router.replace('/onboarding/guided')
}

function pickUpload() {
  // 上传简历：不再先强制必填
  router.replace('/upload')
}

function pickQuickTry() {
  // 快速体验：暂未开放，仅提示
  alert('功能开发中，敬请期待')
}
</script>

<template>
  <div class="onb-wrap">
    <div class="onb-shell">
      <header class="onb-head">
        <!-- <span class="mono-tag mono-tag-accent">§ 01 · 欢迎</span> -->
        <h1 class="onb-title">你想怎么开始？</h1>
        <!-- <p class="onb-sub">选一个方式，先补全 4 类个人信息，再走下一步。</p> -->
      </header>

      <div class="onb-choices">
        <button class="onb-card" type="button" @click="pickGuided">
          <div class="onb-card-head">
            <span class="onb-card-ix">01</span>
            <h2 class="onb-card-title">刚开始准备求职</h2>
          </div>
          <p class="onb-card-desc">还没有简历，跟着引导 5 分钟生成第一份。</p>
          <span class="onb-card-arrow">→</span>
        </button>

        <button class="onb-card" type="button" @click="pickUpload">
          <div class="onb-card-head">
            <span class="onb-card-ix">02</span>
            <h2 class="onb-card-title">我已有自己的简历</h2>
          </div>
          <p class="onb-card-desc">直接上传 .docx，系统自动解析并结构化。</p>
          <span class="onb-card-arrow">→</span>
        </button>
 <!--
        <button class="onb-card onb-card-muted" type="button" @click="pickQuickTry">
          <div class="onb-card-head">
            <span class="onb-card-ix">03</span>
            <h2 class="onb-card-title">快速体验感受效果</h2>
            
          </div>
          <p class="onb-card-desc">无需注册信息，秒级感受产品核心功能。</p>
          <span class="onb-card-arrow">→</span>
        </button>
        -->
      </div>
    </div>
  </div>
</template>

<style scoped>
.onb-wrap {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 60px 24px 40px;
}

.onb-shell {
  width: 100%;
  max-width: 640px;
}

/* —— 头部 —— */
.onb-head {
  text-align: center;
  margin-bottom: 36px;
}
.onb-head .mono-tag {
  display: inline-block;
  margin-bottom: 14px;
}
.onb-title {
  font-family: var(--font-serif-cn);
  font-size: 36px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--ink);
  margin: 0 0 10px;
}
.onb-sub {
  font-family: var(--font-body);
  font-size: 15px;
  color: var(--muted);
  margin: 0;
}

/* —— 选项卡 —— */
.onb-choices {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.onb-card {
  position: relative;
  display: block;
  width: 100%;
  text-align: left;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: 22px 26px;
  cursor: pointer;
  transition: transform .2s ease, border-color .2s ease, box-shadow .2s ease, background .2s ease;
  font-family: var(--font-body);
  color: var(--ink);
}
.onb-card:hover {
  transform: translate(-2px, -2px);
  border-color: var(--ink);
  background: var(--bg);
  box-shadow: 6px 6px 0 var(--ink);
}
.onb-card-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 6px;
}
.onb-card-ix {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: var(--accent);
}
.onb-card-title {
  font-family: var(--font-serif-cn);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--ink);
  margin: 0;
}
.onb-card-desc {
  font-family: var(--font-body);
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink-soft);
  margin: 0 0 0 36px;
}
.onb-card-arrow {
  position: absolute;
  right: 24px;
  top: 50%;
  transform: translateY(-50%);
  font-family: var(--font-display);
  font-size: 22px;
  color: var(--muted);
  transition: transform .2s ease, color .2s ease;
}
.onb-card:hover .onb-card-arrow {
  transform: translateY(-50%) translateX(4px);
  color: var(--accent);
}

/* —— 开发中 / 弱化卡片 —— */
.onb-card-muted {
  background: var(--bg);
  border-style: dashed;
  opacity: .92;
}
.onb-card-muted .onb-card-title {
  color: var(--ink-soft);
}
.onb-card-badge {
  margin-left: auto;
  padding: 2px 8px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--accent);
  background: var(--paper);
  border: 1px solid var(--accent);
  border-radius: 999px;
}
.onb-card-muted:hover {
  transform: translate(-2px, -2px);
  border-color: var(--accent);
  background: var(--paper);
  box-shadow: 6px 6px 0 var(--accent);
}

@media (max-width: 540px) {
  .onb-title { font-size: 28px; }
  .onb-card { padding: 18px 20px; }
  .onb-card-desc { margin-left: 30px; }
  .onb-card-arrow { right: 16px; }
}
</style>
