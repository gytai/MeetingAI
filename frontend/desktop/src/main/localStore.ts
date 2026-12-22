/**
 * 本地数据存储：离线会议草稿、录音元数据与同步队列。
 *
 * 存储在 userData/local-store.json（原子写入 + safeStorage 加密），不含 token、密码或音频内容。
 * 401、失败、未完成的数据继续受保护，不自动清理。
 */

import { app, safeStorage } from 'electron'
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

import { decodeStore, encodeStore, isDegradedStore, type SecureCodec } from './localStoreCodec'
import { buildQueue, emptyQueue, nextRetryState, pauseQueue } from '../shared/queue'
import type { LocalMeeting, LocalRecording, QueueSnapshot, ReminderCache } from '../shared/types'

interface LocalStoreData {
  meetings: LocalMeeting[]
  recordings: LocalRecording[]
  /** 服务端提醒数据的本地副本，断网时兜底触发提醒 */
  reminders: ReminderCache | null
}

let cached: LocalStoreData | null = null

function storePath(): string {
  return join(app.getPath('userData'), 'local-store.json')
}

function codec(): SecureCodec {
  const available = safeStorage.isEncryptionAvailable()
  return {
    available,
    encrypt: (plain) => safeStorage.encryptString(plain).toString('base64'),
    decrypt: (cipher) => safeStorage.decryptString(Buffer.from(cipher, 'base64')),
  }
}

function load(): LocalStoreData {
  if (cached) return cached
  const path = storePath()
  const parsed: unknown = existsSync(path) ? decodeStore(readFileSync(path, 'utf-8'), codec()) : null
  const raw = (typeof parsed === 'object' && parsed !== null ? parsed : {}) as Partial<LocalStoreData>
  cached = {
    meetings: Array.isArray(raw.meetings) ? raw.meetings : [],
    recordings: Array.isArray(raw.recordings) ? raw.recordings : [],
    reminders: raw.reminders && typeof raw.reminders === 'object' ? (raw.reminders as ReminderCache) : null,
  }
  return cached
}

function persist(data: LocalStoreData): void {
  const path = storePath()
  mkdirSync(dirname(path), { recursive: true })
  // 原子写入：先写临时文件再重命名，避免断电或崩溃留下半截 JSON
  const tmp = `${path}.tmp`
  writeFileSync(tmp, encodeStore(data, codec()), 'utf-8')
  renameSync(tmp, path)
  cached = data
}

/** 本地存储是否降级为明文（系统凭据库不可用）。 */
export function isLocalStoreDegraded(): boolean {
  const path = storePath()
  if (!existsSync(path)) return !safeStorage.isEncryptionAvailable()
  return isDegradedStore(readFileSync(path, 'utf-8'))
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
  const next = { ...data, meetings: [...data.meetings, meeting] }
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
export function updateLocalMeeting(localMeetingId: string, patch: Partial<LocalMeeting>): LocalMeeting | null {
  const data = load()
  let updated: LocalMeeting | null = null
  const meetings = data.meetings.map((meeting) => {
    if (meeting.localMeetingId !== localMeetingId) return meeting
    updated = { ...meeting, ...patch }
    return updated
  })
  persist({ ...data, meetings })
  return updated
}

/** 本地录音列表。 */
export function listRecordings(): LocalRecording[] {
  return load().recordings
}

/**
 * 读取单条录音元数据。
 *
 * @param localRecordingId 本地录音ID
 * @returns 元数据或 null
 */
export function getRecording(localRecordingId: string): LocalRecording | null {
  return load().recordings.find((item) => item.localRecordingId === localRecordingId) ?? null
}

/**
 * 新增录音元数据。
 *
 * @param recording 录音元数据
 */
export function addRecording(recording: LocalRecording): void {
  const data = load()
  persist({ ...data, recordings: [...data.recordings, recording] })
}

/**
 * 更新录音元数据。
 *
 * @param localRecordingId 本地录音ID
 * @param patch 待更新字段
 * @returns 更新后的元数据；不存在时返回 null
 */
export function updateRecording(localRecordingId: string, patch: Partial<LocalRecording>): LocalRecording | null {
  const data = load()
  let updated: LocalRecording | null = null
  const recordings = data.recordings.map((item) => {
    if (item.localRecordingId !== localRecordingId) return item
    updated = { ...item, ...patch }
    return updated
  })
  persist({ ...data, recordings })
  return updated
}

/**
 * 删除录音元数据（仅在本地文件已清理后调用）。
 *
 * @param localRecordingId 本地录音ID
 */
export function removeRecording(localRecordingId: string): void {
  const data = load()
  persist({ ...data, recordings: data.recordings.filter((item) => item.localRecordingId !== localRecordingId) })
}

/**
 * 启动时复核本地文件是否存在，缺失的录音标记为受保护，不再尝试上传。
 *
 * @returns 复核后的录音列表
 */
export function verifyRecordingFiles(): LocalRecording[] {
  const data = load()
  let changed = false
  const recordings = data.recordings.map((item) => {
    const exists = existsSync(item.localPath)
    if (exists === item.fileExists) return item
    changed = true
    // 文件缺失时保留元数据并标记受保护，不删除任何记录
    return { ...item, fileExists: exists, state: exists ? item.state : ('protected' as const) }
  })
  if (changed) persist({ ...data, recordings })
  return recordings
}

/** 读取提醒缓存。 */
export function getReminderCache(): ReminderCache | null {
  return load().reminders
}

/**
 * 保存提醒缓存（服务端数据的本地副本）。
 *
 * @param cache 提醒缓存
 */
export function saveReminderCache(cache: ReminderCache): void {
  const data = load()
  persist({ ...data, reminders: cache })
}

/** 同步队列快照（会议维度）。 */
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
 * 记录建会失败并持久化退避状态（attempts / nextRetryAt）。
 *
 * @param localMeetingId 本地会议ID
 * @param error 失败原因
 * @returns 队列快照
 */
export function markLocalRetry(localMeetingId: string, error: string): QueueSnapshot {
  const meeting = load().meetings.find((item) => item.localMeetingId === localMeetingId)
  const next = nextRetryState((meeting?.attempts ?? 0) + 1)
  updateLocalMeeting(localMeetingId, {
    syncState: 'meeting_create_retry',
    lastError: error,
    attempts: next.attempts,
    nextRetryAt: next.nextRetryAt,
  })
  return queueSnapshot()
}

/**
 * 保存 localMeetingId -> serverMeetingId 映射。
 *
 * @param localMeetingId 本地会议ID
 * @param serverMeetingId 真实会议ID
 * @returns 队列快照
 */
export function saveMeetingMapping(localMeetingId: string, serverMeetingId: number): QueueSnapshot {
  updateLocalMeeting(localMeetingId, { serverMeetingId, syncState: 'mapping_saved', lastError: '' })
  return queueSnapshot()
}
