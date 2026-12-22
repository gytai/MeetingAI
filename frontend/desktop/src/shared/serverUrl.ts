/**
 * 服务器地址与接口路径拼接（纯函数，便于单测）。
 *
 * 协议约定：后端注册路径不带部署前缀（/login、/meeting/...），
 * 桌面端最终路径 = 服务器地址 + 可选接口前缀 + 相对路径。
 */

/** 允许的协议：内网 http://IP:端口 与 HTTPS。 */
const ALLOWED_PROTOCOLS = new Set(['http:', 'https:'])

export interface NormalizedServer {
  /** 去掉末尾斜杠的服务器地址，例如 http://192.168.1.20:8000 */
  baseUrl: string
  /** 规范化后的接口前缀：为空或以 / 开头且不含末尾斜杠 */
  apiPrefix: string
}

export class ServerUrlError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ServerUrlError'
  }
}

/**
 * 规范化并校验用户输入的服务器地址。
 *
 * 不提供任何默认地址，避免误导用户以为客户端已预置服务器。
 *
 * @param rawAddress 用户输入的服务器地址
 * @param rawPrefix 用户输入的接口前缀（可选）
 * @returns 规范化后的地址与前缀
 * @throws ServerUrlError 地址为空、协议不支持或无法解析时
 */
export function normalizeServer(rawAddress: string, rawPrefix = ''): NormalizedServer {
  const address = (rawAddress || '').trim()
  if (!address) {
    throw new ServerUrlError('请输入服务器地址，例如 http://192.168.1.20:8000')
  }
  let parsed: URL
  try {
    parsed = new URL(address)
  } catch {
    throw new ServerUrlError('服务器地址格式不正确，需要以 http:// 或 https:// 开头')
  }
  if (!ALLOWED_PROTOCOLS.has(parsed.protocol)) {
    throw new ServerUrlError('只支持 http:// 或 https:// 服务器地址')
  }
  if (!parsed.hostname) {
    throw new ServerUrlError('服务器地址缺少主机名')
  }
  if (parsed.search || parsed.hash) {
    throw new ServerUrlError('服务器地址不能带查询参数或锚点')
  }
  // 保留用户显式写入的路径（例如反向代理挂在子路径），去掉末尾斜杠
  const baseUrl = `${parsed.origin}${parsed.pathname.replace(/\/+$/, '')}`
  return { baseUrl, apiPrefix: normalizeApiPrefix(rawPrefix) }
}

/**
 * 规范化接口前缀：空串保持为空，否则补前导斜杠并去掉末尾斜杠。
 *
 * @param rawPrefix 用户输入的接口前缀
 * @returns 规范化后的前缀
 */
export function normalizeApiPrefix(rawPrefix: string): string {
  const prefix = (rawPrefix || '').trim()
  if (!prefix || prefix === '/') return ''
  const withLeading = prefix.startsWith('/') ? prefix : `/${prefix}`
  return withLeading.replace(/\/+$/, '')
}

/**
 * 拼接最终请求 URL。
 *
 * @param server 规范化后的服务器配置
 * @param path 相对接口路径，必须以 / 开头
 * @returns 完整 URL
 */
export function buildApiUrl(server: NormalizedServer, path: string): string {
  const relative = path.startsWith('/') ? path : `/${path}`
  return `${server.baseUrl}${server.apiPrefix}${relative}`
}

/**
 * 凭据存储键：按「服务器地址 + 账号」隔离，多服务器多账号互不覆盖。
 *
 * @param server 规范化后的服务器配置
 * @param account 登录账号
 * @returns 凭据键
 */
export function credentialKey(server: NormalizedServer, account: string): string {
  return `${server.baseUrl}${server.apiPrefix}::${(account || '').trim()}`
}
