/**
 * 录音本地加密块（AES-256-GCM）。
 *
 * 录音文件按 4MB 明文块加密落盘，每块独立 IV 与认证标签，便于按 seq 随机读取与断点续传。
 * 只依赖 node:crypto，不依赖 Electron，便于单测。
 */

import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto'

/** GCM IV 长度（字节）。 */
export const IV_BYTES = 12
/** GCM 认证标签长度（字节）。 */
export const TAG_BYTES = 16
/** 帧头长度：IV + Tag。 */
export const FRAME_HEADER_BYTES = IV_BYTES + TAG_BYTES
/** 密钥长度（字节）。 */
export const KEY_BYTES = 32

export class BlockTamperedError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'BlockTamperedError'
  }
}

/**
 * 生成随机密钥。
 *
 * @returns 32 字节密钥
 */
export function generateKey(): Buffer {
  return randomBytes(KEY_BYTES)
}

/**
 * 计算明文 SHA-256（小写 hex）。
 *
 * @param data 明文
 * @returns 摘要
 */
export function sha256Hex(data: Uint8Array): string {
  return createHash('sha256').update(data).digest('hex')
}

/**
 * 加密一个明文块。
 *
 * @param key 32 字节密钥
 * @param plain 明文块
 * @returns 帧：IV(12) + Tag(16) + 密文
 */
export function encryptBlock(key: Buffer, plain: Uint8Array): Buffer {
  const iv = randomBytes(IV_BYTES)
  const cipher = createCipheriv('aes-256-gcm', key, iv)
  const encrypted = Buffer.concat([cipher.update(Buffer.from(plain)), cipher.final()])
  const tag = cipher.getAuthTag()
  return Buffer.concat([iv, tag, encrypted])
}

/**
 * 解密一个帧。
 *
 * @param key 32 字节密钥
 * @param frame 帧：IV(12) + Tag(16) + 密文
 * @param plainSize 期望的明文长度
 * @returns 明文块
 * @throws BlockTamperedError 帧长度不符或认证失败
 */
export function decryptBlock(key: Buffer, frame: Buffer, plainSize: number): Uint8Array {
  if (frame.length !== FRAME_HEADER_BYTES + plainSize) {
    throw new BlockTamperedError(`分片帧长度不符：期望 ${FRAME_HEADER_BYTES + plainSize}，实际 ${frame.length}`)
  }
  const iv = frame.subarray(0, IV_BYTES)
  const tag = frame.subarray(IV_BYTES, FRAME_HEADER_BYTES)
  const body = frame.subarray(FRAME_HEADER_BYTES)
  try {
    const decipher = createDecipheriv('aes-256-gcm', key, iv)
    decipher.setAuthTag(tag)
    return Buffer.concat([decipher.update(body), decipher.final()])
  } catch {
    throw new BlockTamperedError('分片帧认证失败，本地文件可能被篡改')
  }
}

/**
 * 计算帧在文件中的字节偏移。
 *
 * @param seq 分片序号
 * @param chunkSize 分片明文大小
 * @param fileSize 文件明文总大小
 * @returns 帧起始偏移
 */
export function frameOffset(seq: number, chunkSize: number, fileSize: number): number {
  let offset = 0
  for (let index = 0; index < seq; index += 1) {
    offset += FRAME_HEADER_BYTES + Math.min(chunkSize, Math.max(0, fileSize - index * chunkSize))
  }
  return offset
}

/**
 * 计算某一片的帧长度。
 *
 * @param seq 分片序号
 * @param chunkSize 分片明文大小
 * @param fileSize 文件明文总大小
 * @returns 帧字节数
 */
export function frameLength(seq: number, chunkSize: number, fileSize: number): number {
  const plainSize = Math.min(chunkSize, Math.max(0, fileSize - seq * chunkSize))
  return FRAME_HEADER_BYTES + plainSize
}
