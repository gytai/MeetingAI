/**
 * 本地数据存储：离线会议草稿与同步队列元数据。
 *
 * 存储在 userData/local-store.json，不含 token、密码或音频内容。
 * 401、失败、未完成的数据继续受保护，不自动清理。
 */

import { app } from 'electron'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

import { buildQueue, emptyQueue, markMapped, markRetry, pauseQueue, resumeQueue } from '../shared/queue'
import type { LocalMeeting, QueueSnapshot } from '../shared/types'

interface LocalStoreData {
  meetings: LocalMeeting[]
}

let cached: LocalStoreData | null = null

function storePath(): string {
  return join(app.getPath('userData'), 'local-store.json')
}

function load(): LocalStoreData {
  if (cached) return cached
  const path = storePath()
  let parsed: unknown = null
  if (existsSync(path)) {
    try {
      parsed = JSON.parse(readFileSync(path, 'utf-8'))
    } catch {
      parsed = null
    }
  }
  const meetings =
    typeof parsed === 'object' && parsed !== null && Array.isArray((parsed as LocalStoreData).meetings)
      ? (parsed as LocalStoreData).meetings
      : []
  cached = { meetings }
  return cached
}

function persist(data: LocalStoreData): void {
  const path = storePath()
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, JSON.stringify(data, null, 2), 'utf-8')
  cached = data
}

/** 本地会议列表。 */
export function listLocalMeetings(): LocalMeeting[] {
  return load().meetings
}

/**
 * 新增本地会议草稿。
 *
 * @param meeting 草稿
 * @returns 落盘后的列表
 */
export function addLocalMeeting(meeting: LocalMeeting): LocalMeeting[] {
  const data = load()
  const next = { meetings: [...data.meetings, meeting] }
  persist(next)
  return next.meetings
}

/**
 * 更新本地会议（保存映射或失败原因）。
 *
 * @param localMeetingId 本地会议ID
 * @param patch 待更新字段
 * @returns 更新后的会议；不存在时返回 null
 */
export function updateLocalMeeting(
  localMeetingId: string,
  patch: Partial<LocalMeeting>,
): LocalMeeting | null {
  const data = load()
  let updated: LocalMeeting | null = null
  const meetings = data.meetings.map((meeting) => {
    if (meeting.localMeetingId !== localMeetingId) return meeting
    updated = { ...meeting, ...patch }
    return updated
  })
  persist({ meetings })
  return updated
}

/** 同步队列快照。 */
export function queueSnapshot(): QueueSnapshot {
  const meetings = load().meetings
  return meetings.length ? buildQueue(meetings) : emptyQueue()
}

/**
 * 401 暂停队列：保留全部本地数据。
 *
 * @param reason 暂停原因
 * @returns 队列快照
 */
export function pauseLocalQueue(reason: string): QueueSnapshot {
  return pauseQueue(queueSnapshot(), reason)
}

/**
 * 重新登录成功后恢复队列。
 *
 * @returns 队列快照
 */
export function resumeLocalQueue(): QueueSnapshot {
  return resumeQueue(queueSnapshot())
}

/**
 * 记录建会失败并计算退避。
 *
 * @param localMeetingId 本地会议ID
 * @param error 失败原因
 * @returns 队列快照
 */
export function markLocalRetry(localMeetingId: string, error: string): QueueSnapshot {
  updateLocalMeeting(localMeetingId, { syncState: 'meeting_create_retry', lastError: error })
  return markRetry(queueSnapshot(), localMeetingId, error)
}

/**
 * 保存 localMeetingId -> serverMeetingId 映射。
 *
 * @param localMeetingId 本地会议ID
 * @param serverMeetingId 真实会议ID
 * @returns 队列快照
 */
export function saveMeetingMapping(localMeetingId: string, serverMeetingId: number): QueueSnapshot {
  updateLocalMeeting(localMeetingId, {
    serverMeetingId,
    syncState: 'mapping_saved',
    lastError: '',
  })
  return markMapped(queueSnapshot(), localMeetingId)
}
