import { afterEach, describe, expect, it, vi } from 'vitest'

import { testConnection } from '../src/main/connection'

function stubFetch(response: { status?: number; body?: unknown; headers?: Record<string, string> }): void {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      status: response.status ?? 200,
      headers: new Headers(response.headers ?? {}),
      text: async () => (typeof response.body === 'string' ? response.body : JSON.stringify(response.body ?? {})),
    })),
  )
}

const config = (overrides: Record<string, unknown> = {}) => ({
  code: 200,
  data: {
    transportCryptoEnabled: true,
    transportCryptoMode: 'optional',
    transportCryptoActive: false,
    requiredPaths: [],
    enabledPaths: [],
    ...overrides,
  },
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('testConnection', () => {
  it('地址非法时直接给出可操作提示', async () => {
    const result = await testConnection('ftp://192.168.1.20')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('client')
  })

  it('正常服务端返回连接正常', async () => {
    stubFetch({ body: config() })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(true)
    expect(result.transportCryptoMode).toBe('optional')
  })

  it('401 归为登录态错误态，不再误报版本不兼容', async () => {
    stubFetch({ status: 401, body: { code: 401, msg: '认证失败' } })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('auth')
  })

  it('403 归为权限不足', async () => {
    stubFetch({ status: 403, body: { code: 403, msg: '无权限' } })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('forbidden')
  })

  it('404/405 归为版本不兼容', async () => {
    stubFetch({ status: 404, body: {} })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('version')
  })

  it('5xx 归为服务端异常', async () => {
    stubFetch({ status: 503, body: {} })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('server')
  })

  it('服务端强制传输加密时按版本不兼容拦截', async () => {
    stubFetch({ body: config({ transportCryptoMode: 'required', transportCryptoActive: true }) })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('version')
  })

  it('响应带加密头时按版本不兼容拦截', async () => {
    stubFetch({ headers: { 'x-body-encrypted': '1' }, body: config() })
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('version')
  })

  it('网络不可达归为 network', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new Error('fetch failed: ECONNREFUSED')
      }),
    )
    const result = await testConnection('http://192.168.1.20:8000')
    expect(result.ok).toBe(false)
    expect(result.kind).toBe('network')
  })
})
