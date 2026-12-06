<script setup lang="ts">
import { onMounted } from 'vue'
import { RouterView } from 'vue-router'
import Toast from './components/Toast.vue'
import TrialQuotaModal from './components/TrialQuotaModal.vue'
import SubscriptionModal from './components/SubscriptionModal.vue'
import WelcomeNoticeModal from './components/WelcomeNoticeModal.vue'
import { useSubscriptionStore } from './stores/subscription'

const subStore = useSubscriptionStore()

onMounted(() => {
  // Count project opens: one heartbeat per browser tab session.
  // sessionStorage isolates tabs (each tab counts once) and survives
  // reloads within a tab (so refresh doesn't double-count). Failures
  // are swallowed — stats must never break the app.
  try {
    if (!sessionStorage.getItem('fresume_heartbeat')) {
      sessionStorage.setItem('fresume_heartbeat', '1')
      fetch('/api/v1/stats/heartbeat', { method: 'POST' }).catch(() => {})
    }
  } catch {
    // sessionStorage may throw in private mode — silently skip.
  }
})
</script>

<template>
  <RouterView />
  <Toast />
  <TrialQuotaModal />
  <SubscriptionModal v-if="subStore.visible" @close="subStore.close()" />
  <WelcomeNoticeModal />
</template>
