/**
 * 分片上传传输层契约（不依赖 Electron，便于单测）。
 *
 * 真实实现见 realTransport.ts；单测用 mock 覆盖断点续传、过期、401、429 等分支。
 */

import type { ApiResult } from '../../shared/types'
import type { ReceivedChunk } from '../../shared/chunkPlan'

/** initUpload 响应。 */
export interface InitUploadResponse {
  uploadId: string
  meetingId: number
  chunkSize: number
  totalChunks: number
  expiresAt?: string | null
  receivedChunks?: ReceivedChunk[]
}

/** queryChunks 响应。 */
export interface QueryChunksResponse {
  uploadId: string
  status: string
  receivedChunks: ReceivedChunk[]
  expiresAt?: string | null
}

/** uploadChunk 响应。 */
export interface ChunkUploadResponse {
  uploadId: string
  chunk: ReceivedChunk & { overwrote?: boolean }
}

/** completeUpload 响应。 */
export interface CompleteUploadResponse {
  uploadId: string
  status: string
  transcriptionJobId?: string | null
  transcriptionTriggered?: boolean
  transcriptionMessage?: string
  recordingId?: number | null
  fileSha256?: string
}

/** 上传任务（一条本地录音）。 */
export interface UploadJob {
  localRecordingId: string
  localMeetingId: string
  serverMeetingId: number | null
  uploadId: string | null
  uploadAttempt: number
  fileName: string
  contentType: string
  fileSize: number
  fileSha256: string
  chunkSize: number
  totalChunks: number
  chunkDigests: string[]
  title: string
  description: string
  seriesKey: string
  /** 已重试次数，用于指数退避 */
  attempts: number
}

/** 传输层接口。 */
export interface UploadTransport {
  findMeetingByIdempotencyKey(key: string): Promise<ApiResult<{ meetingId: number | null }>>
  createMeeting(input: {
    title: string
    description: string
    seriesKey: string
    idempotencyKey: string
  }): Promise<ApiResult<{ meetingId: number }>>
  initUpload(
    meetingId: number,
    payload: {
      localRecordingId: string
      fileName: string
      contentType: string
      fileSize: number
      fileSha256: string
    },
    idempotencyKey: string,
  ): Promise<ApiResult<InitUploadResponse>>
  queryChunks(uploadId: string): Promise<ApiResult<QueryChunksResponse>>
  uploadChunk(
    uploadId: string,
    seq: number,
    body: Uint8Array,
    chunkSha256: string,
    meetingId: number,
  ): Promise<ApiResult<ChunkUploadResponse>>
  completeUpload(
    uploadId: string,
    payload: { meetingId: number; fileSha256: string; totalChunks: number; totalBytes: number },
  ): Promise<ApiResult<CompleteUploadResponse>>
  abortUpload(uploadId: string, meetingId: number, reason: string): Promise<ApiResult<unknown>>
}

/** 本地分片读取器。 */
export interface ChunkReader {
  readChunk(seq: number): Promise<Uint8Array>
}

/** 上传状态持久化。 */
export interface UploadStore {
  getJob(localRecordingId: string): UploadJob | null
  patchJob(localRecordingId: string, patch: Partial<UploadJob> & Record<string, unknown>): void
  saveMeetingMapping(localMeetingId: string, serverMeetingId: number): void
}

/** 上传结果。 */
export interface UploadOutcome {
  state: 'completed' | 'auth_paused' | 'retry_wait' | 'failed'
  uploadId?: string | null
  transcriptionJobId?: string | null
  error?: string
  /** retry_wait 时下次重试的等待毫秒数 */
  delayMs?: number
  /** 是否需要重新登录后先 query 再续传 */
  resumeWithQuery?: boolean
}
