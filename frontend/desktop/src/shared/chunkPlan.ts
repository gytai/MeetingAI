/**
 * 分片规划与断点续传选择（纯函数，便于单测）。
 *
 * 与服务端同一口径：4MB 分片、seq 从 0 递增、最后一片可以更小；
 * 单文件 500MB 上限，同一会议可多段且不设累计上限。
 */

import { CHUNK_SIZE, MAX_FILE_BYTES } from './settings'

/** 服务端已收分片。 */
export interface ReceivedChunk {
  seq: number
  size: number
  sha256: string
  receivedAt?: string | null
}

export interface ChunkPlan {
  totalChunks: number
  chunkSize: number
}

/**
 * 计算分片总数。
 *
 * @param fileSize 文件字节数
 * @param chunkSize 分片大小
 * @returns 分片总数（至少 1）
 */
export function totalChunks(fileSize: number, chunkSize = CHUNK_SIZE): number {
  if (fileSize <= 0) return 1
  return Math.max(1, Math.ceil(fileSize / chunkSize))
}

/**
 * 计算某一片的期望长度。
 *
 * @param seq 分片序号
 * @param fileSize 文件字节数
 * @param chunkSize 分片大小
 * @returns 该片期望字节数
 */
export function expectedChunkSize(seq: number, fileSize: number, chunkSize = CHUNK_SIZE): number {
  const start = seq * chunkSize
  const remain = fileSize - start
  if (remain <= 0) return 0
  return Math.min(chunkSize, remain)
}

/**
 * 校验单文件大小是否在协议上限内。
 *
 * @param fileSize 文件字节数
 * @returns 是否允许上传
 */
export function isFileSizeAllowed(fileSize: number): boolean {
  return fileSize > 0 && fileSize <= MAX_FILE_BYTES
}

/**
 * 按服务端已收分片与本地摘要，选出需要补传的分片序号。
 *
 * 只补传缺失或摘要不同的片段；服务端摘要与本地一致的不重传。
 *
 * @param received 服务端已收分片
 * @param localDigests 本地逐片摘要（按 seq 升序）
 * @param fileSize 文件字节数
 * @param chunkSize 分片大小
 * @returns 需要上传的 seq 列表（升序）
 */
export function selectPendingChunks(
  received: ReceivedChunk[],
  localDigests: string[],
  fileSize: number,
  chunkSize = CHUNK_SIZE,
): number[] {
  const total = totalChunks(fileSize, chunkSize)
  const receivedMap = new Map<number, ReceivedChunk>()
  for (const item of received) receivedMap.set(item.seq, item)

  const pending: number[] = []
  for (let seq = 0; seq < total; seq += 1) {
    const hit = receivedMap.get(seq)
    const local = localDigests[seq]
    if (!hit) {
      pending.push(seq)
      continue
    }
    if (!local || hit.sha256.toLowerCase() !== local.toLowerCase()) pending.push(seq)
    else if (hit.size !== expectedChunkSize(seq, fileSize, chunkSize)) pending.push(seq)
  }
  return pending
}

/**
 * 校验本地分片长度是否与协议一致。
 *
 * @param seq 分片序号
 * @param size 实际字节数
 * @param fileSize 文件字节数
 * @param chunkSize 分片大小
 * @returns 是否一致
 */
export function isChunkSizeValid(seq: number, size: number, fileSize: number, chunkSize = CHUNK_SIZE): boolean {
  return size === expectedChunkSize(seq, fileSize, chunkSize)
}
