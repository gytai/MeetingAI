<script setup lang="ts">
/**
 * 应用外壳：未登录显示登录页；已登录显示会议工作台。
 * 全局监听 401 与录音中关窗提示。
 */
import { onMounted, onUnmounted, ref } from 'vue'

import AppShell from './components/AppShell.vue'
import CloseWindowDialog from './components/CloseWindowDialog.vue'
import LoginView from './views/LoginView.vue'
import ReLoginDialog from './components/ReLoginDialog.vue'
import { appState, bootstrap, setAuthExpired } from './state'

const ready = ref(false)
const closeRequested = ref(false)
let offAuth: (() => void) | null = null
let offClose: (() => void) | null = null

onMounted(async () => {
  await bootstrap()
  ready.value = true
  offAuth = window.desktop.onAuthExpired((payload) => setAuthExpired(payload.reason))
  offClose = window.desktop.onCloseRequested(() => {
    closeRequested.value = true
  })
})

onUnmounted(() => {
  offAuth?.()
  offClose?.()
})
</script>

<template>
  <div v-if="!ready" class="login-screen">
    <div class="login-panel" style="border-radius: 18px">正在加载客户端…</div>
  </div>
  <LoginView v-else-if="!appState.session" />
  <AppShell v-else />

  <ReLoginDialog v-if="appState.session && appState.authExpiredReason" />
  <CloseWindowDialog v-if="closeRequested" @close="closeRequested = false" />
</template>
