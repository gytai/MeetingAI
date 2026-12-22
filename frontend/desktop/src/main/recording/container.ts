/**
 * 录音容器：按 4MB 明文块 AES-256-GCM 加密写入文件，支持按 seq 解密读取与完整性校验。
 *
 * 明文流 = 44 字节 WAV 头 + 16 位单声道 PCM；块大小固定 4MB，最后一块可以更小。
 * 录制结束时回填 WAV 头长度字段，并回读全部分片计算逐片摘要与整文件 SHA-256，
 * 保证上传用的摘要与磁盘内容一致。
 */

import { createHash } from 'node:crypto'
import { closeSync, existsSync, mkdirSync, openSync, readSync, statSync, writeSync } from 'node:fs'
import { dirname } from 'node:path'

import {
  BlockTamperedError,
  decryptBlock,
  encryptBlock,
  frameLength,
  frameOffset,
  sha256Hex,
} from '../crypto/blockCipher'
import { expectedChunkSize, totalChunks } from '../../shared/chunkPlan'
import { CHUNK_SIZE } from '../../shared/settings'
import { SAMPLE_RATE, wavHeader } from '../../shared/recording'

/** WAV 头长度。 */
const WAV_HEADER_BYTES = 44

export interface ContainerMeta {
  /** 明文总字节数（含 WAV 头） */
  fileSize: number
  chunkSize: number
  totalChunks: number
  /** 整文件明文 SHA-256 */
  fileSha256: string
  /** 逐片明文摘要（按 seq 升序） */
  chunkDigests: string[]
}

/** 录音写入器。 */
export class RecordingWriter {
  private readonly handle: number
  private readonly key: Buffer
  private readonly chunkSize: number
  private readonly sampleRate: number
  private readonly buffer: Uint8Array
  private readonly path: string
  private buffered = 0
  private plainBytes = 0
  private written = 0
  private headerWritten = false
  private closed = false

  constructor(path: string, key: Buffer, sampleRate = SAMPLE_RATE, chunkSize = CHUNK_SIZE) {
    mkdirSync(dirname(path), { recursive: true })
    this.handle = openSync(path, 'w')
    this.path = path
    this.key = key
    this.chunkSize = chunkSize
    this.sampleRate = sampleRate
    this.buffer = new Uint8Array(chunkSize)
  }

  /** 当前明文总字节数（含未落盘缓冲）。 */
  get size(): number {
    return this.plainBytes + this.buffered
  }

  /**
   * 追加一段明文 PCM。
   *
   * @param pcm 16 位单声道 PCM
   */
  append(pcm: Uint8Array): void {
    if (!this.headerWritten) {
      // WAV 头长度字段在录制结束时回填，这里先占位写入
      this.headerWritten = true
      this.push(wavHeader(0, this.sampleRate))
    }
    this.push(pcm)
  }

  private push(bytes: Uint8Array): void {
    let offset = 0
    while (offset < bytes.length) {
      const take = Math.min(this.chunkSize - this.buffered, bytes.length - offset)
      this.buffer.set(bytes.subarray(offset, offset + take), this.buffered)
      this.buffered += take
      offset += take
      if (this.buffered === this.chunkSize) this.flushChunk()
    }
  }

  private flushChunk(): void {
    if (this.buffered === 0) return
    const plain = this.buffer.subarray(0, this.buffered)
    const frame = encryptBlock(this.key, plain)
    writeSync(this.handle, frame, 0, frame.length, this.written)
    this.written += frame.length
    this.plainBytes += this.buffered
    this.buffered = 0
  }

  /**
   * 结束录制：回填 WAV 头、回读全部分片计算摘要。
   *
   * @returns 容器元数据
   */
  finalize(): ContainerMeta {
    if (!this.headerWritten) this.append(new Uint8Array(0))
    this.flushChunk()
    closeSync(this.handle)
    this.closed = true
    const fileSize = this.plainBytes
    const meta = {
      fileSize,
      chunkSize: this.chunkSize,
      totalChunks: totalChunks(fileSize, this.chunkSize),
      fileSha256: '',
      chunkDigests: [] as string[],
    }
    return patchAndHash(this.path, this.key, meta)
  }

  /** 中止录制（丢弃未完成数据）。 */
  abort(): void {
    if (this.closed) return
    this.closed = true
    try {
      closeSync(this.handle)
    } catch {
      // 句柄已关闭
    }
  }
}

/**
 * 回填 WAV 头并回读全部分片计算摘要。
 *
 * @param path 容器路径
 * @param key 密钥
 * @param meta 基础元数据（fileSize/chunkSize/totalChunks）
 * @returns 完整元数据
 */
function patchAndHash(
  path: string,
  key: Buffer,
  meta: { fileSize: number; chunkSize: number; totalChunks: number },
): ContainerMeta {
  const handle = openSync(path, 'r+')
  try {
    if (meta.fileSize >= WAV_HEADER_BYTES) {
      const length = frameLength(0, meta.chunkSize, meta.fileSize)
      const frame = Buffer.alloc(length)
      readSync(handle, frame, 0, length, 0)
      const plain = Buffer.from(decryptBlock(key, frame, expectedChunkSize(0, meta.fileSize, meta.chunkSize)))
      const header = wavHeader(meta.fileSize - WAV_HEADER_BYTES, SAMPLE_RATE)
      plain.set(header, 0)
      const patched = encryptBlock(key, plain)
      writeSync(handle, patched, 0, patched.length, 0)
    }

    const whole = createHash('sha256')
    const chunkDigests: string[] = []
    for (let seq = 0; seq < meta.totalChunks; seq += 1) {
      const plainSize = expectedChunkSize(seq, meta.fileSize, meta.chunkSize)
      if (plainSize <= 0) break
      const length = frameLength(seq, meta.chunkSize, meta.fileSize)
      const frame = Buffer.alloc(length)
      const offset = frameOffset(seq, meta.chunkSize, meta.fileSize)
      readSync(handle, frame, 0, length, offset)
      const plain = decryptBlock(key, frame, plainSize)
      chunkDigests.push(sha256Hex(plain))
      whole.update(Buffer.from(plain))
    }
    return { ...meta, fileSha256: whole.digest('hex'), chunkDigests }
  } finally {
    closeSync(handle)
  }
}

/** 录音读取器：按 seq 解密读取分片并校验摘要。 */
export class RecordingReader {
  constructor(
    private readonly path: string,
    private readonly key: Buffer,
    private readonly meta: { fileSize: number; chunkSize: number; chunkDigests: string[] },
  ) {}

  /** 本地文件是否仍存在。 */
  exists(): boolean {
    return existsSync(this.path)
  }

  /** 本地密文文件字节数。 */
  encryptedSize(): number {
    return this.exists() ? statSync(this.path).size : 0
  }

  /**
   * 读取并解密一个分片。
   *
   * @param seq 分片序号
   * @returns 明文分片
   * @throws Error 文件缺失、读取不完整、解密失败或摘要不一致
   */
  readChunk(seq: number): Uint8Array {
    if (!this.exists()) throw new Error('本地录音文件缺失')
    const plainSize = expectedChunkSize(seq, this.meta.fileSize, this.meta.chunkSize)
    if (plainSize <= 0) throw new Error(`分片 ${seq} 超出文件范围`)
    const length = frameLength(seq, this.meta.chunkSize, this.meta.fileSize)
    const offset = frameOffset(seq, this.meta.chunkSize, this.meta.fileSize)
    const frame = Buffer.alloc(length)
    const handle = openSync(this.path, 'r')
    try {
      const read = readSync(handle, frame, 0, length, offset)
      if (read !== length) throw new Error(`分片 ${seq} 读取不完整`)
    } finally {
      closeSync(handle)
    }
    let plain: Uint8Array
    try {
      plain = decryptBlock(this.key, frame, plainSize)
    } catch (error) {
      if (error instanceof BlockTamperedError) throw error
      throw new Error(`分片 ${seq} 解密失败`)
    }
    const expected = this.meta.chunkDigests[seq]
    if (expected && sha256Hex(plain) !== expected) {
      throw new Error(`分片 ${seq} 本地摘要与登记不一致`)
    }
    return plain
  }
}


export interface ContainerVerification {
  ok: boolean
  reason?: string
}

/**
 * 校验本地容器完整性：密文大小与逐片摘要、整文件 SHA-256。
 *
 * 不一致时调用方应把该条标记为受保护并提示重新录制，绝不删除本地文件。
 *
 * @param path 容器路径
 * @param key 密钥
 * @param meta 容器元数据
 * @returns 校验结果
 */
export function verifyContainer(
  path: string,
  key: Buffer,
  meta: { fileSize: number; chunkSize: number; totalChunks: number; fileSha256: string; chunkDigests: string[] },
): ContainerVerification {
  if (!existsSync(path)) return { ok: false, reason: '本地录音文件缺失' }
  const expectedEncrypted = Array.from({ length: meta.totalChunks }, (_item, seq) =>
    frameLength(seq, meta.chunkSize, meta.fileSize),
  ).reduce((sum, length) => sum + length, 0)
  const actual = statSync(path).size
  if (actual !== expectedEncrypted) {
    return { ok: false, reason: `本地文件大小不符（期望 ${expectedEncrypted}，实际 ${actual}）` }
  }

  const whole = createHash('sha256')
  const handle = openSync(path, 'r')
  try {
    for (let seq = 0; seq < meta.totalChunks; seq += 1) {
      const plainSize = expectedChunkSize(seq, meta.fileSize, meta.chunkSize)
      if (plainSize <= 0) break
      const length = frameLength(seq, meta.chunkSize, meta.fileSize)
      const frame = Buffer.alloc(length)
      readSync(handle, frame, 0, length, frameOffset(seq, meta.chunkSize, meta.fileSize))
      const plain = decryptBlock(key, frame, plainSize)
      const digest = sha256Hex(plain)
      const expected = meta.chunkDigests[seq]
      if (expected && digest !== expected) {
        return { ok: false, reason: `分片 ${seq} 摘要与登记不一致` }
      }
      whole.update(Buffer.from(plain))
    }
  } catch (error) {
    return { ok: false, reason: error instanceof Error ? error.message : '本地文件解密失败' }
  } finally {
    closeSync(handle)
  }

  const fileSha = whole.digest('hex')
  if (meta.fileSha256 && fileSha !== meta.fileSha256) {
    return { ok: false, reason: '整文件 SHA-256 与登记不一致' }
  }
  return { ok: true }
}
