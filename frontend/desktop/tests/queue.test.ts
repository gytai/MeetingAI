import { describe, expect, it } from 'vitest'

import {
  backoffMs,
  buildQueue,
  createLocalMeeting,
  hasDueItem,
  isDue,
  nextRetryState,
  pauseQueue,
} from '../src/shared/queue'

describe('createLocalMeeting', () => {
  it('默认生成唯一 localMeetingId 作为建会幂等键', () => {
    const first = createLocalMeeting(' 数据工程部周会 ', ' 说明 ', ' 周会 ')
    const second = createLocalMeeting('数据工程部周会')
    expect(first.localMeetingId).toMatch(/^local_mtg_/)
    expect(first.localMeetingId).not.toBe(second.localMeetingId)
    expect(first.title).toBe('数据工程部周会')
    expect(first.seriesKey).toBe('周会')
    expect(first.serverMeetingId).toBeNull()
    expect(first.syncState).toBe('local_draft')
    expect(first.attempts).toBe(0)
    expect(first.nextRetryAt).toBeNull()
  })

  it('可指定 localMeetingId，失败回退与重试必须复用同一幂等键', () => {
    const draft = createLocalMeeting('周会', '', '', 'local_mtg_fixed')
    expect(draft.localMeetingId).toBe('local_mtg_fixed')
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

  it('从持久化值恢复退避状态', () => {
    const retrying = createLocalMeeting('C')
    retrying.syncState = 'meeting_create_retry'
    retrying.attempts = 3
    retrying.nextRetryAt = '2026-12-22T00:00:10.000Z'
    const queue = buildQueue([retrying])
    expect(queue.items[0].attempts).toBe(3)
    expect(queue.items[0].nextRetryAt).toBe('2026-12-22T00:00:10.000Z')
  })

  it('401 暂停只改状态，不删除任何条目', () => {
    const queue = pauseQueue(buildQueue(meetings), '登录已过期')
    expect(queue.paused).toBe(true)
    expect(queue.pauseReason).toContain('登录已过期')
    expect(queue.items).toHaveLength(1)
    expect(queue.items[0].state).toBe('auth_paused')
  })

  it('保存映射后该条不再入队', () => {
    const mapped = createLocalMeeting('D')
    mapped.serverMeetingId = 200
    expect(buildQueue([mapped]).items).toHaveLength(0)
  })

  it('退避状态按尝试次数指数增长并封顶', () => {
    const now = Date.parse('2026-12-22T00:00:00Z')
    expect(nextRetryState(1, now)).toEqual({
      attempts: 1,
      nextRetryAt: new Date(now + backoffMs(1)).toISOString(),
    })
    expect(nextRetryState(30, now).nextRetryAt).toBe(new Date(now + backoffMs(30)).toISOString())
  })
})

describe('backoffMs / isDue / hasDueItem', () => {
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

  it('队列中存在到期条目时才调度', () => {
    const now = Date.parse('2026-12-22T00:00:00Z')
    const queue = {
      items: [
        {
          localMeetingId: 'local_mtg_1',
          state: 'meeting_create_retry' as const,
          attempts: 1,
          nextRetryAt: new Date(now + 5000).toISOString(),
          lastError: '',
        },
      ],
      paused: false,
      pauseReason: '',
    }
    expect(hasDueItem(queue, now)).toBe(false)
    expect(hasDueItem(queue, now + 6000)).toBe(true)
    expect(hasDueItem({ items: [], paused: false, pauseReason: '' }, now)).toBe(false)
  })
})
