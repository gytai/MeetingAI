/**
 * 会话与登录：复用现有 Web 后台 POST /login，不创建独立账号，也不虚构刷新接口。
 *
 * token 只驻留主进程内存与系统凭据库；401 时暂停队列并通知渲染进程引导重登，
 * 不删除本地会议、录音、uploadId 或分片元数据。
 */

import { BrowserWindow } from 'electron'

import { clearToken, isSecureStorageAvailable, loadToken, saveToken } from './credentials'
import { getSettings, updateSettings } from './config'
import { request, requestRaw } from './http'
import { clearReminderCache, stopReminderScheduler } from './reminders'
import { normalizeServer, type NormalizedServer } from '../shared/serverUrl'
import type { ApiResult, ErrorKind, SessionInfo } from '../shared/types'

interface SessionState {
  server: NormalizedServer
  account: string
  token: string
  info: SessionInfo
}

let session: SessionState | null = null
/** 401 后暂停队列，直到同一服务器与账号重新登录成功。 */
let authPausedReason = ''

/** 当前会话（不含 token）。 */
export function currentSession(): SessionInfo | null {
  return session ? session.info : null
}

/** 当前会话的服务器配置。 */
export function currentServer(): NormalizedServer | null {
  return session ? session.server : null
}

/** 当前会话 token，仅主进程内部使用。 */
export function currentToken(): string | null {
  return session ? session.token : null
}

/** 队列是否因 401 暂停。 */
export function authPauseReason(): string {
  return authPausedReason
}

/**
 * 标记登录态失效：暂停队列并广播给渲染进程。
 *
 * @param reason 面向用户的原因
 */
export function markAuthExpired(reason: string): void {
  authPausedReason = reason
  for (const win of BrowserWindow.getAllWindows()) {
    win.webContents.send('auth:expired', { reason, server: session?.info.server ?? null, account: session?.info.account ?? '' })
  }
}

/** 清除暂停标记（重新登录成功后调用）。 */
export function clearAuthPause(): void {
  authPausedReason = ''
}

export interface LoginInput {
  serverAddress: string
  apiPrefix?: string
  account: string
  password: string
  code?: string
  uuid?: string
}

/**
 * 登录：POST /login 表单取顶层 token，再 GET /getInfo 确认账号信息。
 *
 * @param input 登录入参
 * @returns 会话信息或错误
 */
export async function login(input: LoginInput): Promise<ApiResult<SessionInfo>> {
  let server: NormalizedServer
  try {
    server = normalizeServer(input.serverAddress, input.apiPrefix ?? '')
  } catch (error) {
    return {
      ok: false,
      kind: 'client',
      message: error instanceof Error ? error.message : '服务器地址不合法',
      status: null,
      code: null,
    }
  }

  const form: Record<string, string> = { username: input.account, password: input.password }
  if (input.code) form.code = input.code
  if (input.uuid) form.uuid = input.uuid

  const loginResult = await request<{ token?: string; msg?: string }>(server, {
    method: 'POST',
    path: '/login',
    form,
  })
  if (!loginResult.ok) return loginResult
  const token = String(loginResult.data?.token || '')
  if (!token) {
    return { ok: false, kind: 'auth', message: '登录响应缺少 token', status: null, code: null }
  }

  const infoResult = await request<{ user?: Record<string, unknown>; roles?: string[]; permissions?: string[] }>(
    server,
    { path: '/getInfo', token },
  )
  if (!infoResult.ok) return infoResult
  const user = infoResult.data?.user ?? {}
  const info: SessionInfo = {
    server: { baseUrl: server.baseUrl, apiPrefix: server.apiPrefix },
    account: String(user.userName ?? input.account),
    nickName: String(user.nickName ?? user.userName ?? input.account),
    userId: user.userId === undefined ? null : Number(user.userId),
    roles: Array.isArray(infoResult.data?.roles) ? infoResult.data.roles : [],
    permissions: Array.isArray(infoResult.data?.permissions) ? infoResult.data.permissions : [],
  }

  if (isSecureStorageAvailable()) {
    saveToken(server, info.account, token)
  }
  session = { server, account: info.account, token, info }
  clearAuthPause()
  updateSettings({ server: { baseUrl: server.baseUrl, apiPrefix: server.apiPrefix }, lastAccount: info.account })
  return { ok: true, data: info }
}

/**
 * 用系统凭据库中的 token 恢复会话（启动时调用）。
 *
 * @returns 会话信息或错误；无凭据时返回 null
 */
export async function restoreSession(): Promise<ApiResult<SessionInfo> | null> {
  const settings = getSettings()
  if (!settings.server.baseUrl || !settings.lastAccount) return null
  let server: NormalizedServer
  try {
    server = normalizeServer(settings.server.baseUrl, settings.server.apiPrefix)
  } catch {
    return null
  }
  const token = loadToken(server, settings.lastAccount)
  if (!token) return null

  const infoResult = await request<{ user?: Record<string, unknown>; roles?: string[]; permissions?: string[] }>(
    server,
    { path: '/getInfo', token },
  )
  if (!infoResult.ok) {
    if (infoResult.kind === 'auth') markAuthExpired(infoResult.message)
    return infoResult
  }
  const user = infoResult.data?.user ?? {}
  const info: SessionInfo = {
    server: { baseUrl: server.baseUrl, apiPrefix: server.apiPrefix },
    account: String(user.userName ?? settings.lastAccount),
    nickName: String(user.nickName ?? user.userName ?? settings.lastAccount),
    userId: user.userId === undefined ? null : Number(user.userId),
    roles: Array.isArray(infoResult.data?.roles) ? infoResult.data.roles : [],
    permissions: Array.isArray(infoResult.data?.permissions) ? infoResult.data.permissions : [],
  }
  session = { server, account: info.account, token, info }
  return { ok: true, data: info }
}

/**
 * 退出登录：调用服务端 /logout 并清理系统凭据库中的 token。
 *
 * 退出登录不删除本地会议、录音、uploadId 或分片元数据。
 *
 * @returns 是否成功
 */
export async function logout(): Promise<boolean> {
  const active = session
  session = null
  // 登出后不再用旧缓存发提醒，避免跨账号残留
  stopReminderScheduler()
  clearReminderCache()
  if (!active) return true
  try {
    await requestRaw(active.server, { method: 'POST', path: '/logout', token: active.token })
  } catch {
    // 服务端不可达也要清本地凭据，避免残留会话
  }
  clearToken(active.server, active.account)
  return true
}

/**
 * 需要登录的请求统一入口：401 时暂停队列并广播。
 *
 * @param path 相对接口路径
 * @param options 其余请求选项
 * @returns 统一响应包装
 */
export async function authedRequest<T>(
  path: string,
  options: Omit<Parameters<typeof request>[1], 'path' | 'token'> = {},
): Promise<ApiResult<T>> {
  const active = session
  if (!active) {
    return { ok: false, kind: 'auth' as ErrorKind, message: '尚未登录，请先登录', status: null, code: null }
  }
  const result = await request<T>(active.server, { ...options, path, token: active.token })
  if (!result.ok && result.kind === 'auth') {
    markAuthExpired(result.message)
  }
  return result
}
