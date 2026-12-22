import { describe, expect, it } from 'vitest'

import {
  classifyNetworkError,
  classifyStatus,
  describeError,
  isAuthFailure,
  isRetryable,
} from '../src/shared/errors'

describe('isAuthFailure', () => {
  it('HTTP 401 视为登录态不可用', () => {
    expect(isAuthFailure(401, null)).toBe(true)
  })

  it('业务 code=401 视为登录态不可用', () => {
    expect(isAuthFailure(200, { code: 401, msg: '认证失败' })).toBe(true)
  })

  it('auth.tokenExpired / auth.signInRequired 视为登录态不可用', () => {
    expect(isAuthFailure(200, { code: 500, msgKey: 'auth.tokenExpired' })).toBe(true)
    expect(isAuthFailure(200, { code: 500, msg: 'auth.signInRequired' })).toBe(true)
  })

  it('普通业务错误不误判为登录态失效', () => {
    expect(isAuthFailure(200, { code: 500, msg: '会议不存在' })).toBe(false)
    expect(isAuthFailure(403, { code: 403, msg: '无权限' })).toBe(false)
    expect(isAuthFailure(null, null)).toBe(false)
  })
})

describe('classifyStatus', () => {
  it('401 归为登录态', () => {
    expect(classifyStatus(401, null)).toBe('auth')
    expect(classifyStatus(200, 401)).toBe('auth')
  })

  it('403 归为权限不足，404/409/413/415/422 归为可操作原因', () => {
    expect(classifyStatus(403, null)).toBe('forbidden')
    expect(classifyStatus(200, 403)).toBe('forbidden')
    for (const status of [404, 409, 413, 415, 422]) {
      expect(classifyStatus(status, null)).toBe('client')
    }
  })

  it('408 归为超时，426 归为版本不兼容，5xx 归为服务端', () => {
    expect(classifyStatus(408, null)).toBe('timeout')
    expect(classifyStatus(426, null)).toBe('version')
    expect(classifyStatus(500, null)).toBe('server')
    expect(classifyStatus(503, null)).toBe('server')
  })
})

describe('classifyNetworkError', () => {
  it('超时归为 timeout', () => {
    const abort = new Error('aborted')
    abort.name = 'AbortError'
    expect(classifyNetworkError(abort)).toBe('timeout')
    expect(classifyNetworkError(new Error('connect ETIMEDOUT 192.168.1.20'))).toBe('timeout')
  })

  it('证书错误归为 certificate', () => {
    expect(classifyNetworkError(new Error('self-signed certificate in certificate chain'))).toBe('certificate')
    expect(classifyNetworkError(new Error('UNABLE_TO_VERIFY_LEAF_SIGNATURE'))).toBe('certificate')
  })

  it('连接失败归为 network', () => {
    expect(classifyNetworkError(new Error('fetch failed: ECONNREFUSED'))).toBe('network')
    expect(classifyNetworkError(new Error('getaddrinfo ENOTFOUND meeting.local'))).toBe('network')
  })
})

describe('describeError / isRetryable', () => {
  it('给出可操作提示', () => {
    expect(describeError('auth')).toContain('重新登录')
    expect(describeError('forbidden')).toContain('权限不足')
    expect(describeError('certificate')).toContain('证书')
    expect(describeError('version')).toContain('版本不兼容')
  })

  it('401/403 不做无条件退避重试', () => {
    expect(isRetryable('auth')).toBe(false)
    expect(isRetryable('forbidden')).toBe(false)
    expect(isRetryable('client')).toBe(false)
    expect(isRetryable('network')).toBe(true)
    expect(isRetryable('timeout')).toBe(true)
    expect(isRetryable('server')).toBe(true)
  })
})
