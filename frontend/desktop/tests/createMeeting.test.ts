import { describe, expect, it } from 'vitest'

import { newLocalMeetingId, shouldFallbackToDraft, withIdempotencyKey } from '../src/shared/createMeeting'
import { createLocalMeeting } from '../src/shared/queue'

describe('newLocalMeetingId', () => {
  it('生成唯一幂等键', () => {
    const a = newLocalMeetingId()
    const b = newLocalMeetingId()
    expect(a).toMatch(/^local_mtg_/)
    expect(a).not.toBe(b)
  })
})

describe('withIdempotencyKey', () => {
  it('在线请求必须带 X-Idempotency-Key 对应的 localMeetingId', () => {
    const keyed = withIdempotencyKey({ title: '周会', seriesKey: '周会' }, 'local_mtg_fixed')
    expect(keyed.idempotencyKey).toBe('local_mtg_fixed')
    expect(keyed.title).toBe('周会')
  })

  it('失败回退草稿与在线请求复用同一键', () => {
    const localMeetingId = newLocalMeetingId()
    const keyed = withIdempotencyKey({ title: '周会' }, localMeetingId)
    const draft = createLocalMeeting('周会', '', '', keyed.idempotencyKey)
    expect(draft.localMeetingId).toBe(localMeetingId)
  })
})

describe('shouldFallbackToDraft', () => {
  it('网络/超时/服务端/证书与限流回退草稿', () => {
    expect(shouldFallbackToDraft('network', null)).toBe(true)
    expect(shouldFallbackToDraft('timeout', 408)).toBe(true)
    expect(shouldFallbackToDraft('server', 500)).toBe(true)
    expect(shouldFallbackToDraft('certificate', null)).toBe(true)
    expect(shouldFallbackToDraft('server', 429)).toBe(true)
  })

  it('401 与可操作原因不回退草稿', () => {
    expect(shouldFallbackToDraft('auth', 401)).toBe(false)
    expect(shouldFallbackToDraft('forbidden', 403)).toBe(false)
    expect(shouldFallbackToDraft('client', 413)).toBe(false)
    expect(shouldFallbackToDraft('version', 200)).toBe(false)
    expect(shouldFallbackToDraft('expired', 410)).toBe(false)
  })
})
