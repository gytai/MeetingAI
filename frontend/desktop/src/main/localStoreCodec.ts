/**
 * 本地存储编解码（纯函数，便于单测）。
 *
 * 协议 6.1 要求本地数据「写入受保护的本地数据库或加密文件」：
 * 系统凭据库可用时用 Electron safeStorage 加密整体 JSON，磁盘上不落明文；
 * 不可用时退回明文并在文件里标记 degraded，由界面提示风险。
 */

export interface SecureCodec {
  available: boolean
  encrypt(plain: string): string
  decrypt(cipher: string): string
}

interface StoredFile {
  v: 1
  encrypted: boolean
  degraded?: boolean
  payload: string
}

/**
 * 编码为落盘文本。
 *
 * @param data 任意可序列化数据
 * @param codec 安全编解码器
 * @returns 落盘文本
 */
export function encodeStore(data: unknown, codec: SecureCodec): string {
  const plain = JSON.stringify(data)
  if (codec.available) {
    const stored: StoredFile = { v: 1, encrypted: true, payload: codec.encrypt(plain) }
    return JSON.stringify(stored)
  }
  const stored: StoredFile = { v: 1, encrypted: false, degraded: true, payload: plain }
  return JSON.stringify(stored)
}

/**
 * 解码落盘文本。
 *
 * @param text 落盘文本
 * @param codec 安全编解码器
 * @returns 解析后的数据；无法解析时返回 null
 */
export function decodeStore(text: string, codec: SecureCodec): unknown {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return null
  }
  if (typeof parsed !== 'object' || parsed === null) return null
  const stored = parsed as Partial<StoredFile>
  if (stored.v !== 1 || typeof stored.payload !== 'string') {
    // 兼容历史明文 JSON（未包裹 v/payload）
    return parsed
  }
  if (!stored.encrypted) {
    try {
      return JSON.parse(stored.payload)
    } catch {
      return null
    }
  }
  if (!codec.available) return null
  try {
    return JSON.parse(codec.decrypt(stored.payload))
  } catch {
    return null
  }
}

/**
 * 判断落盘文件是否为降级明文。
 *
 * @param text 落盘文本
 * @returns 是否明文降级
 */
export function isDegradedStore(text: string): boolean {
  try {
    const parsed = JSON.parse(text) as Partial<StoredFile>
    return parsed?.v === 1 && parsed.encrypted === false
  } catch {
    return false
  }
}
