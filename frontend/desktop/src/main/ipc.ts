/**
 * IPC 注册：渲染进程只能通过这里访问主进程能力，拿不到 token。
 */

import { BrowserWindow, app, ipcMain } from 'electron'

import { fetchCaptcha, resolveCaptchaServer } from './captcha'
import { cacheStatus, runCleanup } from './cleanupJob'
import { getSettings, updateSettings } from './config'
import { testConnection } from './connection'
import { requestRaw } from './http'
import { addLocalMeeting, listLocalMeetings, listRecordings, pauseLocalQueue, queueSnapshot } from './localStore'
import * as meetingApi from './meetingApi'
import { isNoticeKind, notify, type NoticeKind } from './notify'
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
import { notifyNetworkOnline, startSyncScheduler } from './syncScheduler'
import { retryRecording, runUploadQueue, uploadQueueSnapshot } from './upload/queue'
import { captureCapabilities } from '../shared/recording'
import { createLocalMeeting } from '../shared/queue'
import { newLocalMeetingId, shouldFallbackToDraft, withIdempotencyKey } from '../shared/createMeeting'
import { normalizeServer } from '../shared/serverUrl'
import { checkAudioFile } from '../shared/settings'
import type { AppSettings, CreateMeetingInput, LocalMeeting } from '../shared/types'

/** settings:update 允许渲染进程修改的字段白名单。 */
const SETTINGS_WHITELIST = [
  'closeToTray',
  'autoLaunch',
  'notifications',
  'lastAccount',
  'systemAudioHelper',
  'permissionGuideShown',
] as const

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
    // 只接受白名单字段，避免渲染进程写入 localRetentionDays 等不该由界面修改的配置
    const safe: Partial<AppSettings> = {}
    for (const key of SETTINGS_WHITELIST) {
      if (patch && Object.prototype.hasOwnProperty.call(patch, key)) {
        ;(safe as Record<string, unknown>)[key] = (patch as Record<string, unknown>)[key]
      }
    }
    if (patch?.server && typeof patch.server === 'object') {
      safe.server = {
        baseUrl: String(patch.server.baseUrl ?? ''),
        apiPrefix: String(patch.server.apiPrefix ?? ''),
      }
    }
    const next = updateSettings(safe)
    if (typeof safe.autoLaunch === 'boolean') applyAutoLaunch(safe.autoLaunch)
    return next
  })

  ipcMain.handle('connection:test', (_event, address: string, prefix = '') => testConnection(address, prefix))

  ipcMain.handle('auth:captcha', async (_event, address?: string, prefix?: string) => {
    // 未登录也要能取验证码：优先用渲染进程传入的地址，回退到已保存配置
    try {
      const server = resolveCaptchaServer({ address, prefix }, currentServer() ?? getSettings().server)
      return fetchCaptcha(server, (target) => requestRaw(target, { path: '/captchaImage', timeoutMs: 10000 }))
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
    // 先确定唯一 localMeetingId：在线请求与失败回退草稿都复用同一个幂等键（协议 6.2 第 3 条）
    const localMeetingId = (input.localMeetingId || '').trim() || newLocalMeetingId()
    const keyed = withIdempotencyKey(input, localMeetingId)
    const settings = getSettings()
    const online = Boolean(settings.server.baseUrl)
    const fallback = (): { ok: true; data: { local: true; localMeetingId: string } } => {
      addLocalMeeting(createLocalMeeting(input.title, input.description ?? '', input.seriesKey ?? '', localMeetingId))
      return { ok: true, data: { local: true, localMeetingId } }
    }

    // 离线或未登录时先落本地草稿，恢复后按同一幂等键同步
    if (!online || !currentSession()) return fallback()

    const result = await meetingApi.createMeeting(keyed)
    if (result.ok) {
      const meetingId = (result.data as { data?: { meetingId?: number } })?.data?.meetingId
      return { ok: true, data: { local: false, localMeetingId, meetingId } }
    }
    if (shouldFallbackToDraft(result.kind, result.status)) return fallback()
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
  ipcMain.handle('sync:start', () => startSyncScheduler())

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
  ipcMain.handle('upload:retry', (_event, localRecordingId: string) => retryRecording(localRecordingId))

  ipcMain.handle('reminders:status', () => reminderSchedulerStatus())
  ipcMain.handle('reminders:refresh', () => refreshReminderCache())
  ipcMain.handle('reminders:run', () => runReminderCheck())

  ipcMain.handle('cache:status', () => cacheStatus())
  ipcMain.handle('cache:clean', () => runCleanup())

  ipcMain.handle('notify:send', (_event, kind: string, body: string) => {
    if (!isNoticeKind(kind)) return false
    return notify(kind as NoticeKind, body)
  })

  ipcMain.handle('net:online', () => notifyNetworkOnline())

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
