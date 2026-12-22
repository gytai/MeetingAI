<script setup lang="ts">
/**
 * 应用外壳：未登录显示登录页；已登录显示会议工作台。
 * 全局监听 401 与录音中关窗提示。
 */
import { onMounted, onUnmounted, ref } from 'vue'

import AppShell from './components/AppShell.vue'
import CloseWindowDialog from './components/CloseWindowDialog.vue'
import LoginView from './views/LoginView.vue'
import PermissionGuideDialog from './components/PermissionGuideDialog.vue'
import ReLoginDialog from './components/ReLoginDialog.vue'
import { appState, bootstrap, setAuthExpired } from './state'

const ready = ref(false)
const closeRequested = ref(false)
const showGuide = ref(false)
let offAuth: (() => void) | null = null
let offClose: (() => void) | null = null

onMounted(async () => {
  await bootstrap()
  ready.value = true
  // 网络恢复时立即触发一次同步（主进程另有 30s 定时调度兜底）
  window.addEventListener('online', () => {
    void window.desktop.notifyNetworkOnline()
  })
  // 首次启动展示权限引导（Windows 麦克风与系统声音助手、macOS 麦克风）
  showGuide.value = appState.settings?.permissionGuideShown !== true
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
  <PermissionGuideDialog v-if="showGuide" @close="showGuide = false" />
</template>
