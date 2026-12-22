import { describe, expect, it } from 'vitest'

import {
  backoffMs,
  buildQueue,
  createLocalMeeting,
  isDue,
  markMapped,
  markRetry,
  pauseQueue,
  resumeQueue,
} from '../src/shared/queue'

describe('createLocalMeeting', () => {
  it('生成唯一 localMeetingId 作为建会幂等键', () => {
    const first = createLocalMeeting(' 数据工程部周会 ', ' 说明 ', ' 周会 ')
    const second = createLocalMeeting('数据工程部周会')
    expect(first.localMeetingId).toMatch(/^local_mtg_/)
    expect(first.localMeetingId).not.toBe(second.localMeetingId)
    expect(first.title).toBe('数据工程部周会')
    expect(first.seriesKey).toBe('周会')
    expect(first.serverMeetingId).toBeNull()
    expect(first.syncState).toBe('local_draft')
  })
})

describe('队列状态机', () => {
  const meetings = [createLocalMeeting('A'), createLocalMeeting('B')]
  meetings[1].serverMeetingId = 100

  it('只把未映射的会议入队', () => {
    const queue = buildQueue(meetings)
    expect(queue.items).toHaveLength(1)
    expect(queue.items[0].localMeetingId).toBe(meetings[0].localMeetingId)
    expect(queue.paused).toBe(false)
  })

  it('401 暂停只改状态，不删除任何条目', () => {
    const queue = pauseQueue(buildQueue(meetings), '登录已过期')
    expect(queue.paused).toBe(true)
    expect(queue.pauseReason).toContain('登录已过期')
    expect(queue.items).toHaveLength(1)
    expect(queue.items[0].state).toBe('auth_paused')
  })

  it('重新登录后恢复为 waiting_meeting 并清空重试时间', () => {
    const paused = pauseQueue(buildQueue(meetings), '登录已过期')
    const resumed = resumeQueue(paused)
    expect(resumed.paused).toBe(false)
    expect(resumed.items[0].state).toBe('waiting_meeting')
    expect(resumed.items[0].nextRetryAt).toBeNull()
  })

  it('建会失败进入退避重试并保留条目', () => {
    const now = Date.parse('2026-12-22T00:00:00Z')
    const queue = markRetry(buildQueue(meetings), meetings[0].localMeetingId, '连接失败', now)
    expect(queue.items[0].state).toBe('meeting_create_retry')
    expect(queue.items[0].attempts).toBe(1)
    expect(queue.items[0].lastError).toBe('连接失败')
    expect(queue.items[0].nextRetryAt).toBe(new Date(now + backoffMs(1)).toISOString())
  })

  it('保存映射后该条出队', () => {
    const queue = markMapped(buildQueue(meetings), meetings[0].localMeetingId)
    expect(queue.items).toHaveLength(0)
  })
})

describe('backoffMs / isDue', () => {
  it('指数退避并封顶 5 分钟', () => {
    expect(backoffMs(1)).toBe(2000)
    expect(backoffMs(2)).toBe(4000)
    expect(backoffMs(3)).toBe(8000)
    expect(backoffMs(20)).toBe(5 * 60 * 1000)
  })

  it('未到重试时间不可重试', () => {
    const now = Date.parse('2026-12-22T00:00:00Z')
    const item = {
      localMeetingId: 'local_mtg_1',
      state: 'meeting_create_retry' as const,
      attempts: 1,
      nextRetryAt: new Date(now + 5000).toISOString(),
      lastError: '',
    }
    expect(isDue(item, now)).toBe(false)
    expect(isDue(item, now + 6000)).toBe(true)
    expect(isDue({ ...item, nextRetryAt: null }, now)).toBe(true)
  })
})
