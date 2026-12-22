<template>
  <a-config-provider :locale="componentLocale.ant">
    <el-config-provider :locale="componentLocale.element">
      <LiquidGlassBackdrop v-if="settingsStore.liquidGlass && !isMobileRoute" />
      <router-view />
    </el-config-provider>
  </a-config-provider>
</template>

<script lang="ts" setup>
import LiquidGlassBackdrop from '@/components/LiquidGlassBackdrop/index.vue'
import { getComponentLocales } from '@/i18n/components'
import { localeState, resolveRouteTitle } from '@/i18n/adapter'
import { ConfigProvider as AConfigProvider } from 'ant-design-vue'
import { computed } from 'vue'
import useSettingsStore from '@/store/modules/settings'
import { handleThemeStyle } from '@/utils/theme'
import { refreshDeviceTimezone } from '@/utils/time'

const componentLocale = computed(() => getComponentLocales(localeState.locale))
const route = useRoute()
const settingsStore = useSettingsStore()
const isMobileRoute = computed(() => {
  const path = route.path || ''
  return path === '/m' || path.startsWith('/m/')
})
watch(
  [() => resolveRouteTitle(route), () => settingsStore.dynamicTitle],
  ([title]) => settingsStore.setTitle(title),
  { immediate: true }
)
watch(
  [() => settingsStore.liquidGlass, isMobileRoute],
  ([enabled, mobile]) => {
    document.documentElement.classList.toggle('liquid-glass', enabled && !mobile)
  },
  { immediate: true }
)
watch(
  isMobileRoute,
  (mobile) => {
    document.documentElement.classList.toggle('is-mobile-route', mobile)
  },
  { immediate: true }
)

/** 页面重新可见时同步设备时区。 */
function refreshTimezoneOnVisible() {
  if (document.visibilityState === 'visible') {
    refreshDeviceTimezone()
  }
}

onMounted(() => {
  window.addEventListener('focus', refreshDeviceTimezone)
  document.addEventListener('visibilitychange', refreshTimezoneOnVisible)
  nextTick(() => {
    // 初始化主题样式
    handleThemeStyle(useSettingsStore().theme)
  })
})
onUnmounted(() => {
  window.removeEventListener('focus', refreshDeviceTimezone)
  document.removeEventListener('visibilitychange', refreshTimezoneOnVisible)
  document.documentElement.classList.remove('is-mobile-route')
})
</script>
