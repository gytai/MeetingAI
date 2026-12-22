/**
 * 同步队列状态机（纯函数，便于单测）。
 *
 * 覆盖离线建会的幂等同步：本地草稿 → 幂等建会 → 保存真实 meetingId 映射。
 * 退避状态（attempts / nextRetryAt）持久化在 LocalMeeting 上，重启后从持久化值恢复；
 * 401 暂停时保留全部本地数据，不删除会议、录音、uploadId 或分片元数据。
 */

import { newLocalMeetingId } from './createMeeting'
import type { LocalMeeting, QueueItem, QueueSnapshot } from './types'

/** 退避基数（毫秒），指数退避上限 5 分钟。 */
const BACKOFF_BASE_MS = 2000
const BACKOFF_MAX_MS = 5 * 60 * 1000

/**
 * 新建本地会议草稿（离线可用）。
 *
 * @param title 会议主题
 * @param description 会议说明
 * @param seriesKey 会议系列键
 * @param localMeetingId 指定幂等键；不传时生成新键
 * @param plannedStartTime 计划开始时间（ISO）；随草稿持久化，恢复同步时带回
 * @returns 本地草稿
 */
export function createLocalMeeting(
  title: string,
  description = '',
  seriesKey = '',
  localMeetingId?: string,
  plannedStartTime?: string | null,
): LocalMeeting {
  return {
    localMeetingId: localMeetingId || newLocalMeetingId(),
    serverMeetingId: null,
    title: title.trim(),
    description: description.trim(),
    seriesKey: seriesKey.trim(),
    plannedStartTime: plannedStartTime ?? null,
    createdAt: new Date().toISOString(),
    syncState: 'local_draft',
    lastError: '',
    attempts: 0,
    nextRetryAt: null,
  }
}

/** 空队列快照。 */
export function emptyQueue(): QueueSnapshot {
  return { items: [], paused: false, pauseReason: '' }
}

/**
 * 由本地会议列表重建队列快照，并从持久化值恢复退避状态。
 *
 * 已保存真实 meetingId 的会议不再入队。
 *
 * @param meetings 本地会议列表
 * @returns 队列快照
 */
export function buildQueue(meetings: LocalMeeting[]): QueueSnapshot {
  const items: QueueItem[] = meetings
    .filter((meeting) => meeting.serverMeetingId === null)
    .map((meeting) => ({
      localMeetingId: meeting.localMeetingId,
      state: meeting.syncState,
      attempts: meeting.attempts ?? 0,
      nextRetryAt: meeting.nextRetryAt ?? null,
      lastError: meeting.lastError,
    }))
  return { items, paused: false, pauseReason: '' }
}

/**
 * 401 暂停队列：只改状态，不删除任何本地数据。
 *
 * @param queue 队列快照
 * @param reason 暂停原因
 * @returns 新快照
 */
export function pauseQueue(queue: QueueSnapshot, reason: string): QueueSnapshot {
  return {
    items: queue.items.map((item) => ({ ...item, state: 'auth_paused' })),
    paused: true,
    pauseReason: reason,
  }
}

/**
 * 计算下一次退避状态（由调用方持久化到 LocalMeeting）。
 *
 * @param attempts 已尝试次数（本次失败后）
 * @param now 当前时间戳（毫秒）
 * @returns 新的尝试次数与下次重试时间
 */
export function nextRetryState(attempts: number, now = Date.now()): { attempts: number; nextRetryAt: string } {
  return {
    attempts,
    nextRetryAt: new Date(now + backoffMs(attempts)).toISOString(),
  }
}

/**
 * 指数退避时长。
 *
 * @param attempts 已尝试次数
 * @returns 毫秒数
 */
export function backoffMs(attempts: number): number {
  return Math.min(BACKOFF_BASE_MS * 2 ** Math.max(0, attempts - 1), BACKOFF_MAX_MS)
}

/**
 * 判断某条是否已到重试时间。
 *
 * @param item 队列条目
 * @param now 当前时间戳（毫秒）
 * @returns 是否可重试
 */
export function isDue(item: QueueItem, now = Date.now()): boolean {
  if (!item.nextRetryAt) return true
  const due = Date.parse(item.nextRetryAt)
  return Number.isNaN(due) || due <= now
}

/**
 * 判断队列中是否存在到期条目。
 *
 * @param queue 队列快照
 * @param now 当前时间戳（毫秒）
 * @returns 是否有可重试条目
 */
export function hasDueItem(queue: QueueSnapshot, now = Date.now()): boolean {
  return queue.items.some((item) => isDue(item, now))
}
