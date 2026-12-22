/**
 * 连接测试：探测服务端可达性、传输加密策略与版本兼容性。
 *
 * 使用公开接口 /transport/crypto/frontend-config（协议排除加密路径），
 * 不需要登录态，也不虚构版本接口。
 */

import { requestRaw } from './http'
import { classifyNetworkError, describeError, errorText } from '../shared/errors'
import { normalizeServer } from '../shared/serverUrl'
import type { ConnectionTestResult } from '../shared/types'

interface TransportConfig {
  transportCryptoEnabled?: boolean
  transportCryptoMode?: string
  transportCryptoActive?: boolean
  requiredPaths?: string[]
  enabledPaths?: string[]
}

/** 桌面端会访问的接口前缀，用于判断是否落在强制加密路径内。 */
const CLIENT_PATH_PREFIXES = ['/login', '/getInfo', '/meeting', '/transport/crypto']

/**
 * 测试服务器连接。
 *
 * @param serverAddress 服务器地址
 * @param apiPrefix 接口前缀
 * @returns 连接测试结果
 */
export async function testConnection(serverAddress: string, apiPrefix = ''): Promise<ConnectionTestResult> {
  const fail = (kind: ConnectionTestResult['kind'], message: string): ConnectionTestResult => ({
    ok: false,
    kind,
    message,
    transportCryptoMode: null,
    transportCryptoActive: false,
  })

  let server
  try {
    server = normalizeServer(serverAddress, apiPrefix)
  } catch (error) {
    return fail('client', error instanceof Error ? error.message : '服务器地址不合法')
  }

  let raw
  try {
    raw = await requestRaw(server, { path: '/transport/crypto/frontend-config', timeoutMs: 8000 })
  } catch (error) {
    const kind = classifyNetworkError(error)
    return fail(kind, describeError(kind, errorText(error).slice(0, 160)))
  }

  if (raw.status === 401) {
    return fail('auth', describeError('auth', '该地址需要登录后才能访问，请核对服务器地址或网关配置'))
  }
  if (raw.status === 403) {
    return fail('forbidden', describeError('forbidden', '当前账号无权访问该地址'))
  }
  if (raw.status === 404 || raw.status === 405) {
    return fail('version', describeError('version', '该地址不是 MeetingAI 服务端或版本过旧'))
  }
  if (raw.status >= 500) {
    return fail('server', describeError('server', `HTTP ${raw.status}`))
  }
  if (raw.encrypted) {
    return fail('version', describeError('version', '服务端要求传输层加密，桌面端当前版本不支持'))
  }

  const envelope = typeof raw.body === 'object' && raw.body !== null ? (raw.body as { data?: TransportConfig }) : null
  const config = envelope?.data
  if (!config || typeof config !== 'object') {
    return fail('version', describeError('version', '服务端未返回可识别的传输配置'))
  }

  const mode = String(config.transportCryptoMode || 'off')
  const active = Boolean(config.transportCryptoActive)
  const required = Array.isArray(config.requiredPaths) ? config.requiredPaths : []
  const mustEncrypt = required.some((path) => CLIENT_PATH_PREFIXES.some((prefix) => path.startsWith(prefix)))

  if (mode === 'required' || mustEncrypt) {
    return {
      ok: false,
      kind: 'version',
      message: describeError('version', '服务端要求传输层加密，桌面端当前版本不支持'),
      transportCryptoMode: mode,
      transportCryptoActive: active,
    }
  }

  return {
    ok: true,
    kind: null,
    message: '连接正常',
    transportCryptoMode: mode,
    transportCryptoActive: active,
  }
}
