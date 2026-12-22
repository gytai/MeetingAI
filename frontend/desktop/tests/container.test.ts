import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

import { generateKey, sha256Hex } from '../src/main/crypto/blockCipher'
import { RecordingReader, RecordingWriter, verifyContainer } from '../src/main/recording/container'
import { SAMPLE_RATE } from '../src/shared/recording'

function tempPath(): string {
  return join(mkdtempSync(join(tmpdir(), 'meetingai-container-')), 'recording.enc')
}

function pcm(bytes: number): Uint8Array {
  return new Uint8Array(bytes).map((_value, index) => index % 251)
}

describe('RecordingWriter / RecordingReader', () => {
  it('写入后回读一致，摘要与整文件 SHA-256 可校验', () => {
    const key = generateKey()
    const path = tempPath()
    const writer = new RecordingWriter(path, key, SAMPLE_RATE, 64)
    writer.append(pcm(200))
    const meta = writer.finalize()

    expect(meta.fileSize).toBe(44 + 200)
    expect(meta.totalChunks).toBe(Math.ceil(meta.fileSize / 64))
    expect(meta.chunkDigests).toHaveLength(meta.totalChunks)

    const reader = new RecordingReader(path, key, meta)
    const merged = new Uint8Array(meta.fileSize)
    let offset = 0
    for (let seq = 0; seq < meta.totalChunks; seq += 1) {
      const chunk = reader.readChunk(seq)
      merged.set(chunk, offset)
      offset += chunk.length
    }
    expect(sha256Hex(merged)).toBe(meta.fileSha256)
    // 明文是合法 WAV：回填了长度字段
    expect(String.fromCharCode(merged[0], merged[1], merged[2], merged[3])).toBe('RIFF')
    const dataBytes = new DataView(merged.buffer).getUint32(40, true)
    expect(dataBytes).toBe(200)

    expect(verifyContainer(path, key, meta)).toEqual({ ok: true })
  })

  it('分片被篡改时读取与校验都拒绝', () => {
    const key = generateKey()
    const path = tempPath()
    const writer = new RecordingWriter(path, key, SAMPLE_RATE, 64)
    writer.append(pcm(120))
    const meta = writer.finalize()

    const raw = readFileSync(path)
    raw[raw.length - 1] = (raw[raw.length - 1] + 1) % 256
    writeFileSync(path, raw)

    const reader = new RecordingReader(path, key, meta)
    expect(() => reader.readChunk(meta.totalChunks - 1)).toThrow()
    expect(verifyContainer(path, key, meta).ok).toBe(false)
  })

  it('文件缺失或大小不符时校验失败', () => {
    const key = generateKey()
    const path = tempPath()
    const writer = new RecordingWriter(path, key, SAMPLE_RATE, 64)
    writer.append(pcm(64))
    const meta = writer.finalize()

    const truncated = readFileSync(path).subarray(0, 10)
    writeFileSync(path, truncated)
    expect(verifyContainer(path, key, meta).ok).toBe(false)
    expect(verifyContainer(`${path}.missing`, key, meta)).toEqual({ ok: false, reason: '本地录音文件缺失' })
  })
})
