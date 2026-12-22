<template>
  <div class="m-page wecom-voiceprint">
    <div class="voice-head">
      <div>
        <h1 class="m-page-title">我的声纹档案</h1>
        <p class="m-page-sub">录 5 秒朗读样本，面聊时小美就能听声辨人、自动标出你的真实姓名</p>
      </div>
      <el-button
        circle
        :icon="Refresh"
        :loading="loading"
        aria-label="刷新声纹状态"
        @click="loadStatus"
      />
    </div>

    <div class="m-card voice-status-card">
      <div class="m-card-title">
        <span>当前建档状态</span>
        <span
          class="m-tag"
          :class="status?.enrolled ? 'is-success' : 'is-muted'"
        >
          {{ status?.enrolled ? '已建档' : '未建档' }}
        </span>
      </div>
      <div
        v-if="loading && !status"
        class="m-empty"
      >
        正在查询声纹状态...
      </div>
      <div
        v-else
        class="voice-status-grid"
      >
        <div class="voice-stat">
          <span>累计样本数</span>
          <b>{{ status?.sampleCount ?? 0 }}</b>
        </div>
        <div class="voice-stat">
          <span>声纹维度</span>
          <b>{{ status?.dimension ?? 0 }}</b>
        </div>
        <div class="voice-stat voice-stat-wide">
          <span>最近更新时间</span>
          <b>{{ status?.updatedAt ? formatDateTime(status.updatedAt) : '尚未录入' }}</b>
        </div>
        <div
          v-if="status?.displayName"
          class="voice-stat voice-stat-wide"
        >
          <span>绑定姓名</span>
          <b>{{ status.displayName }}</b>
        </div>
      </div>
    </div>

    <div class="m-card voice-record-card">
      <div class="m-card-title">
        <span>5 秒朗读建档</span>
        <span class="m-tag is-warning">16kHz 单声道 WAV</span>
      </div>
      <div class="voice-prompt">
        <div class="voice-prompt-label">请自然朗读下面这句话：</div>
        <div class="voice-prompt-text">“{{ promptText }}”</div>
      </div>
      <el-button
        :type="recording ? 'danger' : 'primary'"
        size="large"
        round
        class="m-primary-full voice-record-btn"
        :loading="recording"
        :disabled="enrolling || recording"
        @click="startRecording"
      >
        {{
          recording
            ? `录音中... 请继续朗读（${countdown} 秒）`
            : enrolling
              ? '正在分析并写入声纹...'
              : status?.enrolled
                ? '重新录入 5 秒声纹'
                : '开始录 5 秒声纹'
        }}
      </el-button>
      <div class="m-muted voice-record-tip">
        请在安静环境、手机靠近嘴边朗读；多录几次可自动增量合并，让声纹识别越来越准。
      </div>
      <div
        v-if="recordingError"
        class="voice-error"
      >
        {{ recordingError }}
      </div>
      <el-button
        plain
        round
        class="m-primary-full"
        icon="Upload"
        :disabled="recording || enrolling"
        @click="triggerFilePick"
      >
        上传本地 WAV 音频文件兜底
      </el-button>
      <input
        ref="fileInputRef"
        type="file"
        accept=".wav,audio/wav,audio/x-wav"
        class="voice-file-input"
        @change="handleFileChange"
      >
    </div>

    <div
      v-if="status?.enrolled"
      class="m-card voice-danger-card"
    >
      <div class="m-card-title">
        <span>清除个人声纹</span>
      </div>
      <div class="m-muted voice-delete-tip">
        删除后所有会议将不再自动识别你的声音，可随时重新录入恢复。
      </div>
      <el-button
        type="danger"
        plain
        round
        class="m-primary-full"
        :loading="deleting"
        @click="handleDelete"
      >
        删除我的声纹档案
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import modal from '@/plugins/modal'
import {
  deleteMyVoiceprint,
  enrollVoiceprint,
  getMyVoiceprint,
  type VoiceprintStatus,
} from '@/api/meeting/wecom'
import { encodeWav, floatToPcm16 } from '@/utils/wecomMobile'

const RECORD_DURATION_SEC = 5
const TARGET_SAMPLE_RATE = 16000

const loading = ref(false)
const status = ref<VoiceprintStatus | null>(null)
const enrolling = ref(false)
const deleting = ref(false)
const recording = ref(false)
const countdown = ref(RECORD_DURATION_SEC)
const recordingError = ref('')
const fileInputRef = ref<HTMLInputElement | null>(null)

const promptText =
  '大家好，我是小美会议助手的使用者，今天我们来录一段五秒的声纹样本，请帮我记住我的声音。'

let recordTimer: number | null = null
let micStream: MediaStream | null = null
let audioCtx: AudioContext | null = null
let processor: ScriptProcessorNode | null = null
let muteGain: GainNode | null = null
const pcmChunks: Int16Array[] = []

function formatDateTime(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const month = date.getMonth() + 1
  const day = date.getDate()
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  return `${month}月${day}日 ${hour}:${minute}`
}

async function loadStatus() {
  loading.value = true
  try {
    const res = await getMyVoiceprint()
    status.value = res.data ?? null
  } finally {
    loading.value = false
  }
}

function cleanupAudio() {
  if (recordTimer !== null) {
    window.clearInterval(recordTimer)
    recordTimer = null
  }
  if (processor) {
    try {
      processor.onaudioprocess = null
      processor.disconnect()
    } catch {
      // ignore
    }
    processor = null
  }
  if (muteGain) {
    try {
      muteGain.disconnect()
    } catch {
      // ignore
    }
    muteGain = null
  }
  if (micStream) {
    micStream.getTracks().forEach((track) => track.stop())
    micStream = null
  }
  if (audioCtx) {
    void audioCtx.close().catch(() => {})
    audioCtx = null
  }
}

async function uploadAudio(blob: Blob, fileName: string) {
  enrolling.value = true
  recordingError.value = ''
  try {
    const res = await enrollVoiceprint(blob, fileName)
    const sampleCount = res.data?.sampleCount ?? 1
    ElMessage.success(`声纹建档成功，累计 ${sampleCount} 个样本`)
    await loadStatus()
  } finally {
    enrolling.value = false
  }
}

function finishRecording() {
  cleanupAudio()
  recording.value = false
  countdown.value = RECORD_DURATION_SEC
  const total = pcmChunks.reduce((sum, chunk) => sum + chunk.length, 0)
  if (total === 0) {
    recordingError.value = '未采集到有效音频，请检查麦克风权限后重试'
    pcmChunks.length = 0
    return
  }
  const merged = new Int16Array(total)
  let offset = 0
  for (const chunk of pcmChunks) {
    merged.set(chunk, offset)
    offset += chunk.length
  }
  pcmChunks.length = 0
  const wavBlob = encodeWav(merged, TARGET_SAMPLE_RATE)
  void uploadAudio(wavBlob, `voiceprint_${Date.now()}.wav`)
}

async function startRecording() {
  if (recording.value || enrolling.value) return
  if (!navigator.mediaDevices?.getUserMedia) {
    recordingError.value = '当前浏览器不支持麦克风录音，请使用下方上传 WAV 文件'
    return
  }
  recordingError.value = ''
  pcmChunks.length = 0
  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    })
    try {
      audioCtx = new AudioContext({ sampleRate: TARGET_SAMPLE_RATE })
    } catch {
      audioCtx = new AudioContext()
    }
    if (audioCtx.state === 'suspended') await audioCtx.resume()
    const inputRate = audioCtx.sampleRate
    const source = audioCtx.createMediaStreamSource(micStream)
    processor = audioCtx.createScriptProcessor(2048, 1, 1)
    processor.onaudioprocess = (ev: AudioProcessingEvent) => {
      if (!recording.value) return
      const input = ev.inputBuffer.getChannelData(0)
      const slice = new Float32Array(input.length)
      slice.set(input)
      pcmChunks.push(floatToPcm16(slice, inputRate, TARGET_SAMPLE_RATE))
    }
    muteGain = audioCtx.createGain()
    muteGain.gain.value = 0.00001
    source.connect(processor)
    processor.connect(muteGain)
    muteGain.connect(audioCtx.destination)

    recording.value = true
    countdown.value = RECORD_DURATION_SEC
    const startedAt = Date.now()
    if (recordTimer !== null) window.clearInterval(recordTimer)
    recordTimer = window.setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000
      const remain = Math.max(0, Math.ceil(RECORD_DURATION_SEC - elapsed))
      countdown.value = remain
      if (elapsed >= RECORD_DURATION_SEC) {
        finishRecording()
      }
    }, 200)
  } catch {
    cleanupAudio()
    recording.value = false
    recordingError.value = '无法访问麦克风，请检查浏览器权限设置，或使用下方上传本地 WAV 文件'
  }
}

function triggerFilePick() {
  if (recording.value || enrolling.value) return
  fileInputRef.value?.click()
}

async function handleFileChange(ev: Event) {
  const target = ev.target as HTMLInputElement
  const file = target.files?.[0]
  target.value = ''
  if (!file) return
  const isWav =
    /\.wav$/i.test(file.name) ||
    file.type === 'audio/wav' ||
    file.type === 'audio/x-wav' ||
    file.type === 'audio/wave'
  if (!isWav) {
    recordingError.value = '请上传标准 WAV 音频文件（建议 16kHz 单声道，时长约 5 秒）'
    return
  }
  await uploadAudio(file, file.name)
}

async function handleDelete() {
  try {
    await modal.confirm('确认删除当前个人声纹档案吗？删除后会议中将不再自动识别你的声音。')
  } catch {
    return
  }
  deleting.value = true
  try {
    await deleteMyVoiceprint()
    ElMessage.success('个人声纹档案已删除')
    await loadStatus()
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  void loadStatus()
})

onBeforeUnmount(() => {
  recording.value = false
  cleanupAudio()
  pcmChunks.length = 0
})
</script>

<style scoped>
.wecom-voiceprint {
  padding-top: 20px;
}

.voice-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 0 2px;
}

.voice-head > div:first-child {
  flex: 1;
  min-width: 0;
}

.voice-head .el-button {
  flex-shrink: 0;
}

.voice-status-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
}

.voice-stat {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid #eef2f9;
  min-width: 0;
  box-sizing: border-box;

  span {
    font-size: 11px;
    color: #94a3b8;
  }

  b {
    font-size: 15px;
    color: #0f172a;
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
}

.voice-stat-wide {
  grid-column: 1 / -1;
}

.voice-prompt {
  padding: 12px 14px;
  border-radius: 14px;
  background: linear-gradient(135deg, #eff6ff 0%, #f5f3ff 100%);
  border: 1px solid #bfdbfe;
  margin-bottom: 12px;
}

.voice-prompt-label {
  font-size: 11px;
  color: #64748b;
  margin-bottom: 4px;
}

.voice-prompt-text {
  font-size: 14px;
  font-weight: 600;
  line-height: 1.6;
  color: #1e3a8a;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.voice-record-btn {
  height: 48px;
  min-height: 48px;
  font-weight: 700;
  margin-left: 0;
}

.voice-record-tip {
  margin: 9px 0 12px;
}

.voice-record-card :deep(.el-button + .el-button) {
  margin-left: 0;
}

.voice-error {
  margin: -4px 0 10px;
  font-size: 12px;
  line-height: 1.5;
  color: #dc2626;
  overflow-wrap: anywhere;
}

.voice-file-input {
  display: none;
}

.voice-delete-tip {
  margin-bottom: 10px;
}

@media (max-width: 340px) {
  .voice-stat {
    padding: 8px 10px;
  }

  .voice-stat b {
    font-size: 14px;
  }
}
</style>
