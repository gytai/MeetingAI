import { describe, expect, it } from 'vitest'

import {
  expectedChunkSize,
  isChunkSizeValid,
  isFileSizeAllowed,
  selectPendingChunks,
  totalChunks,
} from '../src/shared/chunkPlan'
import { CHUNK_SIZE, MAX_FILE_BYTES } from '../src/shared/settings'

describe('totalChunks / expectedChunkSize', () => {
  it('按 4MB 分片，最后一片可以更小', () => {
    expect(totalChunks(CHUNK_SIZE + 100)).toBe(2)
    expect(totalChunks(CHUNK_SIZE)).toBe(1)
    expect(totalChunks(0)).toBe(1)
    expect(expectedChunkSize(0, CHUNK_SIZE + 100)).toBe(CHUNK_SIZE)
    expect(expectedChunkSize(1, CHUNK_SIZE + 100)).toBe(100)
    expect(expectedChunkSize(2, CHUNK_SIZE + 100)).toBe(0)
  })
})

describe('isFileSizeAllowed', () => {
  it('单文件 500MB 上限，空文件拒绝', () => {
    expect(isFileSizeAllowed(MAX_FILE_BYTES)).toBe(true)
    expect(isFileSizeAllowed(MAX_FILE_BYTES + 1)).toBe(false)
    expect(isFileSizeAllowed(0)).toBe(false)
  })
})

describe('selectPendingChunks', () => {
  const digests = ['a'.repeat(64), 'b'.repeat(64), 'c'.repeat(64)]
  const fileSize = CHUNK_SIZE * 2 + 100

  it('服务端全缺时全部补传', () => {
    expect(selectPendingChunks([], digests, fileSize)).toEqual([0, 1, 2])
  })

  it('摘要一致且片长合规的分片不重传', () => {
    const received = [
      { seq: 0, size: CHUNK_SIZE, sha256: digests[0] },
      { seq: 1, size: CHUNK_SIZE, sha256: digests[1] },
      { seq: 2, size: 100, sha256: digests[2] },
    ]
    expect(selectPendingChunks(received, digests, fileSize)).toEqual([])
  })

  it('只补传缺失或摘要不同的片段', () => {
    const received = [
      { seq: 0, size: CHUNK_SIZE, sha256: digests[0] },
      { seq: 1, size: CHUNK_SIZE, sha256: 'f'.repeat(64) },
    ]
    expect(selectPendingChunks(received, digests, fileSize)).toEqual([1, 2])
  })

  it('片长与协议不一致也重传', () => {
    const received = [{ seq: 0, size: CHUNK_SIZE - 1, sha256: digests[0] }]
    expect(selectPendingChunks(received, digests, fileSize)).toContain(0)
  })
})

describe('isChunkSizeValid', () => {
  it('非最后一片必须 4MB，最后一片按剩余长度', () => {
    expect(isChunkSizeValid(0, CHUNK_SIZE, CHUNK_SIZE + 100)).toBe(true)
    expect(isChunkSizeValid(0, CHUNK_SIZE - 1, CHUNK_SIZE + 100)).toBe(false)
    expect(isChunkSizeValid(1, 100, CHUNK_SIZE + 100)).toBe(true)
    expect(isChunkSizeValid(1, 101, CHUNK_SIZE + 100)).toBe(false)
  })
})
