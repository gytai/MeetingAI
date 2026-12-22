/**
 * 登录凭据存储：Electron safeStorage（macOS Keychain / Windows DPAPI）。
 *
 * 键为「服务器地址 + 接口前缀 + 账号」，值是 safeStorage 加密后的密文（base64）。
 * 不写明文 cookie、不写 localStorage、不写日志。内存中只保留当前会话所需的 token。
 */

import { app, safeStorage } from 'electron'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

import { credentialKey, type NormalizedServer } from '../shared/serverUrl'

type CipherStore = Record<string, string>

let store: CipherStore | null = null

function storePath(): string {
  return join(app.getPath('userData'), 'credentials.json')
}

function loadStore(): CipherStore {
  if (store) return store
  const path = storePath()
  let parsed: unknown = {}
  if (existsSync(path)) {
    try {
      parsed = JSON.parse(readFileSync(path, 'utf-8'))
    } catch {
      parsed = {}
    }
  }
  store = typeof parsed === 'object' && parsed !== null ? (parsed as CipherStore) : {}
  return store
}

function persist(next: CipherStore): void {
  const path = storePath()
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, JSON.stringify(next, null, 2), 'utf-8')
  store = next
}

/**
 * safeStorage 是否可用（Linux 无密钥环等场景会返回 false）。
 *
 * @returns 是否可加密存储
 */
export function isSecureStorageAvailable(): boolean {
  return safeStorage.isEncryptionAvailable()
}

/**
 * 保存 token。
 *
 * @param server 规范化服务器配置
 * @param account 登录账号
 * @param token JWT
 * @throws Error 系统凭据库不可用时拒绝保存，不落明文
 */
export function saveToken(server: NormalizedServer, account: string, token: string): void {
  if (!isSecureStorageAvailable()) {
    throw new Error('系统凭据库不可用，桌面端拒绝以明文保存登录凭据')
  }
  const next = { ...loadStore() }
  next[credentialKey(server, account)] = safeStorage.encryptString(token).toString('base64')
  persist(next)
}

/**
 * 读取 token。
 *
 * @param server 规范化服务器配置
 * @param account 登录账号
 * @returns token；不存在或解密失败时返回 null
 */
export function loadToken(server: NormalizedServer, account: string): string | null {
  if (!isSecureStorageAvailable()) return null
  const cipher = loadStore()[credentialKey(server, account)]
  if (!cipher) return null
  try {
    return safeStorage.decryptString(Buffer.from(cipher, 'base64'))
  } catch {
    return null
  }
}

/**
 * 删除指定账号的 token（退出登录时调用）。
 *
 * @param server 规范化服务器配置
 * @param account 登录账号
 */
export function clearToken(server: NormalizedServer, account: string): void {
  const next = { ...loadStore() }
  delete next[credentialKey(server, account)]
  persist(next)
}

/**
 * 列出已保存凭据的账号（仅键名，不含 token）。
 *
 * @param server 规范化服务器配置
 * @returns 该服务器下已保存凭据的账号列表
 */
export function listAccounts(server: NormalizedServer): string[] {
  const prefix = `${server.baseUrl}${server.apiPrefix}::`
  return Object.keys(loadStore())
    .filter((key) => key.startsWith(prefix))
    .map((key) => key.slice(prefix.length))
}
