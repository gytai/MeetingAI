<template>
  <div class="m-shell" :class="{ 'has-tabbar': showTabBar }">
    <router-view />

    <nav v-if="showTabBar" class="m-tabbar">
      <router-link
        v-for="item in tabs"
        :key="item.to"
        :to="item.to"
        class="m-tab-item"
        :class="{ 'is-active': isActive(item.to) }"
      >
        <el-icon :size="20">
          <component :is="item.icon" />
        </el-icon>
        <span>{{ item.label }}</span>
      </router-link>
    </nav>
  </div>
</template>

<script setup lang="ts">
import { computed, type Component } from 'vue'
import { useRoute } from 'vue-router'
import { Calendar, HomeFilled, List, Microphone } from '@element-plus/icons-vue'

interface MobileTabItem {
  label: string
  to: string
  icon: Component
}

const route = useRoute()

const tabs: MobileTabItem[] = [
  { label: '首页', to: '/m/home', icon: HomeFilled },
  { label: '预定', to: '/m/book', icon: Calendar },
  { label: '待办', to: '/m/todos', icon: List },
  { label: '声纹', to: '/m/voiceprint', icon: Microphone },
]

const showTabBar = computed(() => {
  const path = route.path
  if (path.startsWith('/m/auth')) return false
  if (path.startsWith('/m/room/')) return false
  if (path.startsWith('/m/minutes/')) return false
  return true
})

function isActive(target: string): boolean {
  return route.path === target || route.path.startsWith(`${target}/`)
}
</script>

<style scoped>
.m-shell {
  min-height: 100vh;
  width: 100%;
  max-width: 480px;
  margin: 0 auto;
  background: #f4f6fb;
  box-sizing: border-box;
  position: relative;
  box-shadow: 0 0 40px rgba(15, 23, 42, 0.06);
  padding-bottom: 24px;
}

.m-shell.has-tabbar {
  padding-bottom: calc(78px + env(safe-area-inset-bottom));
}

.m-tabbar {
  position: fixed;
  bottom: 0;
  left: 50%;
  transform: translateX(-50%);
  width: 100%;
  max-width: 480px;
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  background: rgba(255, 255, 255, 0.96);
  border-top: 1px solid #e6ecf7;
  backdrop-filter: blur(14px);
  padding-bottom: env(safe-area-inset-bottom);
  z-index: 30;
}

.m-tab-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  height: 60px;
  font-size: 11px;
  font-weight: 500;
  color: #94a3b8;
  text-decoration: none;
  transition: color 0.18s ease;
}

.m-tab-item.is-active {
  color: #2563eb;
}

.m-tab-item.is-active .el-icon {
  transform: translateY(-1px);
}
</style>

<style>
html,
body {
  background: #eef2f9;
}

.m-page {
  padding: 16px 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  box-sizing: border-box;
}

.m-page-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 4px 2px 0;
}

.m-page-title {
  margin: 0;
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: #0f172a;
}

.m-page-sub {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
}

.m-card {
  background: #ffffff;
  border: 1px solid #e8edf7;
  border-radius: 16px;
  padding: 15px;
  box-shadow: 0 10px 26px -22px rgba(15, 23, 42, 0.55);
  box-sizing: border-box;
}

.m-card-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}

.m-muted {
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
}

.m-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.6;
  background: #eff6ff;
  color: #2563eb;
  white-space: nowrap;
}

.m-tag.is-success {
  background: #ecfdf5;
  color: #047857;
}

.m-tag.is-warning {
  background: #fff7ed;
  color: #c2410c;
}

.m-tag.is-danger {
  background: #fef2f2;
  color: #dc2626;
}

.m-tag.is-muted {
  background: #f1f5f9;
  color: #64748b;
}

.m-empty {
  padding: 26px 12px;
  text-align: center;
  font-size: 13px;
  color: #94a3b8;
}

.m-row-between {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.m-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.m-form-tip {
  margin-top: 4px;
  font-size: 11px;
  line-height: 1.5;
  color: #94a3b8;
}

.m-primary-full {
  width: 100%;
}

.m-card .el-form-item {
  margin-bottom: 14px;
}

.m-card .el-form-item__label {
  font-size: 12px;
  color: #475569;
}
</style>
