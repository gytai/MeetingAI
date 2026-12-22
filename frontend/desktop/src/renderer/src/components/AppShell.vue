<script setup lang="ts">
/**
 * 工作台外壳：侧边导航（仅会议管理）、顶栏连接状态与退出登录。
 */
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { appState, setSession } from '../state'

const route = useRoute()
const router = useRouter()

const navItems = [
  { path: '/home', label: '我的会议' },
  { path: '/reminders', label: '待办提醒' },
  { path: '/settings', label: '设置' },
  { path: '/about', label: '关于客户端' },
]

const title = computed(() => String(route.meta.title || '我的会议'))
const account = computed(() => appState.session?.nickName || appState.session?.account || '')
const serverLabel = computed(() => {
  const server = appState.session?.server
  if (!server) return '未配置服务器'
  return server.baseUrl.replace(/^https?:\/\//, '') + server.apiPrefix
})
const avatarText = computed(() => account.value.slice(0, 1) || 'M')

async function logout(): Promise<void> {
  await window.desktop.logout()
  setSession(null)
  await router.replace('/home')
}

function go(path: string): void {
  void router.push(path)
}
</script>

<template>
  <section class="workspace-screen">
    <div class="desktop-shell">
      <aside class="sidebar">
        <div class="brand-lockup">
          <div class="brand-mark">M</div>
          <div>
            <div class="brand-name">MeetingAI</div>
            <div class="brand-sub">桌面会议工作台</div>
          </div>
        </div>
        <div class="nav-label">工作台</div>
        <nav class="nav-list" aria-label="主导航">
          <button
            v-for="item in navItems"
            :key="item.path"
            class="nav-item"
            :class="{ 'is-active': route.path.startsWith(item.path) }"
            type="button"
            @click="go(item.path)"
          >
            <span>{{ item.label }}</span>
          </button>
        </nav>
        <div class="sidebar-spacer"></div>
        <div class="offline-signal">
          <div class="signal-top">
            <span class="status-dot"></span>
            <span>本地缓存已开启</span>
          </div>
          <p>网络中断时，录音会保存在本机，连接恢复后自动上传。</p>
        </div>
        <div class="user-card">
          <div class="avatar">{{ avatarText }}</div>
          <div class="user-info">
            <strong>{{ account }}</strong>
            <span>{{ serverLabel }}</span>
          </div>
          <button
            class="nav-item"
            style="width: auto; min-height: 30px; margin-left: auto"
            type="button"
            title="退出登录"
            @click="logout"
          >
            退出
          </button>
        </div>
      </aside>

      <div class="main-area">
        <header class="topbar">
          <div class="topbar-title">
            <h2>{{ title }}</h2>
            <span class="crumb">/ 前台会议管理</span>
          </div>
          <div class="topbar-actions">
            <div class="connection-pill" :class="{ 'is-offline': !appState.online }">
              <span class="status-dot"></span>
              <span>{{ appState.online ? '已连接' : '已离线' }}</span>
            </div>
            <div class="avatar">{{ avatarText }}</div>
          </div>
        </header>
        <main class="content">
          <router-view />
        </main>
      </div>
    </div>
  </section>
</template>
