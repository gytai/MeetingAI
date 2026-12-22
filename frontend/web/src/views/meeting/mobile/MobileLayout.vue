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
  min-height: 100dvh;
  width: 100%;
  max-width: 480px;
  margin: 0 auto;
  background: #f4f6fb;
  box-sizing: border-box;
  position: relative;
  overflow-x: hidden;
  z-index: 1;
  box-shadow: 0 0 40px rgba(15, 23, 42, 0.06);
  padding-top: env(safe-area-inset-top);
  padding-bottom: 24px;
}

.m-shell.has-tabbar {
  padding-bottom: calc(76px + env(safe-area-inset-bottom));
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
  -webkit-backdrop-filter: blur(14px);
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
  min-height: 52px;
  font-size: 11px;
  font-weight: 500;
  color: #94a3b8;
  text-decoration: none;
  transition: color 0.18s ease, transform 0.12s ease, opacity 0.12s ease;
  -webkit-tap-highlight-color: transparent;
}

.m-tab-item:active {
  opacity: 0.72;
  transform: scale(0.96);
}

.m-tab-item.is-active {
  color: #2563eb;
}

.m-tab-item.is-active .el-icon {
  transform: translateY(-1px);
}

@media (max-width: 540px) {
  .m-shell {
    max-width: none;
    width: 100%;
    margin: 0;
    box-shadow: none;
  }

  .m-tabbar {
    max-width: none;
    left: 0;
    transform: none;
  }
}
</style>

<style>
html.is-mobile-route,
html.is-mobile-route body {
  background: #eef2f9;
  overflow-x: hidden;
  -webkit-tap-highlight-color: transparent;
  -webkit-text-size-adjust: 100%;
  text-size-adjust: 100%;
}

html.is-mobile-route body {
  overscroll-behavior-x: none;
}

html.is-mobile-route #app {
  overflow-x: hidden;
  -webkit-tap-highlight-color: transparent;
}

.m-page {
  padding: 16px 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  box-sizing: border-box;
  min-width: 0;
  max-width: 100%;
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
  line-height: 1.35;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.m-page-sub {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
  overflow-wrap: anywhere;
}

.m-card {
  background: #ffffff;
  border: 1px solid #e8edf7;
  border-radius: 16px;
  padding: 15px;
  box-shadow: 0 10px 26px -22px rgba(15, 23, 42, 0.55);
  box-sizing: border-box;
  min-width: 0;
  max-width: 100%;
}

.m-card-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.4;
}

.m-muted {
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
  overflow-wrap: anywhere;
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
  flex-shrink: 0;
  max-width: 100%;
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
  line-height: 1.55;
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

/* ==================== 手机端 Element Plus 修复（仅 /m 路由生效） ==================== */

html.is-mobile-route .m-primary-full,
html.is-mobile-route .m-primary-full.el-button {
  margin-left: 0 !important;
  width: 100%;
  min-height: 44px;
}

html.is-mobile-route .m-card .el-button + .el-button,
html.is-mobile-route .m-stack .el-button + .el-button,
html.is-mobile-route .m-page > .el-button + .el-button {
  margin-left: 0;
}

/* 防止 iOS Safari 聚焦输入框强制放大页面 */
html.is-mobile-route input:not([type='checkbox']):not([type='radio']):not([type='file']),
html.is-mobile-route textarea,
html.is-mobile-route select,
html.is-mobile-route .el-input__inner,
html.is-mobile-route .el-textarea__inner,
html.is-mobile-route .el-select__input,
html.is-mobile-route .el-select__wrapper {
  font-size: 16px !important;
}

html.is-mobile-route .el-input__wrapper,
html.is-mobile-route .el-select__wrapper {
  min-height: 44px;
  box-sizing: border-box;
}

html.is-mobile-route .el-input__inner {
  min-height: 30px;
}

html.is-mobile-route .el-button {
  min-height: 40px;
}

html.is-mobile-route .el-button.is-circle {
  width: 44px;
  height: 44px;
  min-height: 44px;
  padding: 0;
}

/* 弹层严格限制宽度，绝不横向溢出手机屏幕 */
html.is-mobile-route .el-message-box,
html.is-mobile-route .el-dialog,
html.is-mobile-route .el-message,
html.is-mobile-route .el-select-dropdown,
html.is-mobile-route .el-picker__popper {
  max-width: calc(100vw - 24px) !important;
  box-sizing: border-box;
}

html.is-mobile-route .el-message-box {
  width: auto;
  margin-left: auto;
  margin-right: auto;
}

html.is-mobile-route .el-dialog {
  margin-left: auto !important;
  margin-right: auto !important;
  border-radius: 16px;
  overflow-x: hidden;
}

html.is-mobile-route .el-message {
  padding: 10px 14px;
  min-width: 0;
}

html.is-mobile-route .el-message__content {
  overflow-wrap: anywhere;
  word-break: break-word;
}

html.is-mobile-route .el-select-dropdown,
html.is-mobile-route .el-picker__popper {
  overflow-x: hidden;
}

html.is-mobile-route .el-message-box__message {
  overflow-wrap: anywhere;
}

html.is-mobile-route .el-message-box__btns .el-button + .el-button {
  margin-left: 10px;
}

/* 说话人绑定弹窗 */
html.is-mobile-route .speaker-dialog {
  width: min(92vw, 440px) !important;
  max-width: min(92vw, 440px) !important;
}

html.is-mobile-route .speaker-dialog .el-dialog__body {
  padding: 12px 16px;
}

html.is-mobile-route .speaker-dialog .el-dialog__footer {
  padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
}

@media (max-width: 360px) {
  .m-page {
    padding: 12px 12px 16px;
    gap: 12px;
  }

  .m-card {
    padding: 13px;
    border-radius: 14px;
  }

  .m-page-title {
    font-size: 19px;
  }
}
</style>
