import { describe, expect, it, vi } from 'vitest'

import { uploadRecording } from '../src/main/upload/uploader'
import type { UploadJob, UploadStore, UploadTransport } from '../src/main/upload/transport'
import { sha256Hex } from '../src/main/crypto/blockCipher'
import type { ApiResult, ErrorKind } from '../src/shared/types'

const CHUNK = 4
const CHUNKS = [new Uint8Array([1, 2, 3, 4]), new Uint8Array([5, 6])]
const DIGESTS = CHUNKS.map((chunk) => sha256Hex(chunk))
const FILE_SHA = sha256Hex(new Uint8Array([1, 2, 3, 4, 5, 6]))

function makeJob(overrides: Partial<UploadJob> = {}): UploadJob {
  return {
    localRecordingId: 'rec_local_1',
    localMeetingId: 'local_mtg_1',
    serverMeetingId: 100,
    uploadId: null,
    uploadAttempt: 0,
    fileName: '周会.wav',
    contentType: 'audio/wav',
    fileSize: 6,
    fileSha256: FILE_SHA,
    chunkSize: CHUNK,
    totalChunks: 2,
    chunkDigests: DIGESTS,
    title: '数据工程部周会',
    description: '',
    seriesKey: '',
    attempts: 0,
    ...overrides,
  }
}

function makeStore(): UploadStore & { patches: Record<string, unknown>[]; mappings: [string, number][] } {
  const patches: Record<string, unknown>[] = []
  const mappings: [string, number][] = []
  return {
    patches,
    mappings,
    getJob: () => null,
    patchJob: (_id, patch) => {
      patches.push(patch as Record<string, unknown>)
    },
    saveMeetingMapping: (localMeetingId, serverMeetingId) => {
      mappings.push([localMeetingId, serverMeetingId])
    },
  }
}

const reader = {
  readChunk: async (seq: number) => CHUNKS[seq],
}

function ok<T>(data: T): ApiResult<T> {
  return { ok: true, data }
}

function err(kind: ErrorKind, message: string, status: number | null = 200): ApiResult<never> {
  return { ok: false, kind, message, status, code: 500 }
}

function baseTransport(overrides: Partial<UploadTransport> = {}): UploadTransport {
  return {
    findMeetingByIdempotencyKey: async () => ok({ meetingId: null }),
    createMeeting: async () => ok({ meetingId: 100 }),
    initUpload: async () => ok({ uploadId: 'upl_1', meetingId: 100, chunkSize: CHUNK, totalChunks: 2, receivedChunks: [] }),
    queryChunks: async () => ok({ uploadId: 'upl_1', status: 'uploading', receivedChunks: [] }),
    uploadChunk: async () => ok({ uploadId: 'upl_1', chunk: { seq: 0, size: CHUNK, sha256: DIGESTS[0] } }),
    completeUpload: async () => ok({ uploadId: 'upl_1', status: 'completed', transcriptionJobId: 'trn_1' }),
    abortUpload: async () => ok(null),
    ...overrides,
  }
}

describe('uploadRecording', () => {
  it('断点续传：只补传缺失或摘要不同的分片', async () => {
    const uploaded: number[] = []
    const store = makeStore()
    const transport = baseTransport({
      initUpload: async () =>
        ok({
          uploadId: 'upl_1',
          meetingId: 100,
          chunkSize: CHUNK,
          totalChunks: 2,
          receivedChunks: [],
        }),
      // 协议 6.2：断点恢复以显式 queryChunks 结果为准；服务端已有 seq 0 且摘要一致，只缺 seq 1
      queryChunks: async () =>
        ok({ uploadId: 'upl_1', status: 'uploading', receivedChunks: [{ seq: 0, size: CHUNK, sha256: DIGESTS[0] }] }),
      uploadChunk: async (_id, seq) => {
        uploaded.push(seq)
        return ok({ uploadId: 'upl_1', chunk: { seq, size: CHUNKS[seq].length, sha256: DIGESTS[seq] } })
      },
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(uploaded).toEqual([1])
    expect(store.patches.some((patch) => patch.state === 'completed')).toBe(true)
  })

  it('未建会时先按幂等键反查，未命中再带同一键建会并保存映射', async () => {
    const store = makeStore()
    const createMeeting = vi.fn(async () => ok({ meetingId: 555 }))
    const transport = baseTransport({ createMeeting })

    const outcome = await uploadRecording(makeJob({ serverMeetingId: null }), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(createMeeting).toHaveBeenCalledTimes(1)
    expect(store.mappings).toEqual([['local_mtg_1', 555]])
  })

  it('init 命中已存在映射时不重复建会', async () => {
    const store = makeStore()
    const createMeeting = vi.fn(async () => ok({ meetingId: 999 }))
    const transport = baseTransport({
      findMeetingByIdempotencyKey: async () => ok({ meetingId: 777 }),
      createMeeting,
    })

    const outcome = await uploadRecording(makeJob({ serverMeetingId: null }), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(createMeeting).not.toHaveBeenCalled()
    expect(store.mappings).toEqual([['local_mtg_1', 777]])
  })

  it('410 UPLOAD_EXPIRED 时保留原件并换新幂等键重建会话', async () => {
    const store = makeStore()
    const keys: string[] = []
    let call = 0
    const transport = baseTransport({
      initUpload: async (_meetingId, _payload, idempotencyKey) => {
        keys.push(idempotencyKey)
        call += 1
        if (call === 1) return err('expired', 'UPLOAD_EXPIRED：上传会话已过期', 410)
        return ok({ uploadId: 'upl_2', meetingId: 100, chunkSize: CHUNK, totalChunks: 2, receivedChunks: [] })
      },
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(keys).toEqual(['rec_local_1', 'rec_local_1#1'])
    expect(store.patches.some((patch) => patch.uploadAttempt === 1)).toBe(true)
  })

  it('401 暂停队列且不删除本地数据，重新登录后可续传完成', async () => {
    const store = makeStore()
    let paused = true
    const transport = baseTransport({
      initUpload: async () => {
        if (paused) return err('auth', '登录已过期', 401)
        return ok({ uploadId: 'upl_after_login', meetingId: 100, chunkSize: CHUNK, totalChunks: 2, receivedChunks: [] })
      },
    })

    const first = await uploadRecording(makeJob(), { transport, store, reader })
    expect(first.state).toBe('auth_paused')
    expect(store.patches.some((patch) => patch.state === 'auth_paused')).toBe(true)
    expect(store.patches.some((patch) => 'uploadId' in patch && patch.uploadId === null)).toBe(false)

    // 重新登录后同一任务可继续并完成
    paused = false
    const second = await uploadRecording(makeJob(), { transport, store, reader })
    expect(second.state).toBe('completed')
  })

  it('分片阶段 410 时换新的上传会话幂等键重建，建会幂等键不变', async () => {
    const store = makeStore()
    const keys: string[] = []
    let chunkCall = 0
    const transport = baseTransport({
      initUpload: async (_meetingId, _payload, idempotencyKey) => {
        keys.push(idempotencyKey)
        return ok({
          uploadId: `upl_${keys.length}`,
          meetingId: 100,
          chunkSize: CHUNK,
          totalChunks: 2,
          receivedChunks: [],
        })
      },
      uploadChunk: async (_id, seq) => {
        chunkCall += 1
        if (chunkCall === 1) return err('expired', 'UPLOAD_EXPIRED：上传会话已过期', 410)
        return ok({ uploadId: 'upl_x', chunk: { seq, size: CHUNKS[seq].length, sha256: DIGESTS[seq] } })
      },
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(keys).toEqual(['rec_local_1', 'rec_local_1#1'])
    // 建会幂等键始终是 localMeetingId，不随上传会话重建变化
    expect(store.mappings).toEqual([])
  })

  it('429 遵守 Retry-After 进入退避等待', async () => {
    const store = makeStore()
    const transport = baseTransport({
      uploadChunk: async () => ({ ...err('server', '限流', 429), retryAfterMs: 12000 }),
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('retry_wait')
    expect(outcome.delayMs).toBe(12000)
  })

  it('complete 返回 UPLOAD_INCOMPLETE 时回到 query 只补传缺失分片', async () => {
    const store = makeStore()
    const uploaded: number[] = []
    let completeCalls = 0
    const transport = baseTransport({
      queryChunks: async () => ok({ uploadId: 'upl_1', status: 'uploading', receivedChunks: [{ seq: 0, size: CHUNK, sha256: DIGESTS[0] }] }),
      uploadChunk: async (_id, seq) => {
        uploaded.push(seq)
        return ok({ uploadId: 'upl_1', chunk: { seq, size: CHUNKS[seq].length, sha256: DIGESTS[seq] } })
      },
      completeUpload: async () => {
        completeCalls += 1
        if (completeCalls === 1) return err('client', 'UPLOAD_INCOMPLETE：缺少分片 [1]')
        return ok({ uploadId: 'upl_1', status: 'completed', transcriptionJobId: 'trn_1' })
      },
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(completeCalls).toBe(2)
    // 显式 queryChunks 起步即只缺 seq 1；complete 失败回 query 后仍只补 seq 1
    expect(uploaded).toEqual([1, 1])
  })

  it('分片摘要不符时重读本地分片重传一次', async () => {
    const store = makeStore()
    let attempts = 0
    const transport = baseTransport({
      uploadChunk: async (_id, seq) => {
        attempts += 1
        if (attempts === 1) return err('client', 'CHUNK_HASH_MISMATCH：分片 0 校验失败')
        return ok({ uploadId: 'upl_1', chunk: { seq, size: CHUNKS[seq].length, sha256: DIGESTS[seq] } })
      },
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('completed')
    expect(attempts).toBeGreaterThan(1)
  })

  it('整文件摘要不符时保护本地原件并停止该条', async () => {
    const store = makeStore()
    const transport = baseTransport({
      completeUpload: async () => err('client', 'FILE_HASH_MISMATCH：整文件校验失败'),
    })

    const outcome = await uploadRecording(makeJob(), { transport, store, reader })
    expect(outcome.state).toBe('failed')
    expect(store.patches.some((patch) => patch.state === 'protected')).toBe(true)
  })

  it('本地分片读取失败时保护现场，不删除任何数据', async () => {
    const store = makeStore()
    const outcome = await uploadRecording(makeJob(), {
      transport: baseTransport(),
      store,
      reader: {
        readChunk: async () => {
          throw new Error('本地录音文件缺失')
        },
      },
    })
    expect(outcome.state).toBe('failed')
    expect(store.patches.some((patch) => patch.state === 'protected')).toBe(true)
  })
})
