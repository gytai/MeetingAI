import { describe, expect, it } from 'vitest'

import { feishuStatus, isPushDisabled, wecomStatus, WECOM_UNSUPPORTED } from '../src/shared/push'

describe('feishuStatus', () => {
  it('按纪要 pushStatus 映射状态', () => {
    expect(feishuStatus({ pushStatus: '1', pushTime: '2026-12-22T01:00:00Z' }).state).toBe('pushed')
    expect(feishuStatus({ pushStatus: '2' }).state).toBe('failed')
    expect(feishuStatus({ pushStatus: '0' }).state).toBe('pending')
    expect(feishuStatus(null).state).toBe('unknown')
  })

  it('保留推送时间与文档链接', () => {
    const status = feishuStatus({ pushStatus: '1', pushTime: '2026-12-22T01:00:00Z', feishuDocUrl: 'https://doc' })
    expect(status.pushedAt).toBe('2026-12-22T01:00:00Z')
    expect(status.url).toBe('https://doc')
  })
})

describe('wecomStatus', () => {
  it('未推送过时为 pending，并显式标注能力边界', () => {
    const status = wecomStatus(null)
    expect(status.state).toBe('pending')
    expect(status.unsupported).toEqual(WECOM_UNSUPPORTED)
    expect(status.unsupported.join('')).toContain('不支持企微侧待办状态回写')
  })

  it('回执失败时给出可重试提示', () => {
    const status = wecomStatus({ wecom: { ok: false, message: '连接超时' } })
    expect(status.state).toBe('failed')
    expect(status.message).toContain('连接超时')
  })

  it('回执成功时区分演示模式', () => {
    expect(wecomStatus({ wecom: { ok: true, mode: 'mock' } }).message).toContain('演示模式')
    expect(wecomStatus({ wecom: { ok: true, mode: 'real' } }).state).toBe('pushed')
  })
})

describe('isPushDisabled', () => {
  it('通道关闭时回执 mode 为 disabled', () => {
    expect(isPushDisabled({ mode: 'disabled' })).toBe(true)
    expect(isPushDisabled({ mode: 'real' })).toBe(false)
    expect(isPushDisabled(null)).toBe(false)
  })
})
