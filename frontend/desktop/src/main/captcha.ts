/**
 * 验证码获取（不依赖 Electron，便于单测）。
 *
 * 未登录时也要能拿到验证码：服务器地址由渲染进程传入，或回退到已保存的设置。
 */

import { normalizeServer, type NormalizedServer } from '../shared/serverUrl'

/** 验证码载荷。 */
export interface CaptchaPayload {
  captchaEnabled: boolean
  registerEnabled: boolean
  img: string
  uuid: string
}

/** 已保存的服务器配置（未登录时的回退）。 */
export interface ServerFallback {
  baseUrl: string
  apiPrefix: string
}

/**
 * 解析验证码请求要用的服务器地址。
 *
 * @param input 渲染进程传入的地址与前缀
 * @param fallback 已保存的服务器配置
 * @returns 规范化服务器配置
 * @throws ServerUrlError 地址为空或非法时
 */
export function resolveCaptchaServer(
  input: { address?: string; prefix?: string },
  fallback: ServerFallback | null,
): NormalizedServer {
  const address = (input.address || '').trim()
  if (address) return normalizeServer(address, input.prefix ?? '')
  if (fallback?.baseUrl) return normalizeServer(fallback.baseUrl, fallback.apiPrefix ?? '')
  throw new Error('请先填写服务器地址再获取验证码')
}

/**
 * 从响应体解析验证码载荷。
 *
 * @param body 响应体（RuoYi 封装）
 * @returns 验证码载荷；无法解析时返回 null
 */
export function parseCaptcha(body: unknown): CaptchaPayload | null {
  if (typeof body !== 'object' || body === null) return null
  const envelope = body as { data?: Record<string, unknown> }
  const data = envelope.data && typeof envelope.data === 'object' ? envelope.data : (body as Record<string, unknown>)
  const pick = (camel: string, snake: string): unknown => (data[camel] !== undefined ? data[camel] : data[snake])
  const img = pick('img', 'img')
  const uuid = pick('uuid', 'uuid')
  if (typeof img !== 'string' || typeof uuid !== 'string') return null
  return {
    captchaEnabled: Boolean(pick('captchaEnabled', 'captcha_enabled')),
    registerEnabled: Boolean(pick('registerEnabled', 'register_enabled')),
    img,
    uuid,
  }
}

/**
 * 拉取验证码。
 *
 * @param server 规范化服务器配置
 * @param fetchRaw 原始请求函数
 * @returns 验证码载荷；失败时返回 null
 */
export async function fetchCaptcha(
  server: NormalizedServer,
  fetchRaw: (server: NormalizedServer) => Promise<{ status: number; body: unknown }>,
): Promise<CaptchaPayload | null> {
  try {
    const raw = await fetchRaw(server)
    if (raw.status < 200 || raw.status >= 300) return null
    return parseCaptcha(raw.body)
  } catch {
    return null
  }
}
