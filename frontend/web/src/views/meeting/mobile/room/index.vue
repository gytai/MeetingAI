<template>
  <div class="room-page">
    <div class="wake-banner">
      <span class="wake-dot" />
      <span class="wake-text">录音中 · 请保持屏幕常亮，勿锁屏或切到其他应用</span>
      <span class="wake-status">{{ wakeLockLabelText }}</span>
    </div>

    <div class="room-body">
      <div class="room-head">
        <div class="room-head-left">
          <el-button
            link
            icon="ArrowLeft"
            class="room-back"
            @click="goHome"
          >
            返回
          </el-button>
          <div class="room-title">
            {{ meetingTitle }}
          </div>
        </div>
        <span
          class="m-tag"
          :class="wsStatus === 'connected' ? 'is-success' : wsStatus === 'connecting' ? '' : 'is-danger'"
        >
          {{ wsStatusLabel }}
        </span>
      </div>

      <div class="room-stats">
        <div class="room-stat">
          <span class="room-stat-label">时长</span>
          <b>{{ durationText }}</b>
        </div>
        <div class="room-stat">
          <span class="room-stat-label">实时音频帧</span>
          <b>{{ micFramesSent }}</b>
        </div>
        <div class="room-stat">
          <span class="room-stat-label">已留存录音段</span>
          <b>{{ recordingCount }}</b>
        </div>
      </div>

      <el-alert
        v-if="serviceDegraded"
        type="warning"
        :closable="false"
        show-icon
        :title="serviceReason || '语音识别服务暂不可达，录音仍会安全留存，待恢复后可重新转写'"
      />

      <div class="m-card room-control-card">
        <div class="m-card-title">
          <span>麦克风实时采集</span>
          <span class="m-muted">16kHz PCM · 100ms 分帧推流</span>
        </div>
        <el-button
          :type="micActive ? 'danger' : 'primary'"
          size="large"
          round
          class="m-primary-full room-mic-btn"
          :icon="micActive ? 'VideoPause' : 'Microphone'"
          @click="toggleMic"
        >
          {{ micActive ? '停止采集' : '开始采集麦克风' }}
        </el-button>
        <div
          v-if="micError"
          class="room-mic-error"
        >
          {{ micError }}
        </div>
        <div class="m-muted room-mic-note">
          手机企微内切后台会被系统暂停麦克风，请保持页面前台亮屏；长会议建议用会议室电脑开录。
        </div>
      </div>

      <div class="m-card room-transcript-card">
        <div class="m-card-title">
          <span>实时字幕</span>
          <span class="m-muted">{{ transcripts.length }} 句</span>
        </div>
        <div
          ref="transcriptScrollRef"
          class="transcript-scroll"
        >
          <div
            v-if="transcripts.length === 0 && !interimText"
            class="m-empty"
          >
            开始面聊后，实时转写字幕会出现在这里
          </div>
          <div
            v-for="para in displayParagraphs"
            :key="para.key"
            class="transcript-line"
          >
            <span
              class="ts-time"
              :title="paraTimeTitle(para)"
            >{{ formatUtteranceTime(para.entryStartMsList[0]) }}</span>
            <span
              class="speaker-badge"
              :class="{ 'is-real': isRealSpeakerLabel(para.speakerLabel) }"
            >
              {{ para.speakerLabel }}
            </span>
            <span class="transcript-text">
              {{ para.content }}
              <!-- 合并段内其余各句的开口时刻以次行独立可见，避免主行重复堆叠 -->
              <span
                v-if="para.entryStartMsList.length > 1"
                class="ts-subtimes"
              >{{
                para.entryStartMsList
                  .slice(1)
                  .map((t) => formatUtteranceTime(t))
                  .filter(Boolean)
                  .join(' · ')
              }}</span>
            </span>
          </div>
          <div
            v-if="interimText"
            class="transcript-line is-interim"
          >
            <span class="ts-time">{{
              interimStartMs !== null ? formatUtteranceTime(interimStartMs) : '实时'
            }}</span>
            <span
              class="speaker-badge"
              :class="{ 'is-real': isRealSpeakerLabel(interimSpeaker) }"
            >
              {{ interimSpeaker || '识别中' }}
            </span>
            <span class="transcript-text">{{ interimText }}</span>
          </div>
        </div>
      </div>

      <el-button
        type="primary"
        size="large"
        round
        class="m-primary-full room-end-btn"
        :loading="ending"
        @click="handleEndMeeting"
      >
        {{ ending ? '正在结束并生成纪要...' : '结束面聊并生成纪要' }}
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import modal from '@/plugins/modal'
import {
  buildMeetingWsUrl,
  endMeeting,
  getMeeting,
  getMeetingMinutes,
  listMeetingTranscripts,
  unwrapListResponse,
  type MeetingMinutesDetail,
  type MeetingMinutesItem,
  type TranscriptItem,
  type WsRecordingSavedPayload,
  type WsServerEnvelope,
  type WsSessionReadyPayload,
  type WsServiceStatusPayload,
  type WsSpeakerRenamedPayload,
  type WsTranscriptUpdatePayload,
} from '@/api/meeting'
import { isRealSpeakerLabel } from '@/utils/wecomMobile'
import { mergeTranscriptParagraphs, type TranscriptParagraph } from '@/utils/transcriptParagraphs'

interface WakeLockSentinelLike {
  release: () => Promise<void>
  addEventListener?: (type: string, listener: () => void) => void
}

const route = useRoute()
const router = useRouter()

const meetingId = computed(() => Number(route.params.meetingId || 0))
const meetingTitle = ref('面聊录音室')
const wsStatus = ref<'connecting' | 'connected' | 'disconnected'>('connecting')

/**
 * 会议真实开始时间（本地毫秒时间戳），作为每句转写绝对时刻的基准。
 * 来源：REST 详情 startTime 或 WS SESSION_READY.startTime（进入中时 REST 可能为空）。
 * 为 null 时显示层回退相对进度时间，不伪造绝对时刻。
 */
const meetingStartEpochMs = ref<number | null>(null)

/**
 * 房间内转写条目：startMs/endMs 允许为 null——服务端未给时间时不伪造，
 * 显示层据此回退相对时间；分组/合并逻辑内部仍用数值兜底。
 */
type RoomTranscriptItem = Omit<TranscriptItem, 'startMs' | 'endMs'> & {
  startMs: number | null
  endMs: number | null
}
const transcripts = ref<RoomTranscriptItem[]>([])
const interimText = ref('')
const interimSpeaker = ref('')
// 临时字幕的开口偏移（相对会议开始）；无有效 startMs 时为 null，仅显示“实时”
const interimStartMs = ref<number | null>(null)
const serviceDegraded = ref(false)
const serviceReason = ref('')
const recordingCount = ref(0)
const pendingRecordingCount = ref(0)
const micActive = ref(false)
const micFramesSent = ref(0)
const micError = ref('')
const ending = ref(false)
const elapsedSeconds = ref(0)
const wakeLockLabel = ref<'idle' | 'active' | 'unsupported'>('idle')
const transcriptScrollRef = ref<HTMLElement | null>(null)

const displayParagraphs = computed(() => mergeTranscriptParagraphs(transcripts.value))

const wsStatusLabel = computed(() => {
  if (wsStatus.value === 'connected') return '实时通道已连接'
  if (wsStatus.value === 'connecting') return '连接中...'
  return '连接断开，重连中'
})

const durationText = computed(() => {
  const total = Math.max(0, elapsedSeconds.value)
  const h = String(Math.floor(total / 3600)).padStart(2, '0')
  const m = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
  const s = String(total % 60).padStart(2, '0')
  return `${h}:${m}:${s}`
})

const wakeLockLabelText = computed(() => {
  if (wakeLockLabel.value === 'active') return '防息屏已启用'
  if (wakeLockLabel.value === 'unsupported') return '当前浏览器不支持防息屏'
  return '防息屏待激活'
})

function formatMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor((ms || 0) / 1000))
  const m = String(Math.floor(totalSec / 60)).padStart(2, '0')
  const s = String(totalSec % 60).padStart(2, '0')
  return `${m}:${s}`
}

/** 将毫秒时间戳按浏览器本地时区格式化为 HH:mm:ss；跨天自然进位，超过一小时不截断。 */
function formatClockTime(epochMs: number): string {
  const dt = new Date(epochMs)
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  const ss = String(dt.getSeconds()).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

/**
 * 单句转写的实际开口时刻：会议开始时间 + 相对偏移，显示 HH:mm:ss。
 * 缺偏移返回空串（不伪造）；缺会议开始时间（离线导入等）回退相对进度时间。
 * 0 是有效偏移，不做真值判断。
 */
function formatUtteranceTime(startMs: number | null | undefined): string {
  if (typeof startMs !== 'number' || !Number.isFinite(startMs)) return ''
  const base = meetingStartEpochMs.value
  if (base === null) return formatMs(startMs)
  return formatClockTime(base + startMs)
}

/** 合并段内逐条开口时刻的悬浮提示：每条转写的时间独立可见，避免主行重复堆叠。 */
function paraTimeTitle(para: TranscriptParagraph): string {
  return para.entryStartMsList
    .map((t, i) => `第 ${i + 1} 句 ${formatUtteranceTime(t) || '无时间'}`)
    .join(' · ')
}

let ws: WebSocket | null = null
let pingTimer: number | null = null
let reconnectTimer: number | null = null
let reconnectAttempts = 0
let durationTimer: number | null = null
let unmounted = false
let wakeLockSentinel: WakeLockSentinelLike | null = null

let micStream: MediaStream | null = null
let micAudioCtx: AudioContext | null = null
let micProcessor: ScriptProcessorNode | null = null
let micMuteGain: GainNode | null = null

function makeRequestId(): string {
  return `m_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

function scrollTranscriptToBottom() {
  nextTick(() => {
    const el = transcriptScrollRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

/* ==================== 防息屏锁 ==================== */

async function acquireWakeLock() {
  try {
    const nav = navigator as Navigator & {
      wakeLock?: { request: (type: 'screen') => Promise<WakeLockSentinelLike> }
    }
    if (!nav.wakeLock) {
      wakeLockLabel.value = 'unsupported'
      return
    }
    if (wakeLockSentinel) return
    wakeLockSentinel = await nav.wakeLock.request('screen')
    wakeLockLabel.value = 'active'
    wakeLockSentinel.addEventListener?.('release', () => {
      wakeLockSentinel = null
      if (!unmounted && wakeLockLabel.value === 'active') wakeLockLabel.value = 'idle'
    })
  } catch {
    wakeLockLabel.value = 'idle'
  }
}

function releaseWakeLock() {
  if (wakeLockSentinel) {
    void wakeLockSentinel.release().catch(() => {})
    wakeLockSentinel = null
  }
  wakeLockLabel.value = 'idle'
}

function handleVisibilityChange() {
  if (document.visibilityState === 'visible' && !unmounted) {
    void acquireWakeLock()
  }
}

/* ==================== WebSocket ==================== */

function sendWsMessage(
  type: 'CONTROL' | 'SIMULATE_SPEECH' | 'PING',
  payload: Record<string, unknown>
): boolean {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    if (type !== 'PING') ElMessage.warning('实时连接尚未就绪，正在重连...')
    return false
  }
  ws.send(JSON.stringify({ type, requestId: makeRequestId(), payload }))
  return true
}

function connectWebSocket() {
  if (unmounted || !meetingId.value) return
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return
  wsStatus.value = 'connecting'
  const socket = new WebSocket(buildMeetingWsUrl(meetingId.value))
  ws = socket
  socket.onopen = () => {
    wsStatus.value = 'connected'
    reconnectAttempts = 0
    if (pingTimer !== null) window.clearInterval(pingTimer)
    pingTimer = window.setInterval(() => {
      sendWsMessage('PING', { ts: Date.now() })
    }, 20000)
  }
  socket.onmessage = (event: MessageEvent) => {
    if (typeof event.data !== 'string') return
    try {
      const msg = JSON.parse(event.data) as WsServerEnvelope<Record<string, unknown>>
      handleServerMessage(msg)
    } catch {
      // 忽略无法解析的帧
    }
  }
  socket.onerror = () => {
    wsStatus.value = 'disconnected'
  }
  socket.onclose = (ev: CloseEvent) => {
    wsStatus.value = 'disconnected'
    if (pingTimer !== null) {
      window.clearInterval(pingTimer)
      pingTimer = null
    }
    if (ev.code === 4001) {
      ElMessage.error('登录凭证已失效，请重新进入企微免登')
      void router.replace(`/m/auth?redirect=${encodeURIComponent(route.fullPath)}`)
      return
    }
    if (ev.code === 4003) {
      ElMessage.error('无权访问该会议室')
      return
    }
    if (ev.code === 4004) {
      ElMessage.error('会议不存在或已被删除')
      return
    }
    if (!unmounted) {
      reconnectAttempts += 1
      const delay = Math.min(8000, 1200 * reconnectAttempts)
      reconnectTimer = window.setTimeout(() => {
        connectWebSocket()
      }, delay)
    }
  }
}

function handleServerMessage(msg: WsServerEnvelope<Record<string, unknown>>) {
  switch (msg.type) {
    case 'SESSION_READY': {
      const p = msg.payload as unknown as WsSessionReadyPayload
      if (p.title) meetingTitle.value = p.title
      if (typeof p.recordingCount === 'number') recordingCount.value = p.recordingCount
      if (typeof p.pendingRecordingCount === 'number') {
        pendingRecordingCount.value = p.pendingRecordingCount
      }
      // WS 下发的会议真实开始时间：REST 为空（正在进入会议）时以此作为绝对时刻基准
      if (p.startTime) {
        const epoch = new Date(p.startTime).getTime()
        if (!Number.isNaN(epoch)) meetingStartEpochMs.value = epoch
      }
      break
    }
    case 'SERVICE_STATUS': {
      const p = msg.payload as unknown as WsServiceStatusPayload
      serviceDegraded.value = !p.allAvailable
      serviceReason.value = p.reason || p.asrMessage || p.llmMessage || ''
      break
    }
    case 'RECORDING_SAVED': {
      const p = msg.payload as unknown as WsRecordingSavedPayload
      recordingCount.value = p.recordingCount ?? recordingCount.value + 1
      pendingRecordingCount.value = p.pendingRecordingCount ?? pendingRecordingCount.value
      break
    }
    case 'TRANSCRIPT_UPDATE': {
      const p = msg.payload as unknown as WsTranscriptUpdatePayload
      if (!p.isFinal) {
        interimText.value = p.content || ''
        interimSpeaker.value = p.speakerLabel || ''
        interimStartMs.value =
          typeof p.startMs === 'number' && Number.isFinite(p.startMs) ? p.startMs : null
        scrollTranscriptToBottom()
        return
      }
      interimText.value = ''
      interimSpeaker.value = ''
      interimStartMs.value = null
      const item: RoomTranscriptItem = {
        transcriptId: p.transcriptId,
        meetingId: meetingId.value,
        seqNo: p.seqNo,
        speakerLabel: p.speakerLabel || '说话人 1',
        content: p.content,
        // 缺时间保持 null，不用计时器/收到消息的当前时间冒充说话时间
        startMs: typeof p.startMs === 'number' && Number.isFinite(p.startMs) ? p.startMs : null,
        endMs: typeof p.endMs === 'number' && Number.isFinite(p.endMs) ? p.endMs : null,
        isFinal: true,
      }
      const index = p.transcriptId
        ? transcripts.value.findIndex((t) => t.transcriptId === p.transcriptId)
        : -1
      if (index >= 0) transcripts.value[index] = item
      else transcripts.value.push(item)
      scrollTranscriptToBottom()
      break
    }
    case 'SPEAKER_RENAMED': {
      const p = msg.payload as unknown as WsSpeakerRenamedPayload
      if (p.transcriptId) {
        const target = transcripts.value.find((t) => t.transcriptId === p.transcriptId)
        if (target && p.newSpeaker) target.speakerLabel = p.newSpeaker
      } else if (p.oldSpeaker && p.newSpeaker) {
        for (const item of transcripts.value) {
          if (item.speakerLabel === p.oldSpeaker) item.speakerLabel = p.newSpeaker
        }
        if (interimSpeaker.value === p.oldSpeaker) interimSpeaker.value = p.newSpeaker
      }
      break
    }
    case 'ERROR': {
      const p = msg.payload as unknown as { message?: string }
      ElMessage.warning(p.message || '实时会议引擎提示异常')
      break
    }
    case 'PONG':
    default:
      break
  }
}

/* ==================== 16kHz PCM 采集 ==================== */

async function startMic() {
  if (micActive.value) return
  if (!navigator.mediaDevices?.getUserMedia) {
    micError.value = '当前浏览器不支持麦克风采集，请使用 HTTPS 或 localhost 访问'
    ElMessage.error(micError.value)
    return
  }
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    ElMessage.warning('实时通道尚未连接就绪，请稍候再试')
    return
  }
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
      micAudioCtx = new AudioContext({ sampleRate: 16000 })
    } catch {
      micAudioCtx = new AudioContext()
    }
    if (micAudioCtx.state === 'suspended') await micAudioCtx.resume()
    const source = micAudioCtx.createMediaStreamSource(micStream)
    const inputSampleRate = micAudioCtx.sampleRate
    const targetSampleRate = 16000
    const ratio = inputSampleRate / targetSampleRate
    const frameSamples = 1600
    const pcmQueue: number[] = []
    micFramesSent.value = 0

    micProcessor = micAudioCtx.createScriptProcessor(2048, 1, 1)
    micProcessor.onaudioprocess = (ev: AudioProcessingEvent) => {
      if (!micActive.value || !ws || ws.readyState !== WebSocket.OPEN) return
      const input = ev.inputBuffer.getChannelData(0)
      if (Math.abs(ratio - 1) < 0.001) {
        for (let i = 0; i < input.length; i++) {
          const clamped = Math.max(-1, Math.min(1, input[i]))
          pcmQueue.push(clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff))
        }
      } else {
        const outLen = Math.floor(input.length / ratio)
        for (let i = 0; i < outLen; i++) {
          const srcIdx = i * ratio
          const i0 = Math.floor(srcIdx)
          const i1 = Math.min(i0 + 1, input.length - 1)
          const frac = srcIdx - i0
          const sample = input[i0] * (1 - frac) + input[i1] * frac
          const clamped = Math.max(-1, Math.min(1, sample))
          pcmQueue.push(clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff))
        }
      }
      while (pcmQueue.length >= frameSamples) {
        const frame = pcmQueue.splice(0, frameSamples)
        const int16 = new Int16Array(frame)
        try {
          ws.send(int16.buffer)
          micFramesSent.value += 1
        } catch {
          // 忽略瞬时发送失败
        }
      }
    }
    micMuteGain = micAudioCtx.createGain()
    micMuteGain.gain.value = 0.00001
    source.connect(micProcessor)
    micProcessor.connect(micMuteGain)
    micMuteGain.connect(micAudioCtx.destination)

    micActive.value = true
    micError.value = ''
    sendWsMessage('CONTROL', { action: 'start_recording', sampleRate: 16000 })
    await acquireWakeLock()
    ElMessage.success('麦克风已开启，正在实时采集并推送 16kHz PCM')
  } catch {
    micError.value = '无法访问麦克风，请检查浏览器麦克风权限设置'
    ElMessage.error(micError.value)
    stopMic(false)
  }
}

function stopMic(sendControl = true) {
  const wasActive = micActive.value
  micActive.value = false
  if (wasActive && sendControl) {
    sendWsMessage('CONTROL', { action: 'stop_recording' })
  }
  if (micProcessor) {
    try {
      micProcessor.onaudioprocess = null
      micProcessor.disconnect()
    } catch {
      // ignore
    }
    micProcessor = null
  }
  if (micMuteGain) {
    try {
      micMuteGain.disconnect()
    } catch {
      // ignore
    }
    micMuteGain = null
  }
  if (micStream) {
    micStream.getTracks().forEach((track) => track.stop())
    micStream = null
  }
  if (micAudioCtx) {
    void micAudioCtx.close().catch(() => {})
    micAudioCtx = null
  }
}

function toggleMic() {
  if (micActive.value) stopMic(true)
  else void startMic()
}

/* ==================== 结束会议并生成纪要 ==================== */

async function resolveMinutesId(meetingIdValue: number, directId?: number | null) {
  if (directId) return directId
  const res = await getMeetingMinutes(meetingIdValue).catch(() => null)
  const raw = res?.data
  if (!raw) return null
  if (Array.isArray(raw)) return (raw as MeetingMinutesItem[])[0]?.minutesId ?? null
  const detail = raw as MeetingMinutesDetail
  return detail.latest?.minutesId ?? detail.versions?.[0]?.minutesId ?? null
}

async function handleEndMeeting() {
  if (ending.value) return
  try {
    await modal.confirm('确认结束面聊并生成会议纪要吗？')
  } catch {
    return
  }
  ending.value = true
  stopMic(true)
  releaseWakeLock()
  try {
    const res = await endMeeting(meetingId.value, { autoGenerateMinutes: true })
    const data = res.data
    const minutesId = await resolveMinutesId(meetingId.value, data?.minutesId ?? null)
    if (minutesId) {
      ElMessage.success('面聊已结束，会议纪要已生成')
      await router.replace({
        path: `/m/minutes/${minutesId}`,
        query: { meetingId: String(meetingId.value) },
      })
    } else {
      ElMessage.warning(data?.minutesSkippedReason || '会议已结束，纪要正在生成中')
      await router.replace('/m/home')
    }
  } finally {
    ending.value = false
  }
}

function goHome() {
  void router.push('/m/home')
}

async function initRoom() {
  if (!meetingId.value) return
  const [detailRes, transcriptRes] = await Promise.all([
    getMeeting(meetingId.value).catch(() => null),
    listMeetingTranscripts(meetingId.value).catch(() => null),
  ])
  if (!detailRes?.data) {
    wsStatus.value = 'disconnected'
    return
  }
  if (detailRes.data.title) meetingTitle.value = detailRes.data.title
  if (detailRes.data.startTime) {
    const epoch = new Date(detailRes.data.startTime).getTime()
    if (!Number.isNaN(epoch)) meetingStartEpochMs.value = epoch
  }
  transcripts.value = unwrapListResponse(transcriptRes)
  scrollTranscriptToBottom()
  connectWebSocket()
}

onMounted(() => {
  durationTimer = window.setInterval(() => {
    elapsedSeconds.value += 1
  }, 1000)
  document.addEventListener('visibilitychange', handleVisibilityChange)
  void acquireWakeLock()
  void initRoom()
})

onBeforeUnmount(() => {
  unmounted = true
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  stopMic(false)
  releaseWakeLock()
  if (durationTimer !== null) window.clearInterval(durationTimer)
  if (pingTimer !== null) window.clearInterval(pingTimer)
  if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
  if (ws) {
    ws.onclose = null
    ws.close()
    ws = null
  }
})
</script>

<style scoped>
.room-page {
  min-height: 100vh;
  min-height: 100dvh;
  display: flex;
  flex-direction: column;
  background: #f4f6fb;
  overflow-x: hidden;
  /* 抵消 MobileLayout 顶部安全区留白，由吸顶唤醒横幅自行承载安全区 */
  margin-top: calc(-1 * env(safe-area-inset-top));
}

.wake-banner {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 14px;
  padding-top: calc(10px + env(safe-area-inset-top));
  background: linear-gradient(90deg, #fff7ed 0%, #fffbeb 100%);
  border-bottom: 1px solid #fed7aa;
  color: #9a3412;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.45;
  box-sizing: border-box;
}

.wake-dot {
  width: 8px;
  height: 8px;
  margin-top: 4px;
  border-radius: 50%;
  background: #f97316;
  flex-shrink: 0;
  box-shadow: 0 0 0 4px rgba(249, 115, 22, 0.18);
  animation: wake-pulse 1.5s ease-in-out infinite;
}

.wake-text {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.wake-status {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
  background: rgba(234, 88, 12, 0.12);
  color: #c2410c;
  white-space: nowrap;
  max-width: 46vw;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 400px) {
  .wake-banner {
    flex-wrap: wrap;
    gap: 6px 8px;
    padding-left: 12px;
    padding-right: 12px;
  }

  .wake-text {
    flex: 1 1 calc(100% - 24px);
    font-size: 11.5px;
  }

  .wake-status {
    margin-left: 16px;
    max-width: calc(100% - 16px);
  }
}

@keyframes wake-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.4;
    transform: scale(0.8);
  }
}

.room-body {
  padding: 12px 14px 24px;
  padding-bottom: calc(24px + env(safe-area-inset-bottom));
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.room-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 2px 2px 0;
  min-width: 0;
}

.room-head-left {
  flex: 1;
  min-width: 0;
}

.room-back {
  padding: 0 8px;
  margin-left: -8px;
  margin-bottom: 2px;
  min-height: 44px;
  font-size: 12px;
}

.room-title {
  font-size: 18px;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.35;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.room-head .m-tag {
  flex-shrink: 0;
  margin-top: 8px;
  white-space: nowrap;
}

.room-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  min-width: 0;
}

.room-stat {
  padding: 10px 12px;
  border-radius: 14px;
  background: #ffffff;
  border: 1px solid #e8edf7;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  box-sizing: border-box;
}

.room-stat-label {
  font-size: 11px;
  color: #94a3b8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.room-stat b {
  font-size: 16px;
  color: #0f172a;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 375px) {
  .room-stats {
    gap: 6px;
  }

  .room-stat {
    padding: 8px;
  }

  .room-stat-label {
    font-size: 10px;
  }

  .room-stat b {
    font-size: 14px;
  }
}

.room-mic-btn {
  height: 46px;
  font-size: 14px;
  font-weight: 700;
}

.room-mic-error {
  margin-top: 8px;
  font-size: 12px;
  color: #dc2626;
  overflow-wrap: anywhere;
}

.room-mic-note {
  margin-top: 8px;
}

.room-transcript-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.transcript-scroll {
  min-height: 150px;
  max-height: min(44vh, 360px);
  overflow-y: auto;
  overflow-x: hidden;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior: contain;
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding-right: 2px;
  min-width: 0;
}

.transcript-line {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 10px;
  border-radius: 12px;
  background: #f8fafc;
  font-size: 13px;
  line-height: 1.55;
  min-width: 0;
  max-width: 100%;
  box-sizing: border-box;
}

.transcript-line.is-interim {
  background: #eff6ff;
  color: #1d4ed8;
}

/* 每句开口时刻：HH:mm:ss 不截断，窄屏也不换行 */
.ts-time {
  flex-shrink: 0;
  font-size: 11px;
  line-height: 1.55;
  color: #94a3b8;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* 合并段内其余各句开口时刻的次行，长文本自适应换行 */
.ts-subtimes {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: #94a3b8;
  font-variant-numeric: tabular-nums;
  word-break: break-word;
}

.speaker-badge {
  flex-shrink: 0;
  max-width: 92px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: #e2e8f0;
  color: #475569;
}

.speaker-badge.is-real {
  background: linear-gradient(135deg, #dbeafe 0%, #e0f2fe 100%);
  color: #1d4ed8;
  border: 1px solid #93c5fd;
}

.transcript-text {
  flex: 1;
  min-width: 0;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.room-end-btn {
  height: 50px;
  min-height: 50px;
  font-size: 15px;
  font-weight: 700;
  margin-top: 2px;
  box-shadow: 0 14px 24px -16px rgba(37, 99, 235, 0.85);
}

@media (max-width: 360px) {
  .room-body {
    padding-left: 12px;
    padding-right: 12px;
    gap: 10px;
  }

  .room-title {
    font-size: 16px;
  }

  .speaker-badge {
    max-width: 76px;
  }
}
</style>
