/**
 * 本地缓存策略执行：服务端永久保存，本地副本上传成功后保留 7 天自动清理。
 *
 * 失败、未完成、取消未确认与登录过期暂停的数据一律不清理。
 */

import { unlinkSync } from 'node:fs'

import { listRecordings, updateRecording } from './localStore'
import { planCleanup, summarizeCache, type CleanableRecording } from '../shared/cleanup'
import { LOCAL_RETENTION_DAYS } from '../shared/settings'
import type { CacheStatus } from '../shared/types'

function toCleanable(): CleanableRecording[] {
  return listRecordings().map((item) => ({
    localRecordingId: item.localRecordingId,
    state: item.state,
    uploadedAt: item.uploadedAt,
    fileSize: item.fileSize,
    fileExists: item.fileExists,
  }))
}

/**
 * 本地缓存占用与可清理项。
 *
 * @returns 缓存状态
 */
export function cacheStatus(): CacheStatus {
  const recordings = toCleanable()
  const summary = summarizeCache(recordings)
  const plan = planCleanup(recordings)
  return {
    ...summary,
    retentionDays: LOCAL_RETENTION_DAYS,
    cleanableIds: plan.clean,
  }
}

/**
 * 执行清理：只删除已上传完成且超过保留期的本地副本。
 *
 * @returns 清理结果
 */
export function runCleanup(): { cleaned: string[]; kept: string[] } {
  const recordings = toCleanable()
  const plan = planCleanup(recordings)
  const cleaned: string[] = []
  for (const localRecordingId of plan.clean) {
    const target = listRecordings().find((item) => item.localRecordingId === localRecordingId)
    if (!target) continue
    try {
      unlinkSync(target.localPath)
    } catch {
      // 文件已不存在时仍标记为已清理
    }
    // 只删录音数据，保留元数据用于缓存占用与清理状态展示
    updateRecording(localRecordingId, { state: 'cleaned', fileExists: false })
    cleaned.push(localRecordingId)
  }
  return { cleaned, kept: plan.keep }
}

/** 每日清理一次已过保留期的本地副本。 */
const CLEANUP_INTERVAL_MS = 24 * 60 * 60 * 1000
let timer: NodeJS.Timeout | null = null

/** 启动定时清理。 */
export function startCleanupScheduler(): void {
  if (timer) return
  timer = setInterval(() => {
    runCleanup()
  }, CLEANUP_INTERVAL_MS)
}

/** 停止定时清理。 */
export function stopCleanupScheduler(): void {
  if (!timer) return
  clearInterval(timer)
  timer = null
}
