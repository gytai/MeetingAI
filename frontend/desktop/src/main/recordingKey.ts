/**
 * 录音加密密钥管理。
 *
 * 密钥本身用 Electron safeStorage（macOS Keychain / Windows DPAPI）保护后落盘，
 * 不写明文。safeStorage 不可用时退回 0600 权限的本地密钥文件，并在状态中标记降级。
 */

import { app, safeStorage } from 'electron'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

import { generateKey, KEY_BYTES } from './crypto/blockCipher'

let cachedKey: Buffer | null = null
let degraded = false

function keyPath(): string {
  return join(app.getPath('userData'), 'recording-key.json')
}

interface StoredKey {
  /** safeStorage 加密后的 base64 */
  cipher?: string
  /** 降级模式下的明文 base64（仅 0600 权限文件） */
  plain?: string
}

/**
 * 读取或创建录音加密密钥。
 *
 * @returns 32 字节密钥
 */
export function getRecordingKey(): Buffer {
  if (cachedKey) return cachedKey
  const path = keyPath()
  let stored: StoredKey | null = null
  if (existsSync(path)) {
    try {
      stored = JSON.parse(readFileSync(path, 'utf-8')) as StoredKey
    } catch {
      stored = null
    }
  }

  if (stored?.cipher && safeStorage.isEncryptionAvailable()) {
    try {
      const key = safeStorage.decryptString(Buffer.from(stored.cipher, 'base64'))
      if (key.length === KEY_BYTES) {
        cachedKey = Buffer.from(key)
        return cachedKey
      }
    } catch {
      // 密钥损坏时重新生成，历史录音将无法解密，界面会提示重新录制
    }
  }
  if (stored?.plain) {
    const key = Buffer.from(stored.plain, 'base64')
    if (key.length === KEY_BYTES) {
      cachedKey = key
      degraded = true
      return cachedKey
    }
  }

  const key = generateKey()
  mkdirSync(dirname(path), { recursive: true })
  if (safeStorage.isEncryptionAvailable()) {
    writeFileSync(path, JSON.stringify({ cipher: safeStorage.encryptString(key.toString('base64')).toString('base64') }), {
      encoding: 'utf-8',
      mode: 0o600,
    })
    degraded = false
  } else {
    writeFileSync(path, JSON.stringify({ plain: key.toString('base64') }), { encoding: 'utf-8', mode: 0o600 })
    degraded = true
  }
  cachedKey = key
  return cachedKey
}

/**
 * 密钥是否处于降级模式（系统凭据库不可用）。
 *
 * @returns 是否降级
 */
export function isKeyDegraded(): boolean {
  getRecordingKey()
  return degraded
}
