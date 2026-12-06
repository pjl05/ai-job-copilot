<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { onToast, type ToastInput } from '@/utils/toast'

export interface ToastItem {
  id: number
  type: 'success' | 'error' | 'info' | 'warning'
  message: string
}

const toasts = ref<ToastItem[]>([])
let nextId = 0

function push(t: ToastInput) {
  const id = ++nextId
  toasts.value.push({ id, ...t })
  setTimeout(() => remove(id), 3000)
}

function remove(id: number) {
  const idx = toasts.value.findIndex((t) => t.id === id)
  if (idx >= 0) toasts.value.splice(idx, 1)
}

let unsubscribe: (() => void) | null = null

onMounted(() => {
  unsubscribe = onToast(push)
})

onBeforeUnmount(() => {
  unsubscribe?.()
})
</script>

<template>
  <Teleport to="body">
    <div class="toast-container">
      <transition-group name="toast">
        <div
          v-for="t in toasts"
          :key="t.id"
          :class="['toast-item', `toast-${t.type}`]"
          @click="remove(t.id)"
        >
          <span class="toast-icon">
            <template v-if="t.type === 'success'">✓</template>
            <template v-else-if="t.type === 'error'">✕</template>
            <template v-else-if="t.type === 'warning'">!</template>
            <template v-else>i</template>
          </span>
          <span class="toast-msg">{{ t.message }}</span>
        </div>
      </transition-group>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-container {
  position: fixed;
  top: 24px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  gap: 8px;
  z-index: 9999;
  pointer-events: none;
}

.toast-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 18px;
  border-radius: 8px;
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 500;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
  pointer-events: auto;
  cursor: pointer;
  min-width: 240px;
  max-width: 480px;
  border: 1px solid var(--ink);
  background: var(--bg);
  color: var(--ink);
}

.toast-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  font-weight: 700;
  font-size: 13px;
  color: #fff;
  flex-shrink: 0;
}

.toast-success .toast-icon { background: var(--teal); }
.toast-error .toast-icon { background: var(--accent); }
.toast-warning .toast-icon { background: var(--gold); }
.toast-info .toast-icon { background: var(--ink); }

.toast-msg { flex: 1; }

.toast-enter-active,
.toast-leave-active {
  transition: all 0.25s ease;
}

.toast-enter-from {
  opacity: 0;
  transform: translateY(-12px);
}

.toast-leave-to {
  opacity: 0;
  transform: translateY(-12px);
}
</style>