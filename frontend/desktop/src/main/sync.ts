/**
 * 离线建会同步：先幂等建会，再原子保存映射。
 *
 * 协议 6.2：使用同一个幂等键重试，不换新键；响应丢失时先按幂等键反查。
 * 401 时暂停队列并保留全部本地数据。
 */

import { createMeeting, findMeetingByIdempotencyKey } from './meetingApi'
import { listLocalMeetings, markLocalRetry, queueSnapshot, saveMeetingMapping, updateLocalMeeting } from './localStore'
import { authPauseReason } from './session'
import { isDue } from '../shared/queue'
import type { LocalMeeting, QueueSnapshot } from '../shared/types'

let running = false

/**
 * 同步一次队列。
 *
 * @returns 同步后的队列快照
 */
export async function syncQueue(): Promise<QueueSnapshot> {
  if (running) return queueSnapshot()
  if (authPauseReason()) return queueSnapshot()
  running = true
  try {
    const snapshot = queueSnapshot()
    for (const item of snapshot.items) {
      if (!isDue(item)) continue
      const meeting = listLocalMeetings().find((row) => row.localMeetingId === item.localMeetingId)
      if (!meeting || meeting.serverMeetingId !== null) continue
      await syncOne(meeting)
      if (authPauseReason()) break
    }
    return queueSnapshot()
  } finally {
    running = false
  }
}

/**
 * 同步单条本地会议。
 *
 * @param meeting 本地会议
 */
async function syncOne(meeting: LocalMeeting): Promise<void> {
  updateLocalMeeting(meeting.localMeetingId, { syncState: 'waiting_meeting', lastError: '' })

  // 先按幂等键反查，避免响应丢失后重复建会
  const existing = await findMeetingByIdempotencyKey(meeting.localMeetingId)
  if (existing.ok) {
    const found = existing.data?.data?.meetingId
    if (typeof found === 'number') {
      saveMeetingMapping(meeting.localMeetingId, found)
      return
    }
  } else if (existing.kind === 'auth') {
    return
  }

  const created = await createMeeting({
    title: meeting.title,
    description: meeting.description,
    seriesKey: meeting.seriesKey,
    // 离线草稿持久化的计划开始时间随同步建会带回，保证会前 10 分钟提醒可达
    plannedStartTime: meeting.plannedStartTime ?? null,
    idempotencyKey: meeting.localMeetingId,
  })
  if (!created.ok) {
    if (created.kind !== 'auth') {
      markLocalRetry(meeting.localMeetingId, created.message)
    }
    return
  }
  const meetingId = created.data?.data?.meetingId ?? created.data?.meetingId
  if (typeof meetingId !== 'number') {
    markLocalRetry(meeting.localMeetingId, '建会响应缺少 meetingId，下次将按同一幂等键反查确认')
    return
  }
  saveMeetingMapping(meeting.localMeetingId, meetingId)
}
