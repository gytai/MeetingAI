/**
 * 上传状态机与重试决策（纯函数，便于单测）。
 *
 * 与协议第 7 节对齐：
 * - 401 / auth.tokenExpired / auth.signInRequired → 暂停队列，等同一账号重新登录后先 query 再续；
 * - 410 UPLOAD_EXPIRED → 保留本地原件，新建 uploadId（换新的幂等键），不复用旧会话；
 * - 网络失败、408、429、500、502、503、504 → 指数退避，429 遵守 Retry-After；
 * - 403、404、409、413、415、422 与哈希错误 → 可操作原因，停止该条并提示。
 */

import type { ErrorKind } from './types'

/** 上传阶段。 */
export type UploadPhase =
  | 'waiting_meeting'
  | 'creating_meeting'
  | 'init'
  | 'querying_chunks'
  | 'uploading'
  | 'completing'
  | 'completed'
  | 'auth_paused'
  | 'retry_wait'
  | 'expired'
  | 'failed'
  | 'aborted'

/** 退避基数与上限（毫秒）。 */
const BACKOFF_BASE_MS = 2000
const BACKOFF_MAX_MS = 5 * 60 * 1000

/**
 * 解析 Retry-After 响应头。
 *
 * @param header 响应头值（秒数或 HTTP 日期）
 * @param now 当前时间戳（毫秒）
 * @returns 需要等待的毫秒数；无法解析时返回 null
 */
export function parseRetryAfter(header: string | null | undefined, now = Date.now()): number | null {
  if (!header) return null
  const raw = header.trim()
  if (!raw) return null
  if (/^\d+$/.test(raw)) {
    const seconds = Number(raw)
    return Number.isFinite(seconds) ? Math.max(0, seconds * 1000) : null
  }
  const date = Date.parse(raw)
  if (Number.isNaN(date)) return null
  return Math.max(0, date - now)
}

/**
 * 指数退避时长。
 *
 * @param attempts 已尝试次数
 * @returns 毫秒数
 */
export function nextBackoffMs(attempts: number): number {
  return Math.min(BACKOFF_BASE_MS * 2 ** Math.max(0, attempts - 1), BACKOFF_MAX_MS)
}

export interface RetryDecision {
  /** retry：退避后重试当前步骤；pause：401 暂停队列；restart：会话过期，重建 uploadId；stop：停止该条 */
  action: 'retry' | 'pause' | 'restart' | 'stop'
  delayMs: number
  reason: string
}

export interface FailureInput {
  kind: ErrorKind
  status: number | null
  message: string
  attempts: number
  retryAfterMs?: number | null
}

/**
 * 按错误分类决定下一步。
 *
 * @param input 失败信息
 * @returns 重试决策
 */
export function decideRetry(input: FailureInput): RetryDecision {
  const { kind, status, message, attempts } = input

  if (kind === 'auth' || status === 401) {
    return { action: 'pause', delayMs: 0, reason: message || '登录已过期，队列已暂停' }
  }
  if (status === 410 || kind === 'expired' || message.includes('UPLOAD_EXPIRED')) {
    return { action: 'restart', delayMs: 0, reason: '上传会话已过期，保留本地原件并新建 uploadId' }
  }
  if (kind === 'version') {
    return { action: 'stop', delayMs: 0, reason: message || '版本不兼容，阻止上传' }
  }
  if (kind === 'client') {
    return { action: 'stop', delayMs: 0, reason: message || '请求被拒绝，请核对后重试' }
  }
  if (status === 429) {
    const delay = input.retryAfterMs ?? nextBackoffMs(attempts)
    return { action: 'retry', delayMs: delay, reason: message || '服务端限流，遵守 Retry-After' }
  }
  if (kind === 'network' || kind === 'timeout' || kind === 'server' || status === 408) {
    return { action: 'retry', delayMs: input.retryAfterMs ?? nextBackoffMs(attempts), reason: message || '稍后重试' }
  }
  // 未知错误按可操作原因处理，避免无限重试掩盖问题
  return { action: 'stop', delayMs: 0, reason: message || '未知错误，已停止该条' }
}

/**
 * 判断服务端错误消息是否要求回到 query 重新补传。
 *
 * @param message 服务端消息
 * @returns 是否需要重新 query
 */
export function needsRequery(message: string): boolean {
  return message.includes('UPLOAD_INCOMPLETE') || message.includes('CHUNK_SEQ_OUT_OF_RANGE')
}

/**
 * 判断服务端错误消息是否为分片摘要不一致（应重读本地分片后重传）。
 *
 * @param message 服务端消息
 * @returns 是否需要重传该片
 */
export function isChunkHashMismatch(message: string): boolean {
  return message.includes('CHUNK_HASH_MISMATCH')
}

/**
 * 判断服务端错误消息是否为整文件摘要不一致（保护本地原件，不触发转写）。
 *
 * @param message 服务端消息
 * @returns 是否整文件摘要不符
 */
export function isFileHashMismatch(message: string): boolean {
  return message.includes('FILE_HASH_MISMATCH')
}

/**
 * 从服务端消息中识别协议错误码。
 *
 * 后端业务异常以 HTTP 200 + code=500 + msg（带协议错误码前缀）返回，
 * 需要按协议码而不是按 HTTP 状态判定，否则会把可操作原因误判成可重试的服务端错误。
 *
 * @param message 服务端消息
 * @returns 错误分类；无法识别时返回 null
 */
export function protocolErrorKind(message: string): import('./types').ErrorKind | null {
  if (!message) return null
  if (message.includes('UPLOAD_EXPIRED')) return 'expired'
  const actionable = [
    'MEETING_ACCESS_DENIED',
    'MEETING_NOT_FOUND',
    'MEETING_ID_MISMATCH',
    'IDEMPOTENCY_KEY_CONFLICT',
    'UNSUPPORTED_MEDIA_TYPE',
    'EMPTY_FILE',
    'FILE_TOO_LARGE',
    'FILE_HASH_REQUIRED',
    'FILE_HASH_MISMATCH',
    'CHUNK_HASH_MISMATCH',
    'CHUNK_SIZE_MISMATCH',
    'CHUNK_SEQ_OUT_OF_RANGE',
    'CHUNK_EMPTY',
    'UPLOAD_INCOMPLETE',
    'UPLOAD_ALREADY_COMPLETED',
    'UPLOAD_IN_PROGRESS',
    '无权操作该上传会话',
    '上传会话不存在',
  ]
  return actionable.some((code) => message.includes(code)) ? 'client' : null
}
