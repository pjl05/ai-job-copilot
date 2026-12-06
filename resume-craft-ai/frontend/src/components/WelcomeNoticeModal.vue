<script setup lang="ts">
/**
 * WelcomeNoticeModal —— 首次登录 / 注册后展示的项目阶段说明弹窗。
 *
 * 全局唯一实例，由 App.vue 挂载；通过 useWelcomeNoticeStore 控制可见性。
 *
 * 设计风格（2026-09-01 重构）：简约黑白灰，去除所有彩色徽章 / 图标 / 渐变。
 */
import { useWelcomeNoticeStore } from '../stores/welcomeNotice'

const store = useWelcomeNoticeStore()

// 已支持功能
const supportedFeatures = [
  '个人知识库',
  '简历分析（上传简历后对简历中每一个点进行详细分析与修改）',
  '从 0 生成简历（重构你的简历，更加规范、更加简洁）',
  '简历匹配（只需上传岗位截图就能生成匹配岗位的简历）',
  '秋招以及大厂信息源',
  '一键填充网申信息的浏览器插件',
]

// 未来即将上线的功能
const upcomingFeatures = [
  '面试模拟',
  { text: '面试助手（', strong: '内部机密 · 私发', suffix: '）' },
  '手机端 APP',
]
</script>

<template>
  <Teleport to="body">
    <transition name="welcome-fade">
      <div
        v-if="store.visible"
        class="welcome-mask"
        role="dialog"
        aria-modal="true"
        aria-labelledby="welcome-title"
        @click.self="store.close()"
      >
        <div class="welcome-modal">
          <button
            type="button"
            class="welcome-close"
            aria-label="关闭"
            @click="store.close()"
          >
            ×
          </button>

          <h2 id="welcome-title" class="welcome-title">
            致 FResume 的每一位用户
          </h2>

          <section class="welcome-letter">
            <p>
              目前项目处在发掘与探索阶段。简历打磨、岗位投递，几乎是每个求职者在路上都会反复啃的「硬骨头」——
              不管是哪一个流程，效率问题也好，内容质量也好，都是我们真实踩过的坎。
            </p>
            <p>
              我希望可以通过打造这样的一个工作台，帮助到更多的同龄人。也希望大家积极体验、积极反馈——
              每一条意见，都是我持续打磨和完善这个产品的动力。
            </p>
          </section>

          <section class="welcome-section">
            <h3 class="welcome-section-title">目前已支持的功能</h3>
            <ul class="welcome-list">
              <li v-for="item in supportedFeatures" :key="item">{{ item }}</li>
            </ul>
          </section>

          <section class="welcome-section">
            <h3 class="welcome-section-title">未来即将上线</h3>
            <ul class="welcome-list">
              <li v-for="item in upcomingFeatures" :key="typeof item === 'string' ? item : item.text">
                <template v-if="typeof item === 'string'">{{ item }}</template>
                <template v-else>
                  {{ item.text }}<strong>{{ item.strong }}</strong>{{ item.suffix }}
                </template>
              </li>
            </ul>
          </section>

          <footer class="welcome-footer">
            <label class="welcome-checkbox">
              <input
                type="checkbox"
                @change="(e) => {
                  const checked = (e.target as HTMLInputElement).checked
                  if (checked) store.dismissForever()
                }"
              />
              <span>以后都不再提醒</span>
            </label>
            <button
              type="button"
              class="welcome-btn"
              @click="store.close()"
            >
              我知道了
            </button>
          </footer>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<style scoped>
.welcome-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 11000;
  padding: 24px;
  overflow-y: auto;
}

.welcome-modal {
  position: relative;
  background: #ffffff;
  border: 1px solid #e5e5e5;
  border-radius: 8px;
  width: min(520px, 100%);
  max-height: calc(100vh - 48px);
  overflow-y: auto;
  font-family: var(--font-body);
  color: #1a1a1a;
  padding: 32px 32px 20px;
  line-height: 1.7;
}

.welcome-close {
  position: absolute;
  top: 10px;
  right: 14px;
  width: 28px;
  height: 28px;
  border: none;
  background: transparent;
  font-size: 20px;
  line-height: 1;
  color: #999;
  cursor: pointer;
  border-radius: 4px;
}
.welcome-close:hover {
  color: #1a1a1a;
  background: #f5f5f5;
}

.welcome-title {
  margin: 0 0 16px;
  font-size: 17px;
  font-weight: 600;
  color: #1a1a1a;
}

.welcome-letter p {
  margin: 0 0 10px;
  font-size: 14px;
  color: #3a3a3a;
}

.welcome-section {
  margin-top: 20px;
}
.welcome-section-title {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 600;
  color: #1a1a1a;
}

.welcome-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.welcome-list li {
  position: relative;
  padding: 6px 0 6px 14px;
  font-size: 13.5px;
  color: #4a4a4a;
  border-bottom: 1px solid #f0f0f0;
}
.welcome-list li:last-child {
  border-bottom: none;
}
.welcome-list li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 14px;
  width: 4px;
  height: 4px;
  background: #1a1a1a;
  border-radius: 50%;
}

.welcome-footer {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #f0f0f0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.welcome-checkbox {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #666;
  cursor: pointer;
  user-select: none;
}
.welcome-checkbox input {
  width: 14px;
  height: 14px;
  accent-color: #1a1a1a;
  cursor: pointer;
}

.welcome-btn {
  background: #1a1a1a;
  color: #ffffff;
  border: 1px solid #1a1a1a;
  border-radius: 4px;
  padding: 7px 20px;
  font-size: 13px;
  cursor: pointer;
}
.welcome-btn:hover {
  background: #2c2c2c;
  border-color: #2c2c2c;
}

.welcome-fade-enter-active,
.welcome-fade-leave-active {
  transition: opacity 0.2s ease;
}
.welcome-fade-enter-from,
.welcome-fade-leave-to {
  opacity: 0;
}
</style>