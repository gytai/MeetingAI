/**
 * 真实上传传输层：走主进程 HTTP 客户端，token 只在主进程内存。
 */

import { randomUUID } from 'node:crypto'

import { authedRequest } from '../session'
import type { ApiResult } from '../../shared/types'
import type {
  ChunkUploadResponse,
  CompleteUploadResponse,
  InitUploadResponse,
  QueryChunksResponse,
  UploadTransport,
} from './transport'

function unwrap<T>(result: ApiResult<unknown>): ApiResult<T> {
  if (!result.ok) return result
  const envelope = result.data as { data?: T } | null
  const payload = (envelope && typeof envelope === 'object' && 'data' in envelope ? envelope.data : envelope) as T
  return { ok: true, data: payload }
}

/** 创建真实传输层。 */
export function createRealTransport(): UploadTransport {
  return {
    async findMeetingByIdempotencyKey(key) {
      const result = await authedRequest<{ data?: { meetingId?: number } | null }>('/meeting/idempotency', {
        query: { key },
      })
      if (!result.ok) return result
      const meetingId = result.data?.data?.meetingId
      return { ok: true, data: { meetingId: typeof meetingId === 'number' ? meetingId : null } }
    },

    async createMeeting(input) {
      const result = await authedRequest<{ data?: { meetingId?: number } }>('/meeting', {
        method: 'POST',
        json: { title: input.title, description: input.description, seriesKey: input.seriesKey },
        headers: { 'X-Idempotency-Key': input.idempotencyKey },
      })
      const unwrapped = unwrap<{ meetingId?: number }>(result)
      if (!unwrapped.ok) return unwrapped
      const meetingId = unwrapped.data?.meetingId
      if (typeof meetingId !== 'number') {
        return { ok: false, kind: 'unknown', message: '建会响应缺少 meetingId', status: null, code: null }
      }
      return { ok: true, data: { meetingId } }
    },

    async initUpload(meetingId, payload, idempotencyKey) {
      const result = await authedRequest<{ data?: InitUploadResponse }>(`/meeting/${meetingId}/uploads/init`, {
        method: 'POST',
        json: payload,
        headers: { 'X-Idempotency-Key': idempotencyKey, 'X-Request-Id': randomUUID() },
      })
      return unwrap<InitUploadResponse>(result)
    },

    async queryChunks(uploadId) {
      const result = await authedRequest<{ data?: QueryChunksResponse }>(`/meeting/uploads/${uploadId}/chunks`)
      return unwrap<QueryChunksResponse>(result)
    },

    async uploadChunk(uploadId, seq, body, chunkSha256, meetingId) {
      const result = await authedRequest<{ data?: ChunkUploadResponse }>(`/meeting/uploads/${uploadId}/chunks/${seq}`, {
        method: 'PUT',
        buffer: body,
        headers: {
          'X-Chunk-SHA256': chunkSha256,
          'X-Meeting-Id': String(meetingId),
          'X-Request-Id': randomUUID(),
        },
      })
      return unwrap<ChunkUploadResponse>(result)
    },

    async completeUpload(uploadId, payload) {
      const result = await authedRequest<{ data?: CompleteUploadResponse }>(`/meeting/uploads/${uploadId}/complete`, {
        method: 'POST',
        json: payload,
        headers: { 'X-Request-Id': randomUUID() },
      })
      return unwrap<CompleteUploadResponse>(result)
    },

    async abortUpload(uploadId, meetingId, reason) {
      return authedRequest<unknown>(`/meeting/uploads/${uploadId}/abort`, {
        method: 'POST',
        json: { meetingId, reason },
      })
    },
  }
}
