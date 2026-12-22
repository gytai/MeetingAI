import { describe, expect, it } from 'vitest'

import {
  BlockTamperedError,
  decryptBlock,
  encryptBlock,
  frameLength,
  frameOffset,
  generateKey,
  sha256Hex,
} from '../src/main/crypto/blockCipher'

describe('blockCipher', () => {
  const key = generateKey()

  it('加解密往返一致', () => {
    const plain = new Uint8Array([1, 2, 3, 4, 5])
    const frame = encryptBlock(key, plain)
    expect(frame.length).toBe(28 + plain.length)
    expect(Array.from(decryptBlock(key, frame, plain.length))).toEqual(Array.from(plain))
  })

  it('密文被篡改时认证失败', () => {
    const plain = new Uint8Array(64).fill(7)
    const frame = encryptBlock(key, plain)
    frame[frame.length - 1] = (frame[frame.length - 1] + 1) % 256
    expect(() => decryptBlock(key, frame, plain.length)).toThrow(BlockTamperedError)
  })

  it('帧长度不符时拒绝', () => {
    const frame = encryptBlock(key, new Uint8Array(8))
    expect(() => decryptBlock(key, frame, 16)).toThrow(BlockTamperedError)
  })

  it('换密钥无法解密', () => {
    const frame = encryptBlock(key, new Uint8Array(8))
    expect(() => decryptBlock(generateKey(), frame, 8)).toThrow(BlockTamperedError)
  })

  it('帧偏移与长度按分片序号累加', () => {
    const chunkSize = 4
    const fileSize = 10 // 4 + 4 + 2
    expect(frameOffset(0, chunkSize, fileSize)).toBe(0)
    expect(frameLength(0, chunkSize, fileSize)).toBe(28 + 4)
    expect(frameOffset(1, chunkSize, fileSize)).toBe(32)
    expect(frameLength(2, chunkSize, fileSize)).toBe(28 + 2)
  })

  it('摘要为小写 hex', () => {
    expect(sha256Hex(new Uint8Array([1]))).toMatch(/^[0-9a-f]{64}$/)
  })
})
