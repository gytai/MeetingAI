/**
 * 录音会话管理：麦克风帧由渲染进程采集后经 IPC 送入，系统声音由主进程采集器提供，
 * 两者按配置选择或混合后加密落盘，停止时登记本地录音元数据并交给上传队列。
 */

import { app } from 'electron'
import { join } from 'node:path'

import { RecordingWriter } from './container'
import { getSettings } from '../config'
import { getRecordingKey } from '../recordingKey'
import { createSystemAudioCapture, type SystemAudioCapture } from './systemAudio'
import { addRecording } from '../localStore'
import { notify } from '../notify'
import { enqueueUpload } from '../upload/queue'
import { mixPcm16, SAMPLE_RATE, isCaptureConfigValid } from '../../shared/recording'
import { CHUNK_SIZE } from '../../shared/settings'
import type { LocalRecording, RecordingStatus } from '../../shared/types'

interface ActiveRecording {
  localRecordingId: string
  localMeetingId: string
  serverMeetingId: number | null
  fileName: string
  path: string
  writer: RecordingWriter
  system: SystemAudioCapture | null
  microphone: boolean
  systemAudio: boolean
  deviceLabel: string
  startedAt: number
  pausedAt: number | null
  accumulatedMs: number
  samples: number
  systemQueue: Int16Array[]
}

let active: ActiveRecording | null = null
let systemAudioError = ''

/** 系统声音待混合缓冲上限（约 5 秒），超出丢弃最旧帧。 */
const MAX_SYSTEM_QUEUE_FRAMES = 50

function recordingsDir(): string {
  return join(app.getPath('userData'), 'recordings')
}

/**
 * 开始录音。
 *
 * @param input 录音入参
 * @returns 结果与本地录音ID
 */
export function lastSystemAudioError(): string {
  return systemAudioError
}

export async function startRecording(input: {
  localMeetingId: string
  serverMeetingId: number | null
  fileName?: string
  microphone: boolean
  systemAudio: boolean
  deviceLabel?: string
}): Promise<{ ok: boolean; message?: string; localRecordingId?: string }> {
  if (active) return { ok: false, message: '已有录音正在进行' }
  if (!isCaptureConfigValid(process.platform, input.microphone, input.systemAudio)) {
    return { ok: false, message: '当前平台不支持该采集组合（Mac 首版仅支持麦克风）' }
  }

  const localRecordingId = `rec_local_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`
  const path = join(recordingsDir(), `${localRecordingId}.enc`)
  const fileName = input.fileName || `会议录音-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.wav`
  const writer = new RecordingWriter(path, getRecordingKey(), SAMPLE_RATE, CHUNK_SIZE)

  let system: SystemAudioCapture | null = null
  if (input.systemAudio) {
    system = createSystemAudioCapture(process.platform, getSettings().systemAudioHelper ?? null)
    if (!system) {
      writer.abort()
      return { ok: false, message: '当前平台不支持系统声音采集' }
    }
    // 助手启动失败或异常退出时记录到录音状态，界面可提示
    system.onError = (message) => {
      systemAudioError = message
    }
  }

  active = {
    localRecordingId,
    localMeetingId: input.localMeetingId,
    serverMeetingId: input.serverMeetingId,
    fileName,
    path,
    writer,
    system,
    microphone: input.microphone,
    systemAudio: input.systemAudio,
    deviceLabel: input.deviceLabel || '默认麦克风',
    startedAt: Date.now(),
    pausedAt: null,
    accumulatedMs: 0,
    samples: 0,
    systemQueue: [],
  }

  systemAudioError = ''
  if (system) {
    try {
      await system.start((pcm) => pushSystemFrame(pcm))
    } catch (error) {
      writer.abort()
      active = null
      return { ok: false, message: error instanceof Error ? error.message : '系统声音采集助手启动失败' }
    }
  }
  notify('recording-started', `${fileName} 已开始，音频先保存在本机`)
  return { ok: true, localRecordingId }
}

function writeSamples(samples: Int16Array): void {
  if (!active || active.pausedAt !== null) return
  const bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength)
  active.writer.append(bytes)
  active.samples += samples.length
}

/**
 * 接收渲染进程送来的麦克风 PCM 帧。
 *
 * @param pcm 16 位单声道 PCM
 */
export function pushMicFrame(pcm: Int16Array): void {
  if (!active || !active.microphone) return
  if (!active.systemAudio) {
    writeSamples(pcm)
    return
  }
  const system = takeSystemSamples(pcm.length)
  writeSamples(mixPcm16(pcm, system))
}

/**
 * 接收系统声音 PCM 帧。
 *
 * @param pcm 16 位单声道 PCM
 */
export function pushSystemFrame(pcm: Int16Array): void {
  if (!active || !active.systemAudio) return
  if (active.pausedAt !== null) return // 暂停时丢弃系统声音帧，避免缓冲无界增长
  if (!active.microphone) {
    writeSamples(pcm)
    return
  }
  // 麦克风异常导致缓冲堆积时丢弃最旧帧，防止内存增长
  if (active.systemQueue.length >= MAX_SYSTEM_QUEUE_FRAMES) active.systemQueue.shift()
  active.systemQueue.push(pcm)
}

function takeSystemSamples(length: number): Int16Array {
  const out = new Int16Array(length)
  if (!active) return out
  let filled = 0
  while (filled < length && active.systemQueue.length) {
    const head = active.systemQueue[0]
    const take = Math.min(head.length, length - filled)
    out.set(head.subarray(0, take), filled)
    filled += take
    if (take === head.length) active.systemQueue.shift()
    else active.systemQueue[0] = head.subarray(take)
  }
  return out
}

/** 暂停录音。 */
export function pauseRecording(): void {
  if (!active || active.pausedAt !== null) return
  active.pausedAt = Date.now()
  active.accumulatedMs += active.pausedAt - active.startedAt
  // 暂停期间不再混音，清空待混合的系统声音缓冲
  active.systemQueue = []
}

/** 继续录音。 */
export function resumeRecording(): void {
  if (!active || active.pausedAt === null) return
  active.startedAt = Date.now()
  active.pausedAt = null
}

/**
 * 结束录音：加密文件收尾、登记元数据并交给上传队列。
 *
 * @returns 本地录音元数据；没有进行中的录音时返回 null
 */
export async function stopRecording(): Promise<LocalRecording | null> {
  const current = active
  if (!current) return null
  active = null
  if (current.system) await current.system.stop()

  const meta = current.writer.finalize()
  const durationMs = Math.round((current.samples / SAMPLE_RATE) * 1000)
  const recording: LocalRecording = {
    localRecordingId: current.localRecordingId,
    localMeetingId: current.localMeetingId,
    serverMeetingId: current.serverMeetingId,
    uploadId: null,
    fileName: current.fileName,
    contentType: 'audio/wav',
    fileSize: meta.fileSize,
    fileSha256: meta.fileSha256,
    chunkSize: meta.chunkSize,
    totalChunks: meta.totalChunks,
    chunkDigests: meta.chunkDigests,
    localPath: current.path,
    durationMs,
    sampleRate: SAMPLE_RATE,
    state: 'waiting_meeting',
    uploadAttempt: 0,
    attempts: 0,
    nextRetryAt: null,
    lastError: '',
    createdAt: new Date().toISOString(),
    uploadedAt: null,
    transcriptionJobId: null,
    fileExists: true,
  }
  addRecording(recording)
  notify('recording-stopped', `${recording.fileName} 已保存到本机，联网后自动上传`)
  enqueueUpload(recording.localRecordingId)
  return recording
}

/** 丢弃进行中的录音（不登记元数据）。 */
export async function cancelRecording(): Promise<void> {
  const current = active
  if (!current) return
  active = null
  if (current.system) await current.system.stop()
  current.writer.abort()
}

/** 当前录音状态。 */
export function recordingStatus(): RecordingStatus {
  if (!active) {
    return {
      active: false,
      paused: false,
      elapsedMs: 0,
      localRecordingId: null,
      localMeetingId: null,
      deviceLabel: '',
      systemAudioEnabled: false,
      source: 'mic',
    }
  }
  const elapsed = active.pausedAt !== null ? active.accumulatedMs : active.accumulatedMs + (Date.now() - active.startedAt)
  return {
    active: true,
    paused: active.pausedAt !== null,
    elapsedMs: elapsed,
    localRecordingId: active.localRecordingId,
    localMeetingId: active.localMeetingId,
    deviceLabel: active.deviceLabel,
    systemAudioEnabled: active.systemAudio,
    source: active.microphone && active.systemAudio ? 'mixed' : active.systemAudio ? 'system' : 'mic',
  }
}
