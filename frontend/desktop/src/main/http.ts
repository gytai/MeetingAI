/**
 * HTTP 客户端：统一超时、错误分类与登录态判定。
 *
 * token 只在主进程内存中，渲染进程永远拿不到；请求头由这里注入。
 */

import { randomUUID } from 'node:crypto'

import {
  asEnvelope,
  classifyNetworkError,
  classifyStatus,
  describeError,
  errorText,
  isAuthFailure,
} from '../shared/errors'
import { buildApiUrl, type NormalizedServer } from '../shared/serverUrl'
import { CLIENT_VERSION } from '../shared/settings'
import { parseRetryAfter } from '../shared/uploadState'
import type { ApiResult, ErrorKind } from '../shared/types'

/** 默认超时 15 秒；连接测试用更短超时。 */
const DEFAULT_TIMEOUT_MS = 15000

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  /** 相对接口路径，例如 /meeting/list */
  path: string
  query?: Record<string, string | number | boolean | undefined | null>
  /** JSON 请求体 */
  json?: unknown
  /** 表单请求体（登录用） */
  form?: Record<string, string>
  /** 二进制请求体（分片上传用） */
  buffer?: Uint8Array
  /** 二进制请求体的 Content-Type，默认 application/octet-stream */
  contentType?: string
  token?: string | null
  timeoutMs?: number
  /** 额外请求头 */
  headers?: Record<string, string>
}

export interface RawResponse {
  status: number
  body: unknown
  /** 响应头里的 x-body-encrypted，命中说明服务端要求信封加密 */
  encrypted: boolean
  /** Retry-After 解析后的等待毫秒数 */
  retryAfterMs: number | null
}

/**
 * 发起一次请求并返回原始响应（不做业务判定）。
 *
 * @param server 规范化服务器配置
 * @param options 请求选项
 * @returns 原始响应
 * @throws Error 网络层失败时抛出，由调用方分类
 */
export async function requestRaw(server: NormalizedServer, options: RequestOptions): Promise<RawResponse> {
  const url = new URL(buildApiUrl(server, options.path))
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value === undefined || value === null || value === '') continue
    url.searchParams.set(key, String(value))
  }
  const headers: Record<string, string> = {
    'X-Client-Version': CLIENT_VERSION,
    // 协议 4.2：每个请求都带 X-Request-Id，便于服务端日志串联
    'X-Request-Id': randomUUID(),
    ...(options.headers ?? {}),
  }
  if (options.token) headers.Authorization = `Bearer ${options.token}`
  let body: string | Uint8Array | undefined
  if (options.buffer) {
    headers['Content-Type'] = options.contentType ?? 'application/octet-stream'
    body = options.buffer
  } else if (options.form) {
    headers['Content-Type'] = 'application/x-www-form-urlencoded'
    body = new URLSearchParams(options.form).toString()
  } else if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.json)
  }

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), options.timeoutMs ?? DEFAULT_TIMEOUT_MS)
  try {
    const response = await fetch(url, {
      method: options.method ?? 'GET',
      headers,
      body: body as RequestInit['body'],
      signal: controller.signal,
    })
    const text = await response.text()
    let parsed: unknown = text
    try {
      parsed = text ? JSON.parse(text) : null
    } catch {
      parsed = text
    }
    return {
      status: response.status,
      body: parsed,
      encrypted: response.headers.get('x-body-encrypted') === '1',
      retryAfterMs: parseRetryAfter(response.headers.get('retry-after')),
    }
  } finally {
    clearTimeout(timer)
  }
}

/**
 * 发起业务请求并按协议判定成功/失败。
 *
 * @param server 规范化服务器配置
 * @param options 请求选项
 * @returns 统一响应包装
 */
export async function request<T>(server: NormalizedServer, options: RequestOptions): Promise<ApiResult<T>> {
  let raw: RawResponse
  try {
    raw = await requestRaw(server, options)
  } catch (error) {
    const kind = classifyNetworkError(error)
    return {
      ok: false,
      kind,
      message: describeError(kind, errorText(error).slice(0, 160)),
      status: null,
      code: null,
      retryAfterMs: null,
    }
  }

  if (raw.encrypted) {
    // 服务端要求传输层信封加密，桌面端未实现，按版本不兼容处理而不是静默失败
    return {
      ok: false,
      kind: 'version',
      message: describeError('version', '服务端要求传输层加密，桌面端当前版本不支持'),
      status: raw.status,
      code: null,
      retryAfterMs: null,
    }
  }

  const envelope = asEnvelope(raw.body)
  // 2xx 但不是业务封装（例如网关返回的 HTML/纯文本）不得当作成功
  if (!envelope || envelope.code === undefined || envelope.code === null) {
    return {
      ok: false,
      kind: 'unknown',
      message: describeError('unknown', '服务端未返回可识别的业务响应'),
      status: raw.status,
      code: null,
      retryAfterMs: raw.retryAfterMs,
    }
  }
  const code = Number(envelope.code)

  if (isAuthFailure(raw.status, raw.body)) {
    return {
      ok: false,
      kind: 'auth',
      message: describeError('auth', envelope?.msg || ''),
      status: raw.status,
      code,
      retryAfterMs: null,
    }
  }

  const statusOk = raw.status >= 200 && raw.status < 300
  if (!statusOk || (code !== null && code !== 200)) {
    const kind: ErrorKind = classifyStatus(statusOk ? null : raw.status, code)
    const detail = String(envelope?.msg || (typeof raw.body === 'string' ? raw.body : '') || '')
    return {
      ok: false,
      kind,
      message: describeError(kind, detail.slice(0, 160)),
      status: raw.status,
      code,
      retryAfterMs: raw.retryAfterMs,
    }
  }

  return { ok: true, data: raw.body as T }
}
