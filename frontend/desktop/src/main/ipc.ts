/**
 * IPC 注册：渲染进程只能通过这里访问主进程能力，拿不到 token。
 */

import { BrowserWindow, app, ipcMain } from 'electron'

import { getSettings, updateSettings } from './config'
import { testConnection } from './connection'
import { requestRaw } from './http'
import { addLocalMeeting, listLocalMeetings, pauseLocalQueue, queueSnapshot } from './localStore'
import * as meetingApi from './meetingApi'
import { notify, type NoticeKind } from './notify'
import { authPauseReason, currentSession, currentServer, login, logout, restoreSession } from './session'
import { syncQueue } from './sync'
import { createLocalMeeting } from '../shared/queue'
import { normalizeServer } from '../shared/serverUrl'
import { checkAudioFile } from '../shared/settings'
import type { AppSettings, CreateMeetingInput } from '../shared/types'

/** 录音中状态：M2 只保留关窗提示与通知所需标记，实际采集属 M3。 */
let recordingActive = false

/** 主窗口引用。 */
let mainWindow: BrowserWindow | null = null

/**
 * 绑定主窗口，供关窗提示与托盘使用。
 *
 * @param win 主窗口
 */
export function setMainWindow(win: BrowserWindow | null): void {
  mainWindow = win
}

/** 当前是否处于录音中。 */
export function isRecordingActive(): boolean {
  return recordingActive
}

/**
 * 应用开机启动设置（Windows / macOS）。
 *
 * @param enabled 是否开机启动
 */
export function applyAutoLaunch(enabled: boolean): void {
  if (process.platform !== 'win32' && process.platform !== 'darwin') return
  app.setLoginItemSettings({ openAtLogin: enabled })
}

/** 注册全部 IPC 处理器。 */
export function registerIpc(): void {
  ipcMain.handle('app:info', () => ({
    version: app.getVersion(),
    platform: process.platform,
    electron: process.versions.electron,
  }))

  ipcMain.handle('settings:get', () => getSettings())
  ipcMain.handle('settings:update', (_event, patch: Partial<AppSettings>) => {
    const next = updateSettings(patch)
    if (typeof patch.autoLaunch === 'boolean') applyAutoLaunch(patch.autoLaunch)
    return next
  })

  ipcMain.handle('connection:test', (_event, address: string, prefix = '') => testConnection(address, prefix))

  ipcMain.handle('auth:captcha', async () => {
    const server = currentServer()
    if (!server) return null
    try {
      const raw = await requestRaw(server, { path: '/captchaImage', timeoutMs: 10000 })
      return raw.body
    } catch {
      return null
    }
  })
  ipcMain.handle('auth:login', (_event, input) => login(input))
  ipcMain.handle('auth:restore', () => restoreSession())
  ipcMain.handle('auth:logout', () => logout())
  ipcMain.handle('auth:session', () => currentSession())
  ipcMain.handle('auth:pauseReason', () => authPauseReason())

  ipcMain.handle('meeting:list', (_event, params) => meetingApi.listMeetings(params))
  ipcMain.handle('meeting:detail', (_event, meetingId: number) => meetingApi.getMeeting(meetingId))
  ipcMain.handle('meeting:seriesPending', (_event, seriesKey: string) => meetingApi.seriesPending(seriesKey))
  ipcMain.handle('meeting:transcripts', (_event, meetingId: number) => meetingApi.listTranscripts(meetingId))
  ipcMain.handle('meeting:minutes', (_event, meetingId: number) => meetingApi.getMinutes(meetingId))
  ipcMain.handle('meeting:recordings', (_event, meetingId: number) => meetingApi.listRecordings(meetingId))

  ipcMain.handle('meeting:create', async (_event, input: CreateMeetingInput) => {
    const settings = getSettings()
    const online = Boolean(settings.server.baseUrl)
    // 离线或未登录时先落本地草稿，恢复后按同一幂等键同步
    if (!online || !currentSession()) {
      const draft = createLocalMeeting(input.title, input.description ?? '', input.seriesKey ?? '')
      addLocalMeeting(draft)
      return { ok: true, data: { local: true, localMeetingId: draft.localMeetingId } }
    }
    const result = await meetingApi.createMeeting(input)
    if (result.ok) return result
    if (result.kind === 'network' || result.kind === 'timeout' || result.kind === 'server') {
      const draft = createLocalMeeting(input.title, input.description ?? '', input.seriesKey ?? '')
      addLocalMeeting(draft)
      return { ok: true, data: { local: true, localMeetingId: draft.localMeetingId } }
    }
    return result
  })

  ipcMain.handle('action:list', (_event, params) => meetingApi.listActions(params))
  ipcMain.handle('action:update', (_event, action) => meetingApi.updateAction(action))

  ipcMain.handle('local:list', () => listLocalMeetings())
  ipcMain.handle('queue:snapshot', () => {
    const reason = authPauseReason()
    // 401 暂停时只标记状态，不删除本地会议、录音、uploadId 或分片元数据
    return reason ? pauseLocalQueue(reason) : queueSnapshot()
  })
  ipcMain.handle('queue:sync', () => syncQueue())

  ipcMain.handle('file:check', (_event, fileName: string, fileSize: number, mime: string) =>
    checkAudioFile(fileName, fileSize, mime),
  )

  ipcMain.handle('recording:setActive', (_event, active: boolean) => {
    recordingActive = Boolean(active)
    return recordingActive
  })
  ipcMain.handle('recording:isActive', () => recordingActive)

  ipcMain.handle('notify:send', (_event, kind: NoticeKind, body: string) => notify(kind, body))

  ipcMain.handle('window:closeToTray', () => {
    mainWindow?.hide()
    return true
  })
  ipcMain.handle('window:quit', () => {
    app.quit()
    return true
  })
  ipcMain.handle('server:normalize', (_event, address: string, prefix = '') => {
    try {
      return { ok: true, data: normalizeServer(address, prefix) }
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : '服务器地址不合法' }
    }
  })
}
