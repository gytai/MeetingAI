import { describe, expect, it } from 'vitest'

import {
  decideRetry,
  isChunkHashMismatch,
  isFileHashMismatch,
  needsRequery,
  nextBackoffMs,
  parseRetryAfter,
  protocolErrorKind,
} from '../src/shared/uploadState'

describe('parseRetryAfter', () => {
  it('解析秒数', () => {
    expect(parseRetryAfter('30')).toBe(30000)
    expect(parseRetryAfter('0')).toBe(0)
  })

  it('解析 HTTP 日期', () => {
    const now = Date.parse('2026-12-22T00:00:00Z')
    expect(parseRetryAfter('Tue, 22 Dec 2026 00:00:10 GMT', now)).toBe(10000)
  })

  it('无法解析时返回 null', () => {
    expect(parseRetryAfter(null)).toBeNull()
    expect(parseRetryAfter('abc')).toBeNull()
  })
})

describe('nextBackoffMs', () => {
  it('指数退避并封顶 5 分钟', () => {
    expect(nextBackoffMs(1)).toBe(2000)
    expect(nextBackoffMs(2)).toBe(4000)
    expect(nextBackoffMs(30)).toBe(5 * 60 * 1000)
  })
})

describe('decideRetry', () => {
  it('401 暂停队列，不做退避重试', () => {
    const decision = decideRetry({ kind: 'auth', status: 401, message: '登录已过期', attempts: 1 })
    expect(decision.action).toBe('pause')
  })

  it('410 或 UPLOAD_EXPIRED 保留原件并重建会话', () => {
    expect(decideRetry({ kind: 'expired', status: 410, message: '', attempts: 1 }).action).toBe('restart')
    expect(decideRetry({ kind: 'unknown', status: 200, message: 'UPLOAD_EXPIRED：会话已过期', attempts: 1 }).action).toBe(
      'restart',
    )
  })

  it('429 遵守 Retry-After', () => {
    const decision = decideRetry({ kind: 'server', status: 429, message: '限流', attempts: 3, retryAfterMs: 12000 })
    expect(decision.action).toBe('retry')
    expect(decision.delayMs).toBe(12000)
  })

  it('网络/超时/5xx 指数退避', () => {
    expect(decideRetry({ kind: 'network', status: null, message: '', attempts: 2 }).delayMs).toBe(nextBackoffMs(2))
    expect(decideRetry({ kind: 'server', status: 503, message: '', attempts: 1 }).action).toBe('retry')
  })

  it('可操作原因与版本不兼容停止该条', () => {
    expect(decideRetry({ kind: 'client', status: 413, message: 'FILE_TOO_LARGE', attempts: 1 }).action).toBe('stop')
    expect(decideRetry({ kind: 'version', status: 200, message: '', attempts: 1 }).action).toBe('stop')
  })
})

describe('协议错误码识别', () => {
  it('业务异常以 HTTP 200 + code=500 返回时按协议码分类', () => {
    expect(protocolErrorKind('UPLOAD_INCOMPLETE：缺少分片 [1]')).toBe('client')
    expect(protocolErrorKind('MEETING_ACCESS_DENIED：无权向该会议上传录音')).toBe('client')
    expect(protocolErrorKind('UPLOAD_EXPIRED：上传会话已过期')).toBe('expired')
    expect(protocolErrorKind('服务繁忙')).toBeNull()
  })

  it('区分分片摘要、整文件摘要与重新 query', () => {
    expect(isChunkHashMismatch('CHUNK_HASH_MISMATCH：分片 1 校验失败')).toBe(true)
    expect(isFileHashMismatch('FILE_HASH_MISMATCH：整文件校验失败')).toBe(true)
    expect(needsRequery('UPLOAD_INCOMPLETE：缺少分片')).toBe(true)
    expect(needsRequery('FILE_HASH_MISMATCH')).toBe(false)
  })
})
