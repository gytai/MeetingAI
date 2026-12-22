<script setup lang="ts">
/**
 * 首次启动权限引导：Windows 说明麦克风与系统声音采集助手，macOS 说明麦克风权限。
 *
 * Mac 首版不请求系统声音权限；Windows 系统声音需外部 WASAPI loopback 助手。
 */
import { computed, ref } from 'vue'

import { appState, reloadSettings } from '../state'

const emit = defineEmits<{ (event: 'close'): void }>()

const saving = ref(false)
const isMac = computed(() => appState.platform === 'darwin')

async function acknowledge(): Promise<void> {
  saving.value = true
  try {
    await window.desktop.updateSettings({ permissionGuideShown: true })
    await reloadSettings()
    emit('close')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="modal-backdrop">
    <div class="modal">
      <div class="modal-head">
        <div>
          <h3>首次启动权限引导</h3>
          <p>首次录音前完成一次授权即可；授权不会上传任何音频。</p>
        </div>
      </div>

      <div v-if="isMac" class="info-list">
        <div class="info-item">
          <div>
            <strong>macOS 麦克风</strong>
            <span>系统设置 → 隐私与安全性 → 麦克风 → 允许 MeetingAI。Mac 首版不请求系统声音权限。</span>
          </div>
        </div>
      </div>

      <div v-else class="info-list">
        <div class="info-item">
          <div>
            <strong>Windows 麦克风</strong>
            <span>设置 → 隐私和安全性 → 麦克风 → 允许桌面应用访问麦克风。</span>
          </div>
        </div>
        <div class="info-item">
          <div>
            <strong>Windows 系统声音（可选）</strong>
            <span>
              系统声音使用 Windows / WASAPI loopback，需在「设置 → 系统声音采集助手」配置外部采集助手；
              未配置时使用 Mock 采集器，不能作为真机验收结果。
            </span>
          </div>
        </div>
      </div>

      <div class="platform-note">
        录音文件会加密保存在本机，联网后按 4MB 分片断点续传；上传成功后本地副本保留 7 天自动清理。
      </div>

      <div class="modal-footer">
        <el-button type="primary" :loading="saving" @click="acknowledge">我知道了</el-button>
      </div>
    </div>
  </div>
</template>
