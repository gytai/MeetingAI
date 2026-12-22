import { describe, expect, it } from 'vitest'

import { shouldRunSync } from '../src/shared/syncPolicy'
import { isNoticeKind, NOTICE_KINDS } from '../src/shared/notice'
import { createMeetingRoute } from '../src/shared/createMeeting'
import { routes } from '../src/renderer/src/routes'

describe('shouldRunSync', () => {
  it('在线、未暂停且有到期条目才同步', () => {
    expect(shouldRunSync({ online: true, pauseReason: '', hasDue: true })).toBe(true)
    expect(shouldRunSync({ online: false, pauseReason: '', hasDue: true })).toBe(false)
    expect(shouldRunSync({ online: true, pauseReason: '登录已过期', hasDue: true })).toBe(false)
    expect(shouldRunSync({ online: true, pauseReason: '', hasDue: false })).toBe(false)
  })
})

describe('isNoticeKind', () => {
  it('只允许白名单类型', () => {
    for (const kind of NOTICE_KINDS) expect(isNoticeKind(kind)).toBe(true)
    expect(isNoticeKind('unknown-kind')).toBe(false)
    expect(isNoticeKind('')).toBe(false)
  })
})

describe('createMeetingRoute', () => {
  it('离线草稿进本机会议页，在线建会进服务端详情页', () => {
    expect(createMeetingRoute({ local: true, localMeetingId: 'local_mtg_1' })).toBe('/local/local_mtg_1')
    expect(createMeetingRoute({ local: false, localMeetingId: 'local_mtg_1', meetingId: 42 })).toBe('/meeting/42')
  })
})

describe('路由注册', () => {
  it('包含本机会议详情入口，离线录音可达', () => {
    const paths = routes.map((route) => route.path)
    expect(paths).toContain('/local/:localMeetingId')
    expect(paths).toContain('/meeting/:id')
    expect(paths).toContain('/home')
  })

  it('客户端只暴露会议管理，不含组织/系统管理路由', () => {
    const paths = routes.map((route) => route.path)
    expect(paths.some((path) => path.includes('system') || path.includes('org') || path.includes('dept'))).toBe(false)
  })
})
