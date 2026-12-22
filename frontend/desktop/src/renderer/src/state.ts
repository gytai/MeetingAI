/**
 * 会话状态：登录信息与服务器配置，供各视图共享。
 */

import { reactive, readonly } from 'vue'

import type { AppSettings, SessionInfo } from '@shared/types'

interface AppState {
  session: SessionInfo | null
  settings: AppSettings | null
  authExpiredReason: string
  online: boolean
  appVersion: string
  platform: string
}

const state = reactive<AppState>({
  session: null,
  settings: null,
  authExpiredReason: '',
  online: true,
  appVersion: '0.2.0',
  platform: '',
})

export const appState = readonly(state)

/** 载入应用信息、设置与已保存会话。 */
export async function bootstrap(): Promise<void> {
  const info = await window.desktop.appInfo()
  state.appVersion = info.version
  state.platform = info.platform
  state.settings = await window.desktop.getSettings()

  const restored = await window.desktop.restoreSession()
  state.session = restored && restored.ok ? restored.data : null
  state.authExpiredReason = await window.desktop.getAuthPauseReason()
}

/** 重新读取设置。 */
export async function reloadSettings(): Promise<void> {
  state.settings = await window.desktop.getSettings()
}

/**
 * 记录登录成功。
 *
 * @param session 会话信息
 */
export function setSession(session: SessionInfo | null): void {
  state.session = session
  state.authExpiredReason = ''
  if (session) state.online = true
}

/**
 * 标记登录态失效，等待重新登录。
 *
 * @param reason 原因
 */
export function setAuthExpired(reason: string): void {
  state.authExpiredReason = reason
}

/** 切换在线/离线展示状态（由连接测试与同步结果驱动）。 */
export function setOnline(online: boolean): void {
  state.online = online
}
