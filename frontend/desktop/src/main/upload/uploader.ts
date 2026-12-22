/**
 * 单条录音的分片上传引擎（不依赖 Electron，便于单测）。
 *
 * 顺序：确保真实 meetingId → initUpload（幂等键）→ queryChunks 断点恢复 →
 * 只补传缺失或摘要不同的分片 → completeUpload。
 *
 * 401 暂停队列（不删本地数据，重新登录后先 query 再续）；410 UPLOAD_EXPIRED 保留本地原件并换新幂等键新建会话；
 * 429 遵守 Retry-After；网络/超时/5xx 指数退避；可操作原因停止该条。
 */

import { selectPendingChunks } from '../../shared/chunkPlan'
import {
  decideRetry,
  isChunkHashMismatch,
  isFileHashMismatch,
  needsRequery,
  protocolErrorKind,
} from '../../shared/uploadState'
import { sha256Hex } from '../crypto/blockCipher'
import type { ApiResult, ErrorKind } from '../../shared/types'
import type { ChunkReader, UploadJob, UploadOutcome, UploadStore, UploadTransport } from './transport'

/** 单次运行内允许的会话重建次数（过期后换新幂等键）。 */
const MAX_RESTARTS = 3
/** complete 校验失败后回到 query 的最大轮数。 */
const MAX_REQUERY_ROUNDS = 3

export interface UploadDeps {
  transport: UploadTransport
  store: UploadStore
  reader: ChunkReader
  onProgress?: (uploaded: number, total: number) => void
}

/** 失败结果的分类：后端业务异常以 HTTP 200 + code=500 返回，需按协议错误码覆盖。 */
function failKind(result: { kind: ErrorKind; message: string }): ErrorKind {
  return protocolErrorKind(result.message) ?? result.kind
}

/**
 * 上传一条录音。
 *
 * @param job 上传任务
 * @param deps 依赖
 * @returns 上传结果
 */
export async function uploadRecording(job: UploadJob, deps: UploadDeps): Promise<UploadOutcome> {
  const { transport, store } = deps

  const resolved = await ensureMeetingId(job, deps)
  if (resolved.paused) return { state: 'auth_paused' }
  if (resolved.meetingId === null) {
    return { state: 'failed', error: resolved.error || '建会失败' }
  }
  const meetingId = resolved.meetingId

  let attempt = job.uploadAttempt
  let restarts = 0
  let requeryRounds = 0

  while (restarts <= MAX_RESTARTS) {
    // initUpload：幂等键按尝试次数区分，会话过期后换新键新建 uploadId，不复用旧会话
    const idempotencyKey = attempt === 0 ? job.localRecordingId : `${job.localRecordingId}#${attempt}`
    const init = await transport.initUpload(
      meetingId,
      {
        localRecordingId: job.localRecordingId,
        fileName: job.fileName,
        contentType: job.contentType,
        fileSize: job.fileSize,
        fileSha256: job.fileSha256,
      },
      idempotencyKey,
    )
    if (!init.ok) {
      const decision = decideRetry({
        kind: failKind(init),
        status: init.status,
        message: init.message,
        attempts: job.attempts + 1,
        retryAfterMs: init.retryAfterMs,
      })
      if (decision.action === 'restart') {
        attempt += 1
        restarts += 1
        store.patchJob(job.localRecordingId, { uploadAttempt: attempt, uploadId: null })
        continue
      }
      return applyDecision(decision, init.message, job, store)
    }

    const uploadId = init.data.uploadId
    store.patchJob(job.localRecordingId, { uploadId, uploadAttempt: attempt, serverMeetingId: meetingId })

    // 协议 6.2 第 5 步：initUpload 后显式调用 queryChunks 做断点恢复，只补传缺失或摘要不同的分片
    const query = await transport.queryChunks(uploadId)
    if (!query.ok) return toOutcome(query, job, store)
    let pending = selectPendingChunks(query.data.receivedChunks ?? [], job.chunkDigests, job.fileSize, job.chunkSize)
    let restart = false

    for (let round = 0; round <= MAX_REQUERY_ROUNDS; round += 1) {
      let uploaded = job.totalChunks - pending.length
      deps.onProgress?.(uploaded, job.totalChunks)

      let chunkRestart = false
      for (const seq of pending) {
        const result = await uploadOneChunk(job, deps, uploadId, meetingId, seq)
        if (result.restart) {
          // 分片阶段会话过期：保留本地原件，换新的上传会话幂等键重建（建会幂等键不变）
          attempt += 1
          restarts += 1
          chunkRestart = true
          store.patchJob(job.localRecordingId, { uploadAttempt: attempt, uploadId: null })
          break
        }
        if (result.outcome) return result.outcome
        uploaded += 1
        deps.onProgress?.(uploaded, job.totalChunks)
      }
      if (chunkRestart) {
        restart = true
        break
      }

      // completeUpload：整文件 SHA-256 必填
      const complete = await transport.completeUpload(uploadId, {
        meetingId,
        fileSha256: job.fileSha256,
        totalChunks: job.totalChunks,
        totalBytes: job.fileSize,
      })
      if (complete.ok) {
        store.patchJob(job.localRecordingId, {
          uploadId,
          serverMeetingId: meetingId,
          transcriptionJobId: complete.data.transcriptionJobId ?? null,
          state: 'completed',
          uploadedAt: new Date().toISOString(),
          lastError: '',
        })
        return { state: 'completed', uploadId, transcriptionJobId: complete.data.transcriptionJobId ?? null }
      }

      const message = complete.message
      if (needsRequery(message) && requeryRounds < MAX_REQUERY_ROUNDS) {
        requeryRounds += 1
        const query = await transport.queryChunks(uploadId)
        if (!query.ok) return toOutcome(query, job, store)
        pending = selectPendingChunks(query.data.receivedChunks ?? [], job.chunkDigests, job.fileSize, job.chunkSize)
        continue
      }

      if (isFileHashMismatch(message)) {
        // 整文件摘要不符：保护本地原件，不触发转写，停止该条
        store.patchJob(job.localRecordingId, { state: 'protected', lastError: message })
        return { state: 'failed', error: message }
      }

      const decision = decideRetry({
        kind: failKind(complete),
        status: complete.status,
        message,
        attempts: job.attempts + 1,
        retryAfterMs: complete.retryAfterMs,
      })
      if (decision.action === 'restart') {
        attempt += 1
        restarts += 1
        restart = true
        store.patchJob(job.localRecordingId, { uploadAttempt: attempt, uploadId: null })
        break
      }
      return applyDecision(decision, message, job, store)
    }

    if (!restart) break
  }

  const message = '上传会话多次过期，已停止自动重试，可手动重试'
  store.patchJob(job.localRecordingId, { state: 'failed', lastError: message })
  return { state: 'failed', error: message }
}

/**
 * 确保拿到真实 meetingId：先按幂等键反查，未命中再带同一幂等键建会并原子保存映射。
 *
 * @param job 上传任务
 * @param deps 依赖
 * @returns 真实会议ID；401 暂停时 paused=true；其他失败时 meetingId 为 null 并已落盘原因
 */
async function ensureMeetingId(
  job: UploadJob,
  deps: UploadDeps,
): Promise<{ meetingId: number | null; paused: boolean; error?: string }> {
  const { transport, store } = deps
  if (job.serverMeetingId !== null) return { meetingId: job.serverMeetingId, paused: false }

  const existing = await transport.findMeetingByIdempotencyKey(job.localMeetingId)
  if (existing.ok && existing.data.meetingId !== null) {
    store.saveMeetingMapping(job.localMeetingId, existing.data.meetingId)
    return { meetingId: existing.data.meetingId, paused: false }
  }
  if (!existing.ok && failKind(existing) === 'auth') {
    applyDecision({ action: 'pause', delayMs: 0, reason: existing.message }, existing.message, job, store)
    return { meetingId: null, paused: true, error: existing.message }
  }

  const created = await transport.createMeeting({
    title: job.title,
    description: job.description,
    seriesKey: job.seriesKey,
    idempotencyKey: job.localMeetingId,
  })
  if (!created.ok) {
    const outcome = toOutcome(created, job, store)
    return { meetingId: null, paused: outcome.state === 'auth_paused', error: outcome.error }
  }
  store.saveMeetingMapping(job.localMeetingId, created.data.meetingId)
  return { meetingId: created.data.meetingId, paused: false }
}

/**
 * 上传单个分片；返回非 null 表示需要中止整条上传。
 *
 * @param job 上传任务
 * @param deps 依赖
 * @param uploadId 上传会话ID
 * @param meetingId 真实会议ID
 * @param seq 分片序号
 * @returns 需要中止时返回结果，否则返回 null
 */
async function uploadOneChunk(
  job: UploadJob,
  deps: UploadDeps,
  uploadId: string,
  meetingId: number,
  seq: number,
): Promise<{ outcome?: UploadOutcome; restart?: boolean }> {
  const { transport, store, reader } = deps

  let body: Uint8Array
  try {
    body = await reader.readChunk(seq)
  } catch (error) {
    // 本地文件缺失或被篡改：保护现场，停止该条，不删除任何数据
    const message = error instanceof Error ? error.message : '本地分片读取失败'
    store.patchJob(job.localRecordingId, { state: 'protected', lastError: message })
    return { outcome: { state: 'failed', error: message } }
  }

  let digest = sha256Hex(body)
  const expected = job.chunkDigests[seq]
  if (expected && digest !== expected) {
    const message = `本地分片 ${seq} 摘要与登记不一致，已停止上传并保留原件`
    store.patchJob(job.localRecordingId, { state: 'protected', lastError: message })
    return { outcome: { state: 'failed', error: message } }
  }

  for (let retry = 0; retry < 2; retry += 1) {
    const result = await transport.uploadChunk(uploadId, seq, body, digest, meetingId)
    if (result.ok) return {}

    const message = result.message
    if (isChunkHashMismatch(message) && retry === 0) {
      // 丢弃该片，重新读取本地片段后重传一次
      try {
        body = await reader.readChunk(seq)
        digest = sha256Hex(body)
        continue
      } catch (error) {
        const readError = error instanceof Error ? error.message : '本地分片读取失败'
        store.patchJob(job.localRecordingId, { state: 'protected', lastError: readError })
        return { outcome: { state: 'failed', error: readError } }
      }
    }

    const decision = decideRetry({
      kind: failKind(result),
      status: result.status,
      message,
      attempts: job.attempts + 1,
      retryAfterMs: result.retryAfterMs,
    })
    if (decision.action === 'restart') {
      // 会话过期：交回外层换新幂等键重建，这里不删除任何本地数据
      return { restart: true }
    }
    return { outcome: applyDecision(decision, message, job, store) }
  }

  const message = `分片 ${seq} 多次校验失败，已停止该条`
  store.patchJob(job.localRecordingId, { state: 'failed', lastError: message })
  return { outcome: { state: 'failed', error: message } }
}

/**
 * 把失败响应转换为上传结果。
 *
 * @param result 失败响应
 * @param job 上传任务
 * @param store 存储
 * @returns 上传结果
 */
function toOutcome<T>(result: ApiResult<T>, job: UploadJob, store: UploadStore): UploadOutcome {
  if (result.ok) return { state: 'completed' }
  const decision = decideRetry({
    kind: failKind(result),
    status: result.status,
    message: result.message,
    attempts: job.attempts + 1,
    retryAfterMs: result.retryAfterMs,
  })
  return applyDecision(decision, result.message, job, store)
}

/**
 * 应用重试决策并落盘状态。
 *
 * @param decision 决策
 * @param message 失败原因
 * @param job 上传任务
 * @param store 存储
 * @returns 上传结果
 */
function applyDecision(
  decision: ReturnType<typeof decideRetry>,
  message: string,
  job: UploadJob,
  store: UploadStore,
): UploadOutcome {
  if (decision.action === 'pause') {
    // 401 暂停：只标记状态，重新登录后由队列复位并先 query 再续传
    store.patchJob(job.localRecordingId, { state: 'auth_paused', lastError: message })
    return { state: 'auth_paused', error: message }
  }
  if (decision.action === 'retry') {
    store.patchJob(job.localRecordingId, {
      state: 'retry_wait',
      lastError: message,
      nextRetryAt: new Date(Date.now() + decision.delayMs).toISOString(),
      attempts: job.attempts + 1,
    })
    return { state: 'retry_wait', error: message, delayMs: decision.delayMs }
  }
  store.patchJob(job.localRecordingId, { state: 'failed', lastError: message })
  return { state: 'failed', error: message }
}
