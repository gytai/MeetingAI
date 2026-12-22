/**
 * 同步队列状态机（纯函数，便于单测）。
 *
 * M2 只覆盖离线建会的幂等同步：本地草稿 → 幂等建会 → 保存真实 meetingId 映射。
 * 录音与分片上传属 M3；401 暂停时保留全部本地数据，不删除会议、录音、uploadId 或分片元数据。
 */

import type { LocalMeeting, QueueItem, QueueSnapshot } from './types'

/** 退避基数（毫秒），指数退避上限 5 分钟。 */
const BACKOFF_BASE_MS = 2000
const BACKOFF_MAX_MS = 5 * 60 * 1000

/** 生成随机 localMeetingId，作为建会幂等键。 */
export function newLocalMeetingId(): string {
  const random = Math.random().toString(36).slice(2, 10)
  return `local_mtg_${Date.now().toString(36)}${random}`
}

/**
 * 新建本地会议草稿（离线可用）。
 *
 * @param title 会议主题
 * @param description 会议说明
 * @param seriesKey 会议系列键
 * @returns 本地草稿
 */
export function createLocalMeeting(title: string, description = '', seriesKey = ''): LocalMeeting {
  return {
    localMeetingId: newLocalMeetingId(),
    serverMeetingId: null,
    title: title.trim(),
    description: description.trim(),
    seriesKey: seriesKey.trim(),
    createdAt: new Date().toISOString(),
    syncState: 'local_draft',
    lastError: '',
  }
}

/** 空队列快照。 */
export function emptyQueue(): QueueSnapshot {
  return { items: [], paused: false, pauseReason: '' }
}

/**
 * 由本地会议列表重建队列快照。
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
      attempts: 0,
      nextRetryAt: null,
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
 * 重新登录成功后恢复队列：回到 waiting_meeting，由调用方先 query 再续传。
 *
 * @param queue 队列快照
 * @returns 新快照
 */
export function resumeQueue(queue: QueueSnapshot): QueueSnapshot {
  return {
    items: queue.items.map((item) =>
      item.state === 'auth_paused' ? { ...item, state: 'waiting_meeting', nextRetryAt: null } : item,
    ),
    paused: false,
    pauseReason: '',
  }
}

/**
 * 标记某条建会失败并计算下次退避重试时间。
 *
 * @param queue 队列快照
 * @param localMeetingId 本地会议ID
 * @param error 失败原因
 * @param now 当前时间戳（毫秒）
 * @returns 新快照
 */
export function markRetry(queue: QueueSnapshot, localMeetingId: string, error: string, now = Date.now()): QueueSnapshot {
  return {
    ...queue,
    items: queue.items.map((item) => {
      if (item.localMeetingId !== localMeetingId) return item
      const attempts = item.attempts + 1
      return {
        ...item,
        state: 'meeting_create_retry',
        attempts,
        lastError: error,
        nextRetryAt: new Date(now + backoffMs(attempts)).toISOString(),
      }
    }),
  }
}

/**
 * 标记某条建会成功并保存映射。
 *
 * @param queue 队列快照
 * @param localMeetingId 本地会议ID
 * @returns 新快照
 */
export function markMapped(queue: QueueSnapshot, localMeetingId: string): QueueSnapshot {
  return {
    ...queue,
    items: queue.items.filter((item) => item.localMeetingId !== localMeetingId),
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
