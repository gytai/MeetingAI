/**
 * 上传队列编排：断点恢复、401 暂停与重登续传、退避重试、通知与重启恢复。
 *
 * 401 暂停时保留本地会议、录音、uploadId 与分片元数据；重新登录成功后先 query 再续传。
 * 失败或未完成的文件不清理。
 */

import { RecordingReader } from '../recording/container'
import { getRecordingKey } from '../recordingKey'
import { listLocalMeetings, listRecordings, saveMeetingMapping, updateRecording, verifyRecordingFiles } from '../localStore'
import { notify } from '../notify'
import { authPauseReason, markAuthExpired } from '../session'
import { createRealTransport } from './realTransport'
import { uploadRecording } from './uploader'
import type { UploadJob, UploadStore, UploadTransport } from './transport'
import type { LocalRecording, UploadQueueSnapshot } from '../../shared/types'

/** 需要继续处理的录音状态。 */
const PENDING_STATES = new Set(['waiting_meeting', 'uploading', 'retry_wait', 'recorded'])

let running = false
let timer: NodeJS.Timeout | null = null
const progress = new Map<string, number>()

function buildJob(recording: LocalRecording): UploadJob {
  const meeting = listLocalMeetings().find((item) => item.localMeetingId === recording.localMeetingId)
  return {
    localRecordingId: recording.localRecordingId,
    localMeetingId: recording.localMeetingId,
    serverMeetingId: recording.serverMeetingId ?? meeting?.serverMeetingId ?? null,
    uploadId: recording.uploadId,
    uploadAttempt: recording.uploadAttempt,
    fileName: recording.fileName,
    contentType: recording.contentType,
    fileSize: recording.fileSize,
    fileSha256: recording.fileSha256,
    chunkSize: recording.chunkSize,
    totalChunks: recording.totalChunks,
    chunkDigests: recording.chunkDigests,
    title: meeting?.title || recording.fileName,
    description: meeting?.description ?? '',
    seriesKey: meeting?.seriesKey ?? '',
    attempts: recording.attempts,
  }
}

function createStore(): UploadStore {
  return {
    getJob(localRecordingId) {
      const recording = listRecordings().find((item) => item.localRecordingId === localRecordingId)
      return recording ? buildJob(recording) : null
    },
    patchJob(localRecordingId, patch) {
      updateRecording(localRecordingId, patch as Partial<LocalRecording>)
    },
    saveMeetingMapping(localMeetingId, serverMeetingId) {
      // 会议侧映射与队列状态由 localStore 原子落盘，录音侧同步补齐真实 meetingId
      saveMeetingMapping(localMeetingId, serverMeetingId)
      for (const recording of listRecordings()) {
        if (recording.localMeetingId === localMeetingId && recording.serverMeetingId === null) {
          updateRecording(recording.localRecordingId, { serverMeetingId })
        }
      }
    },
  }
}

/**
 * 启动时复核本地文件并恢复未同步队列。
 */
export function recoverUploadQueue(): void {
  verifyRecordingFiles()
  void runUploadQueue()
}

/**
 * 登记一条待上传录音并触发队列。
 *
 * @param localRecordingId 本地录音ID
 */
export function enqueueUpload(localRecordingId: string): void {
  const recording = listRecordings().find((item) => item.localRecordingId === localRecordingId)
  if (recording && recording.state !== 'completed') {
    updateRecording(localRecordingId, { state: 'waiting_meeting' })
  }
  void runUploadQueue()
}

/**
 * 运行一次上传队列。
 *
 * @returns 队列快照
 */
export async function runUploadQueue(): Promise<UploadQueueSnapshot> {
  if (running) return uploadQueueSnapshot()
  running = true
  try {
    const reason = authPauseReason()
    if (reason) return uploadQueueSnapshot()

    const transport = createRealTransport()
    const store = createStore()
    const key = getRecordingKey()

    for (const recording of listRecordings()) {
      if (!PENDING_STATES.has(recording.state)) continue
      if (!recording.fileExists) continue
      if (recording.nextRetryAt && Date.parse(recording.nextRetryAt) > Date.now()) continue

      const job = buildJob(recording)
      const reader = new RecordingReader(recording.localPath, key, {
        fileSize: recording.fileSize,
        chunkSize: recording.chunkSize,
        chunkDigests: recording.chunkDigests,
      })

      const outcome = await uploadRecording(job, {
        transport,
        store,
        reader: { readChunk: async (seq: number) => reader.readChunk(seq) },
        onProgress: (uploaded, total) => {
          progress.set(recording.localRecordingId, total ? uploaded / total : 0)
        },
      })

      if (outcome.state === 'completed') {
        progress.delete(recording.localRecordingId)
        notify('upload-completed', `${recording.fileName} 已上传完成`)
      } else if (outcome.state === 'auth_paused') {
        markAuthExpired(outcome.error || '登录已过期，队列已暂停')
        break
      } else if (outcome.state === 'failed') {
        progress.delete(recording.localRecordingId)
        notify('upload-failed', `${recording.fileName} 上传失败：${outcome.error || '未知原因'}`)
      } else if (outcome.state === 'retry_wait') {
        scheduleRetry(outcome.delayMs ?? 5000)
        break
      }
    }
    return uploadQueueSnapshot()
  } finally {
    running = false
  }
}

function scheduleRetry(delayMs: number): void {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    timer = null
    void runUploadQueue()
  }, Math.max(1000, delayMs))
}

/** 上传队列快照。 */
export function uploadQueueSnapshot(): UploadQueueSnapshot {
  const reason = authPauseReason()
  return {
    items: listRecordings()
      .filter((item) => item.state !== 'completed' || progress.has(item.localRecordingId))
      .map((item) => ({
        localRecordingId: item.localRecordingId,
        fileName: item.fileName,
        state: item.state,
        progress: progress.get(item.localRecordingId) ?? (item.state === 'completed' ? 1 : 0),
        attempts: item.attempts,
        nextRetryAt: item.nextRetryAt,
        lastError: item.lastError,
      })),
    paused: Boolean(reason),
    pauseReason: reason,
    running,
  }
}
