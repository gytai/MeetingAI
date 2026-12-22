/**
 * IPC 注册：渲染进程只能通过这里访问主进程能力，拿不到 token。
 */

import { BrowserWindow, app, ipcMain } from 'electron'

import { cacheStatus, runCleanup } from './cleanupJob'
import { getSettings, updateSettings } from './config'
import { testConnection } from './connection'
import { requestRaw } from './http'
import { addLocalMeeting, listLocalMeetings, listRecordings, pauseLocalQueue, queueSnapshot } from './localStore'
import * as meetingApi from './meetingApi'
import { notify, type NoticeKind } from './notify'
import { refreshReminderCache, reminderSchedulerStatus, runReminderCheck } from './reminders'
import {
  cancelRecording,
  pauseRecording,
  pushMicFrame,
  recordingStatus,
  resumeRecording,
  startRecording,
  stopRecording,
} from './recording/recorder'
import { authPauseReason, currentSession, currentServer, login, logout, restoreSession } from './session'
import { syncQueue } from './sync'
import { runUploadQueue, uploadQueueSnapshot } from './upload/queue'
import { captureCapabilities } from '../shared/recording'
import { createLocalMeeting } from '../shared/queue'
import { normalizeServer } from '../shared/serverUrl'
import { checkAudioFile } from '../shared/settings'
import type { AppSettings, CreateMeetingInput, LocalMeeting } from '../shared/types'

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

/** 当前是否处于录音中（关窗提示用）。 */
export function isRecordingActive(): boolean {
  return recordingStatus().active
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
  ipcMain.handle('minutes:update', (_event, minutesId: number, input) => meetingApi.updateMinutes(minutesId, input))
  ipcMain.handle('minutes:push', (_event, minutesId: number, input) => meetingApi.pushMinutes(minutesId, input))
  ipcMain.handle('transcript:rename', (_event, meetingId: number, input) =>
    meetingApi.renameSpeaker(meetingId, input),
  )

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

  ipcMain.handle('recording:capabilities', () => captureCapabilities(process.platform))
  ipcMain.handle('recording:status', () => recordingStatus())
  ipcMain.handle('recording:start', async (_event, input) => {
    const result = await startRecording(input)
    if (!result.ok) return result
    // 服务端会议补一条本地映射记录，便于上传任务取到会议标题与真实 meetingId
    if (input.serverMeetingId) {
      const exists = listLocalMeetings().some((item) => item.localMeetingId === input.localMeetingId)
      if (!exists) {
        const mapping: LocalMeeting = {
          localMeetingId: input.localMeetingId,
          serverMeetingId: input.serverMeetingId,
          title: input.meetingTitle || input.fileName || '桌面端录音',
          description: '',
          seriesKey: '',
          createdAt: new Date().toISOString(),
          syncState: 'mapping_saved',
          lastError: '',
        }
        addLocalMeeting(mapping)
      }
    }
    return result
  })
  ipcMain.handle('recording:pause', () => {
    pauseRecording()
    return recordingStatus()
  })
  ipcMain.handle('recording:resume', () => {
    resumeRecording()
    return recordingStatus()
  })
  ipcMain.handle('recording:stop', () => stopRecording())
  ipcMain.handle('recording:cancel', () => cancelRecording())
  // 麦克风 PCM 帧高频推送，用 send/on 而不是 invoke
  ipcMain.on('recording:frame', (_event, frame: ArrayBuffer) => {
    pushMicFrame(new Int16Array(frame))
  })

  ipcMain.handle('upload:list', () => listRecordings())
  ipcMain.handle('upload:snapshot', () => uploadQueueSnapshot())
  ipcMain.handle('upload:sync', () => runUploadQueue())

  ipcMain.handle('reminders:status', () => reminderSchedulerStatus())
  ipcMain.handle('reminders:refresh', () => refreshReminderCache())
  ipcMain.handle('reminders:run', () => runReminderCheck())

  ipcMain.handle('cache:status', () => cacheStatus())
  ipcMain.handle('cache:clean', () => runCleanup())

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
