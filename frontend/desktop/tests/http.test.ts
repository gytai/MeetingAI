import { afterEach, describe, expect, it, vi } from 'vitest'

import { request } from '../src/main/http'
import { normalizeServer } from '../src/shared/serverUrl'

const server = normalizeServer('http://192.168.1.20:8000', '/prod-api')

function stubFetch(response: {
  status?: number
  body?: string
  headers?: Record<string, string>
}): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(async () => ({
    status: response.status ?? 200,
    headers: new Headers(response.headers ?? {}),
    text: async () => response.body ?? '',
  }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('request', () => {
  it('业务封装成功时返回数据', async () => {
    stubFetch({ body: JSON.stringify({ code: 200, msg: 'ok', data: { rows: [] } }) })
    const result = await request<{ data: { rows: unknown[] } }>(server, { path: '/meeting/list' })
    expect(result.ok).toBe(true)
  })

  it('每个请求都带 X-Request-Id 与 X-Client-Version', async () => {
    const fetchMock = stubFetch({ body: JSON.stringify({ code: 200 }) })
    await request(server, { path: '/meeting/list' })
    const headers = (fetchMock.mock.calls[0][1] as { headers: Record<string, string> }).headers
    expect(headers['X-Request-Id']).toMatch(/[0-9a-f-]{36}/)
    expect(headers['X-Client-Version']).toBeTruthy()
  })

  it('HTTP 401 与 code=401 都判定为登录态失效', async () => {
    stubFetch({ status: 401, body: JSON.stringify({ code: 401, msg: '认证失败' }) })
    expect((await request(server, { path: '/getInfo' })).ok).toBe(false)

    stubFetch({ body: JSON.stringify({ code: 401, msg: '认证失败' }) })
    const result = await request(server, { path: '/getInfo' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.kind).toBe('auth')
  })

  it('403 归为权限不足', async () => {
    stubFetch({ status: 403, body: JSON.stringify({ code: 403, msg: '无权限' }) })
    const result = await request(server, { path: '/meeting/list' })
    expect(result.ok).toBe(false)
    if (!result.ok) {
      expect(result.kind).toBe('forbidden')
      expect(result.message).toContain('权限不足')
    }
  })

  it('2xx 非业务封装（网关 HTML）不得当作成功', async () => {
    stubFetch({ body: '<html>gateway</html>' })
    const result = await request(server, { path: '/meeting/list' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.message).toContain('未返回可识别的业务响应')
  })

  it('429 解析 Retry-After', async () => {
    stubFetch({ status: 429, headers: { 'retry-after': '30' }, body: JSON.stringify({ code: 500, msg: '限流' }) })
    const result = await request(server, { path: '/meeting/list' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.retryAfterMs).toBe(30000)
  })

  it('响应带 x-body-encrypted 时按版本不兼容处理', async () => {
    stubFetch({ headers: { 'x-body-encrypted': '1' }, body: JSON.stringify({ code: 200 }) })
    const result = await request(server, { path: '/meeting/list' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.kind).toBe('version')
  })

  it('网络异常分类为 network', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new Error('fetch failed')
      }),
    )
    const result = await request(server, { path: '/meeting/list' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.kind).toBe('network')
  })

  it('证书错误展开 cause.code 后归为 certificate', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        const cause = Object.assign(new Error(''), { code: 'DEPTH_ZERO_SELF_SIGNED_CERT' })
        throw Object.assign(new Error('fetch failed'), { cause })
      }),
    )
    const result = await request(server, { path: '/meeting/list' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.kind).toBe('certificate')
  })
})
