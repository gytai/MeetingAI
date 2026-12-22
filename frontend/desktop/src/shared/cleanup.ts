/**
 * 本地缓存策略（纯函数，便于单测）。
 *
 * 协议第 8 节：上传成功且转写状态可追踪后，本地原件保留 7 天再清理；
 * 建会失败、响应丢失、登录过期、分片失败、未完成和取消未确认的数据继续受保护，不自动清理。
 */

import { LOCAL_RETENTION_DAYS } from './settings'

/** 录音本地状态。 */
export type RecordingState =
  | 'recording'
  | 'recorded'
  | 'waiting_meeting'
  | 'uploading'
  | 'retry_wait'
  | 'auth_paused'
  | 'completed'
  | 'failed'
  | 'aborting'
  | 'aborted'
  | 'protected'
  /** 本地副本已按保留期清理，元数据保留用于展示 */
  | 'cleaned'

export interface CleanableRecording {
  localRecordingId: string
  state: RecordingState
  /** 上传完成时间（ISO），未完成时为 null */
  uploadedAt: string | null
  fileSize: number
  /** 本地文件是否仍存在 */
  fileExists: boolean
}

export interface CleanupPlan {
  /** 可清理的 localRecordingId */
  clean: string[]
  /** 继续保护的 localRecordingId */
  keep: string[]
}

/**
 * 判断某条录音是否可清理。
 *
 * 只有「上传完成」且「已过保留期」的本地副本可清理；其余一律保护。
 *
 * @param recording 录音元数据
 * @param now 当前时间戳（毫秒）
 * @param retentionDays 保留天数
 * @returns 是否可清理
 */
export function isCleanable(
  recording: CleanableRecording,
  now = Date.now(),
  retentionDays = LOCAL_RETENTION_DAYS,
): boolean {
  if (recording.state !== 'completed') return false
  if (!recording.fileExists) return false
  if (!recording.uploadedAt) return false
  const uploaded = Date.parse(recording.uploadedAt)
  if (Number.isNaN(uploaded)) return false
  return now - uploaded >= retentionDays * 24 * 60 * 60 * 1000
}

/**
 * 生成清理计划。
 *
 * @param recordings 录音元数据列表
 * @param now 当前时间戳（毫秒）
 * @param retentionDays 保留天数
 * @returns 清理计划
 */
export function planCleanup(
  recordings: CleanableRecording[],
  now = Date.now(),
  retentionDays = LOCAL_RETENTION_DAYS,
): CleanupPlan {
  const clean: string[] = []
  const keep: string[] = []
  for (const recording of recordings) {
    if (isCleanable(recording, now, retentionDays)) clean.push(recording.localRecordingId)
    else keep.push(recording.localRecordingId)
  }
  return { clean, keep }
}

export interface CacheSummary {
  /** 本地占用字节数 */
  totalBytes: number
  /** 本地录音条数 */
  count: number
  /** 未同步（受保护）条数 */
  protectedCount: number
  /** 未同步占用字节数 */
  protectedBytes: number
  /** 已完成且仍在保留期内的条数 */
  retainedCount: number
  /** 已完成且仍在保留期内的字节数 */
  retainedBytes: number
}

/**
 * 汇总本地缓存占用，用于设置页展示。
 *
 * @param recordings 录音元数据列表
 * @returns 汇总
 */
export function summarizeCache(recordings: CleanableRecording[]): CacheSummary {
  const summary: CacheSummary = {
    totalBytes: 0,
    count: 0,
    protectedCount: 0,
    protectedBytes: 0,
    retainedCount: 0,
    retainedBytes: 0,
  }
  for (const recording of recordings) {
    if (!recording.fileExists) continue
    summary.count += 1
    summary.totalBytes += recording.fileSize
    if (recording.state === 'completed') {
      summary.retainedCount += 1
      summary.retainedBytes += recording.fileSize
    } else {
      summary.protectedCount += 1
      summary.protectedBytes += recording.fileSize
    }
  }
  return summary
}

/**
 * 格式化字节数用于界面展示。
 *
 * @param bytes 字节数
 * @returns 可读文本
 */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`
}
