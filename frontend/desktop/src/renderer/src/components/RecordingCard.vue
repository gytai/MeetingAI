<script setup lang="ts">
/**
 * 现场录音卡片：开始/暂停/结束、设备选择与热插拔重选、录音中状态。
 *
 * Mac 首版仅麦克风，界面明确标注且不请求系统声音权限；Windows 可勾选系统声音（WASAPI loopback）。
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'

import { listInputDevices, startMicCapture, watchDeviceChanges, type MicCaptureHandle } from '../recording/micCapture'
import { captureCapabilities, pickInputDevice, type CaptureCapabilities, type InputDevice } from '@shared/recording'

const props = defineProps<{
  /** 服务端会议ID；本机会议为 null */
  meetingId: number | null
  /** 本机会议ID（幂等键），服务端会议用 srv_<meetingId> */
  localMeetingId: string
  meetingTitle: string
}>()
const emit = defineEmits<{ (event: 'recorded'): void }>()

const capabilities = ref<CaptureCapabilities | null>(null)
const devices = ref<InputDevice[]>([])
const selectedDeviceId = ref<string | null>(null)
const microphone = ref(true)
const systemAudio = ref(false)
const active = ref(false)
const paused = ref(false)
const elapsedMs = ref(0)
const deviceLabel = ref('')
const error = ref('')
const starting = ref(false)

let handle: MicCaptureHandle | null = null
let timer: number | null = null
let unwatch: (() => void) | null = null

const source = computed(() => {
  if (microphone.value && systemAudio.value) return 'mixed'
  return systemAudio.value ? 'system' : 'mic'
})

const formatted = computed(() => {
  const total = Math.floor(elapsedMs.value / 1000)
  const hh = String(Math.floor(total / 3600)).padStart(2, '0')
  const mm = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
  const ss = String(total % 60).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
})

async function refreshDevices(): Promise<void> {
  devices.value = await listInputDevices()
  // 热插拔后自动重选：优先保留原设备，否则选第一个可用输入
  selectedDeviceId.value = pickInputDevice(devices.value, selectedDeviceId.value)
  if (active.value && handle && selectedDeviceId.value && handle.stream.getAudioTracks()[0]?.label) {
    // 录音中设备断开时提示用户，不中断已保存的数据
    const label = handle.stream.getAudioTracks()[0]?.label || ''
    if (!devices.value.some((device) => device.label === label)) {
      error.value = '当前录音设备已断开，音频仍保存在本机；请结束录音后重新选择设备。'
    }
  }
}

async function start(): Promise<void> {
  error.value = ''
  starting.value = true
  try {
    if (!microphone.value && !systemAudio.value) {
      error.value = '请至少选择一个采集来源'
      return
    }
    if (systemAudio.value && !capabilities.value?.systemAudio) {
      error.value = '当前平台不支持系统声音采集（Mac 首版仅支持麦克风）'
      return
    }

    const result = await window.desktop.startRecording({
      localMeetingId: props.localMeetingId || (props.meetingId ? `srv_${props.meetingId}` : ''),
      serverMeetingId: props.meetingId,
      meetingTitle: props.meetingTitle,
      microphone: microphone.value,
      systemAudio: systemAudio.value,
      deviceLabel: devices.value.find((item) => item.deviceId === selectedDeviceId.value)?.label,
    })
    if (!result.ok) {
      error.value = result.message || '无法开始录音'
      return
    }

    if (microphone.value) {
      handle = await startMicCapture({
        deviceId: selectedDeviceId.value,
        onFrame: (frame) => window.desktop.sendMicFrame(frame),
      })
      deviceLabel.value = handle.label
      // 设备断开时自动重选可用麦克风，不中断已保存的数据
      handle.onEnded(async () => {
        error.value = '录音设备已断开，正在自动重选可用麦克风…'
        await refreshDevices()
        try {
          await handle?.stop()
          handle = await startMicCapture({
            deviceId: selectedDeviceId.value,
            onFrame: (frame) => window.desktop.sendMicFrame(frame),
          })
          deviceLabel.value = handle.label
          error.value = ''
        } catch (err) {
          error.value = err instanceof Error ? err.message : '没有可用的麦克风，请结束录音后重新选择设备'
        }
      })
    } else {
      deviceLabel.value = capabilities.value?.systemAudioLabel || '系统声音'
    }

    active.value = true
    paused.value = false
    elapsedMs.value = 0
    timer = window.setInterval(async () => {
      const status = await window.desktop.recordingStatus()
      elapsedMs.value = status.elapsedMs
      paused.value = status.paused
    }, 500)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '麦克风授权失败，请在系统设置中允许麦克风'
  } finally {
    starting.value = false
  }
}

async function togglePause(): Promise<void> {
  if (!active.value) return
  const status = paused.value ? await window.desktop.resumeRecording() : await window.desktop.pauseRecording()
  paused.value = status.paused
  elapsedMs.value = status.elapsedMs
}

async function stop(): Promise<void> {
  if (!active.value) return
  if (timer) window.clearInterval(timer)
  timer = null
  await handle?.stop()
  handle = null
  await window.desktop.stopRecording()
  active.value = false
  paused.value = false
  emit('recorded')
}

onMounted(async () => {
  capabilities.value = await window.desktop.captureCapabilities()
  await refreshDevices()
  unwatch = watchDeviceChanges(() => {
    void refreshDevices()
  })
})

onUnmounted(() => {
  if (timer) window.clearInterval(timer)
  unwatch?.()
  void handle?.stop()
})
</script>

<template>
  <section class="glass-card section-card" style="margin-bottom: 18px">
    <div class="section-head">
      <div>
        <h3>现场录音</h3>
        <p>开始后音频会加密保存在本机，联网后按 4MB 分片断点续传；断网不影响录音。</p>
      </div>
      <span class="tag" :class="active ? 'tag-live' : 'tag-warn'">
        {{ active ? (paused ? '已暂停' : '录音中') : '待开始' }}
      </span>
    </div>

    <div style="display: flex; align-items: center; gap: 16px; margin-bottom: 12px">
      <div style="font-size: 28px; font-variant-numeric: tabular-nums">{{ formatted }}</div>
      <div style="color: var(--muted); font-size: 11px">
        来源：{{ source === 'mixed' ? '麦克风 + 系统声音' : source === 'system' ? '系统声音' : '麦克风' }}
      </div>
    </div>

    <div class="field">
      <label for="mic-device">录音输入</label>
      <select id="mic-device" v-model="selectedDeviceId" class="el-input__inner" style="width: 100%; height: 32px" :disabled="active">
        <option v-for="device in devices" :key="device.deviceId" :value="device.deviceId">{{ device.label }}</option>
      </select>
    </div>

    <div class="setting-row">
      <div class="setting-copy">
        <strong>采集麦克风</strong>
        <span>{{ deviceLabel || '默认输入' }}</span>
      </div>
      <el-switch v-model="microphone" :disabled="active" />
    </div>

    <div v-if="capabilities?.systemAudio" class="setting-row">
      <div class="setting-copy">
        <strong>{{ capabilities.systemAudioLabel }}</strong>
        <span>系统声音由主进程 WASAPI loopback 采集；未配置助手时使用 Mock</span>
      </div>
      <el-switch v-model="systemAudio" :disabled="active" />
    </div>
    <div v-else class="platform-note">
      <strong>Mac 仅支持麦克风</strong><br />
      系统声音选项已移除，Mac 首版不请求系统声音权限。
    </div>

    <p v-if="error" class="form-error">{{ error }}</p>

    <div style="display: flex; gap: 9px; margin-top: 12px">
      <el-button v-if="!active" type="primary" :loading="starting" @click="start">开始录音</el-button>
      <el-button v-else @click="togglePause">{{ paused ? '继续' : '暂停' }}</el-button>
      <el-button v-if="active" type="danger" @click="stop">结束并保存</el-button>
    </div>

    <div class="settings-subnote">
      单文件上限 500MB；同一会议可追加多段，默认不设累计上限。录音中关闭窗口会先提示，录音不会中断。
    </div>
  </section>
</template>
