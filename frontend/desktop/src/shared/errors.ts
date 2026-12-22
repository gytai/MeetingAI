/**
 * 错误分类与登录态判定（纯函数，便于单测）。
 *
 * 与协议 docs/desktop-client-upload-protocol.md 第 2.3 / 7 节对齐：
 * - 401、code=401、auth.tokenExpired、auth.signInRequired 都视为登录态不可用；
 * - 连接失败、超时、证书、版本不兼容分别给出可操作提示；
 * - 403/404/409/413/415/422 属于可操作原因，不做退避重试。
 */

import type { ErrorKind } from './types'

/** 服务端 RuoYi 封装响应的最小形状。 */
export interface EnvelopeLike {
  code?: number | string | null
  msg?: string | null
  msgKey?: string | null
  success?: boolean | null
  data?: unknown
  token?: string | null
}

/** 判定登录态失效的 msgKey 集合。 */
const AUTH_MSG_KEYS = new Set(['auth.tokenExpired', 'auth.signInRequired', 'auth.invalidToken'])

/**
 * 判定响应是否表示登录态不可用。
 *
 * @param status HTTP 状态码，网络层失败时为 null
 * @param body 服务端响应体（可能是 RuoYi 封装，也可能是纯文本）
 * @returns 是否需要重新登录
 */
export function isAuthFailure(status: number | null, body: unknown): boolean {
  if (status === 401) return true
  const envelope = asEnvelope(body)
  if (!envelope) return false
  if (Number(envelope.code) === 401) return true
  const msgKey = String(envelope.msgKey || '')
  if (AUTH_MSG_KEYS.has(msgKey)) return true
  const msg = String(envelope.msg || '')
  return msg.includes('auth.tokenExpired') || msg.includes('auth.signInRequired')
}

/**
 * 把任意响应体收敛成 RuoYi 封装形状；不是对象时返回 null。
 *
 * @param body 响应体
 * @returns 封装对象或 null
 */
export function asEnvelope(body: unknown): EnvelopeLike | null {
  if (typeof body !== 'object' || body === null || Array.isArray(body)) return null
  return body as EnvelopeLike
}

/**
 * 按 HTTP 状态码与业务 code 分类错误。
 *
 * @param status HTTP 状态码
 * @param code 业务 code
 * @returns 错误分类
 */
export function classifyStatus(status: number | null, code: number | null): ErrorKind {
  if (status === 401 || code === 401) return 'auth'
  if (status === 410) return 'expired'
  if (status === 403 || status === 404 || status === 409 || status === 413 || status === 415 || status === 422) {
    return 'client'
  }
  if (status === 408) return 'timeout'
  if (status === 426) return 'version'
  if (status !== null && status >= 500) return 'server'
  if (code !== null && code >= 500) return 'server'
  return 'unknown'
}

/**
 * 把网络层异常分类为协议约定的错误态。
 *
 * @param error fetch 抛出的异常
 * @returns 错误分类
 */
export function classifyNetworkError(error: unknown): ErrorKind {
  const text = errorText(error)
  if (isAbort(error) || /timeout|timed out|ETIMEDOUT|UND_ERR_CONNECT_TIMEOUT/i.test(text)) return 'timeout'
  if (/certificate|CERT_|self[- ]signed|UNABLE_TO_VERIFY|DEPTH_ZERO|ERR_TLS/i.test(text)) return 'certificate'
  if (/ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|EHOSTUNREACH|ENETUNREACH|fetch failed|network/i.test(text)) {
    return 'network'
  }
  return 'unknown'
}

/**
 * 提取异常文本用于分类与展示。
 *
 * @param error 异常对象
 * @returns 可读文本
 */
export function errorText(error: unknown): string {
  if (error instanceof Error) {
    const cause = (error as Error & { cause?: unknown }).cause
    const causeText = cause instanceof Error ? `${cause.name}: ${cause.message}` : String(cause ?? '')
    return `${error.name}: ${error.message} ${causeText}`.trim()
  }
  return String(error ?? '')
}

/**
 * 判断异常是否为请求超时导致的 AbortError。
 *
 * @param error 异常对象
 * @returns 是否为中止
 */
export function isAbort(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError'
}

/**
 * 生成面向用户的错误提示。
 *
 * @param kind 错误分类
 * @param detail 服务端或异常的补充说明
 * @returns 中文提示
 */
export function describeError(kind: ErrorKind, detail = ''): string {
  const suffix = detail ? `（${detail}）` : ''
  switch (kind) {
    case 'network':
      return `连接失败，请检查服务器地址与网络后重试${suffix}`
    case 'timeout':
      return `请求超时，稍后自动重试，不影响本地录音${suffix}`
    case 'certificate':
      return `证书校验失败，请检查 HTTPS 证书链或改用 http://IP:端口${suffix}`
    case 'auth':
      return `登录已过期，请核对服务器地址后重新登录${suffix}`
    case 'version':
      return `客户端与服务端版本不兼容，请升级客户端或服务端${suffix}`
    case 'expired':
      return `上传会话已过期，保留本地原件并新建会话${suffix}`
    case 'client':
      return `请求被拒绝，请核对参数后重试${suffix}`
    case 'server':
      return `服务端异常，稍后自动重试${suffix}`
    default:
      return `发生未知错误${suffix}`
  }
}

/**
 * 判断该错误是否应进入退避重试队列（401 不做无条件退避重试）。
 *
 * @param kind 错误分类
 * @returns 是否可退避重试
 */
export function isRetryable(kind: ErrorKind): boolean {
  return kind === 'network' || kind === 'timeout' || kind === 'server'
}
