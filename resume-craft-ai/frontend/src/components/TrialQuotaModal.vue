<script setup lang="ts">
/**
 * TrialQuotaModal — 体验模式额度超限中央弹窗
 *
 * 全局唯一实例，由 App.vue 挂载；通过 useTrialQuotaStore 控制可见性。
 * 点击按钮 → 关闭本弹窗 + 跳转到 /wall + 打开订阅弹窗。
 *
 * 2026-09-03：按钮文案按 used_trial 区分：
 *   - false（未用过 trial 档）：「前往获取更多额度」+ 简短引导
 *   - true（已用过 trial 档）：「升级正式套餐」+ 说明 trial 档已用过
 */
import { useRouter } from 'vue-router'
import { useTrialQuotaStore } from '@/stores/trialQuota'
import { useSubscriptionStore } from '@/stores/subscription'

const router = useRouter()
const trialStore = useTrialQuotaStore()
const subStore = useSubscriptionStore()

function goUpgrade() {
  trialStore.close()
  subStore.open()
  // 用户已经在 wall 路由时直接打开弹窗；其他路由跳过去再打开，
  // 避免被路由守卫打回或重复触发。
  if (router.currentRoute.value.path !== '/wall') {
    router.push('/wall').catch(() => {
      // 路由重复导航 / 导航守卫失败 — 不阻断订阅弹窗打开
    })
  }
}
</script>

<template>
  <Teleport to="body">
    <transition name="trial-fade">
      <div
        v-if="trialStore.visible"
        class="trial-modal-mask"
        role="dialog"
        aria-modal="true"
        @click.self="trialStore.close()"
      >
        <div class="trial-modal">
          <div class="trial-modal-title">{{ trialStore.title }}</div>
          <div class="trial-modal-message">{{ trialStore.message }}</div>
          <div class="trial-modal-actions">
            <button
              type="button"
              class="trial-modal-btn trial-modal-btn-primary"
              @click="goUpgrade"
            >
              {{ trialStore.usedTrial ? '升级正式套餐' : '前往获取更多额度' }}
            </button>
            <button
              type="button"
              class="trial-modal-btn trial-modal-btn-ghost"
              @click="trialStore.close()"
            >
              稍后再说
            </button>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<style scoped>
.trial-modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 10000;
}
.trial-modal {
  background: #fff;
  border-radius: 12px;
  padding: 28px 28px 22px;
  width: min(440px, calc(100vw - 32px));
  box-shadow: 0 20px 50px rgba(15, 23, 42, 0.18);
  font-family: var(--font-body);
}
.trial-modal-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--ink, #0f172a);
  margin-bottom: 10px;
}
.trial-modal-message {
  font-size: 14px;
  line-height: 1.7;
  color: rgba(15, 23, 42, 0.75);
  margin-bottom: 22px;
  white-space: pre-wrap;
}
.trial-modal-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.trial-modal-btn {
  height: 42px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border: 1px solid transparent;
  transition: transform 0.12s ease, background 0.18s ease;
}
.trial-modal-btn:active {
  transform: translateY(1px);
}
.trial-modal-btn-primary {
  background: linear-gradient(135deg, #f97316, #ef4444);
  color: #fff;
  border-color: transparent;
}
.trial-modal-btn-primary:hover {
  filter: brightness(1.05);
}
.trial-modal-btn-ghost {
  background: transparent;
  color: rgba(15, 23, 42, 0.55);
  border-color: rgba(15, 23, 42, 0.12);
}
.trial-modal-btn-ghost:hover {
  background: rgba(15, 23, 42, 0.04);
}
.trial-fade-enter-active,
.trial-fade-leave-active {
  transition: opacity 0.18s ease;
}
.trial-fade-enter-from,
.trial-fade-leave-to {
  opacity: 0;
}
</style>