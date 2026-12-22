<script setup lang="ts">
/**
 * 设置：服务器、托盘、开机启动、通知与缓存策略。
 */
import { onMounted, ref } from 'vue'

import { appState, reloadSettings, setOnline, setSession } from '../state'
import { formatBytes } from '@shared/cleanup'
import type { CacheStatus } from '@shared/types'

const serverAddress = ref('')
const apiPrefix = ref('')
const closeToTray = ref(true)
const autoLaunch = ref(false)
const notifications = ref(true)
const connection = ref<{ ok: boolean; message: string } | null>(null)
const testing = ref(false)
const saving = ref(false)
const message = ref('')
const cache = ref<CacheStatus | null>(null)
const error = ref('')
const cleaning = ref(false)
const helperCommand = ref('')
const helperArgs = ref('')

async function loadCache(): Promise<void> {
  cache.value = await window.desktop.cacheStatus()
}

async function cleanCache(): Promise<void> {
  cleaning.value = true
  try {
    const result = await window.desktop.cleanCache()
    message.value = `已清理 ${result.cleaned.length} 条过期副本，保留 ${result.kept.length} 条受保护数据`
    await loadCache()
  } finally {
    cleaning.value = false
  }
}

onMounted(async () => {
  await loadCache()
  const settings = appState.settings ?? (await window.desktop.getSettings())
  serverAddress.value = settings.server.baseUrl
  apiPrefix.value = settings.server.apiPrefix
  closeToTray.value = settings.closeToTray
  autoLaunch.value = settings.autoLaunch
  notifications.value = settings.notifications
  helperCommand.value = settings.systemAudioHelper?.command ?? ''
  helperArgs.value = (settings.systemAudioHelper?.args ?? []).join(' ')
})

async function saveHelper(): Promise<void> {
  const command = helperCommand.value.trim()
  await window.desktop.updateSettings({
    systemAudioHelper: command
      ? { command, args: helperArgs.value.split(' ').filter(Boolean), sampleRate: 16000 }
      : null,
  })
  await reloadSettings()
  message.value = command ? '系统声音采集助手已保存，重启录音后生效' : '已恢复为 Mock 采集器'
}

async function saveServer(): Promise<void> {
  saving.value = true
  message.value = ''
  error.value = ''
  try {
    const normalized = await window.desktop.normalizeServer(serverAddress.value, apiPrefix.value)
    if (!normalized.ok) {
      error.value = normalized.message
      return
    }
    const previous = appState.settings?.server
    const changed =
      previous?.baseUrl !== normalized.data.baseUrl || previous?.apiPrefix !== normalized.data.apiPrefix
    await window.desktop.updateSettings({
      server: { baseUrl: normalized.data.baseUrl, apiPrefix: normalized.data.apiPrefix },
    })
    await reloadSettings()
    if (changed && appState.session) {
      // 换服务器后旧会话与凭据不再适用，清理并引导重新登录
      await window.desktop.logout()
      setSession(null)
      message.value = '服务器地址已变更，已退出当前会话，请重新登录'
    } else {
      message.value = '服务器地址已保存'
    }
  } finally {
    saving.value = false
  }
}

async function testConnection(): Promise<void> {
  testing.value = true
  try {
    const result = await window.desktop.testConnection(serverAddress.value, apiPrefix.value)
    connection.value = { ok: result.ok, message: result.message }
    setOnline(result.ok)
  } finally {
    testing.value = false
  }
}

async function saveToggles(): Promise<void> {
  await window.desktop.updateSettings({ closeToTray: closeToTray.value, autoLaunch: autoLaunch.value, notifications: notifications.value })
  await reloadSettings()
  message.value = '设置已保存'
}

async function logout(): Promise<void> {
  await window.desktop.logout()
  setSession(null)
}
</script>

<template>
  <section class="page">
    <div class="page-heading">
      <div>
        <h1>设置</h1>
        <p>管理服务器连接、桌面行为与提醒偏好。</p>
      </div>
      <span class="tag tag-ready">本地配置</span>
    </div>

    <div class="settings-grid">
      <div class="glass-card settings-panel" style="padding: 8px">
        <div class="nav-list">
          <span class="nav-item is-active">连接与账号</span>
        </div>
      </div>

      <section class="glass-card settings-panel">
        <h3>连接与账号</h3>
        <p>桌面端沿用现有 Web 后台登录，不会创建独立账号。</p>

        <div class="settings-section">
          <h4>服务器连接</h4>
          <div v-if="connection" class="server-state" :class="{ 'is-error': !connection.ok }">
            <span class="status-dot"></span>
            <span>{{ connection.message }}</span>
          </div>
          <div class="field">
            <label for="settings-url">服务器地址</label>
            <el-input id="settings-url" v-model="serverAddress" placeholder="http://192.168.1.20:8000" />
          </div>
          <div class="field">
            <label for="settings-prefix">接口前缀 <span class="optional">可选</span></label>
            <el-input id="settings-prefix" v-model="apiPrefix" placeholder="例如 /prod-api" />
          </div>
          <div style="display: flex; gap: 9px">
            <el-button :loading="testing" @click="testConnection">测试连接</el-button>
            <el-button type="primary" :loading="saving" @click="saveServer">保存</el-button>
          </div>
        </div>

        <div class="settings-section">
          <h4>桌面行为</h4>
          <div class="setting-row">
            <div class="setting-copy">
              <strong>关闭窗口后留在托盘</strong>
              <span>关闭主窗口不退出客户端，上传和转写继续运行</span>
            </div>
            <el-switch v-model="closeToTray" @change="saveToggles" />
          </div>
          <div class="setting-row">
            <div class="setting-copy">
              <strong>开机启动</strong>
              <span>登录系统后自动启动 MeetingAI</span>
            </div>
            <el-switch v-model="autoLaunch" @change="saveToggles" />
          </div>
          <div class="setting-row">
            <div class="setting-copy">
              <strong>系统通知</strong>
              <span>录音开始/结束、上传完成/失败、待办逾期</span>
            </div>
            <el-switch v-model="notifications" @change="saveToggles" />
          </div>
          <div class="settings-subnote">
            录音中关闭窗口会先提示，可选择返回会议或关闭到托盘；录音不会因关窗中断。
          </div>
        </div>

        <div v-if="appState.platform === 'win32'" class="settings-section">
          <h4>系统声音采集助手（Windows / WASAPI loopback）</h4>
          <div class="field">
            <label for="helper-command">助手可执行文件</label>
            <el-input id="helper-command" v-model="helperCommand" placeholder="例如 C:/tools/wasapi-loopback.exe" />
          </div>
          <div class="field">
            <label for="helper-args">参数 <span class="optional">空格分隔</span></label>
            <el-input id="helper-args" v-model="helperArgs" placeholder="例如 --rate 16000 --channels 1" />
          </div>
          <el-button size="small" @click="saveHelper">保存助手配置</el-button>
          <div class="settings-subnote">
            助手需以 WASAPI loopback 打开系统声音，并按 16kHz 单声道 s16le PCM 输出到 stdout；
            未配置时使用 Mock 采集器（静音帧），仅用于联调。
          </div>
        </div>

        <div class="settings-section">
          <h4>缓存与上传</h4>
          <div class="cache-row">
            <span class="cache-amount">{{ cache ? formatBytes(cache.totalBytes) : '—' }} · {{ cache?.count ?? 0 }} 条</span>
            <div class="cache-meter"><i :style="{ width: cache && cache.totalBytes ? '26%' : '0%' }"></i></div>
          </div>
          <div class="retention-note">
            服务端永久保存；上传成功后本地副本保留 {{ cache?.retentionDays ?? 7 }} 天自动清理。
            未同步 {{ cache?.protectedCount ?? 0 }} 条（{{ cache ? formatBytes(cache.protectedBytes) : '—' }}）受保护，不会被清理。
            单文件上限 500MB；同一会议可追加多段，默认不设单会议累计上限。
          </div>
          <div style="margin-top: 10px">
            <el-button size="small" :loading="cleaning" :disabled="!cache?.cleanableIds.length" @click="cleanCache">
              手动清理已过保留期副本（{{ cache?.cleanableIds.length ?? 0 }}）
            </el-button>
          </div>
        </div>

        <div class="settings-section">
          <h4>连接错误处理</h4>
          <div class="connection-state-list">
            <div class="connection-state"><span>连接失败 / 超时</span><em>保留队列并重试</em></div>
            <div class="connection-state"><span>证书问题</span><em>提示检查 HTTPS</em></div>
            <div class="connection-state"><span>登录态过期</span><em>暂停队列并引导重新登录</em></div>
            <div class="connection-state"><span>版本不兼容</span><em>阻止上传并提示升级</em></div>
          </div>
        </div>

        <div class="settings-section">
          <h4>当前账号</h4>
          <div class="setting-row">
            <div class="setting-copy">
              <strong>{{ appState.session?.nickName || appState.session?.account }}</strong>
              <span>已使用现有 Web 后台账号登录</span>
            </div>
            <el-button size="small" @click="logout">退出登录</el-button>
          </div>
          <div class="settings-subnote">退出登录只清理系统凭据库中的 token，不删除本地会议、录音、uploadId 或分片元数据。</div>
        </div>

        <p v-if="error" class="form-error">{{ error }}</p>
        <p v-if="message" class="settings-subnote">{{ message }}</p>
      </section>
    </div>
  </section>
</template>
