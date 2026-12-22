/**
 * IPC 注册：渲染进程只能通过这里访问主进程能力，拿不到 token。
 */

import { BrowserWindow, app, ipcMain } from 'electron'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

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
  lastSystemAudioError,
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

/** 渲染页根地址：开发态为 devServer；生产态为 asar 内 renderer 目录（本应用自己的 file:// 页）。 */
function trustedPageRoot(): string {
  const devServer = process.env.ELECTRON_RENDERER_URL
  if (devServer) return devServer
  return pathToFileURL(join(__dirname, '../renderer')).href
}

/** 受控资源目录：userData（含录音缓存 recordings/、本地存储与配置）；其余 file:// 一律拒绝。 */
function trustedResourceRoots(): string[] {
  return [pathToFileURL(app.getPath('userData')).href]
}

/** 只允许本应用渲染页与受控资源目录发起 IPC，任意其他 file:// 页面拒绝。 */
function isTrustedSender(event: Electron.IpcMainInvokeEvent): boolean {
  const url = event.senderFrame?.url || event.sender.getURL() || ''
  if (!url) return false
  if (url.startsWith(trustedPageRoot())) return true
  return trustedResourceRoots().some((root) => url.startsWith(root))
}

/**
 * 注册受来源校验保护的 IPC 处理器。
 *
 * @param channel 通道名
 * @param handler 处理函数
 */
function handle(channel: string, handler: (...args: any[]) => unknown): void {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  ipcMain.handle(channel, async (event, ...args: any[]) => {
    if (!isTrustedSender(event)) throw new Error(`拒绝来自非本地页面的 IPC 调用：${channel}`)
    return handler(...args)
  })
}

/** 注册全部 IPC 处理器。 */
export function registerIpc(): void {
  handle('app:info', () => ({
    version: app.getVersion(),
    platform: process.platform,
    electron: process.versions.electron,
  }))

  handle('settings:get', () => getSettings())
  handle('settings:update', (_event, patch: Partial<AppSettings>) => {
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

  handle('connection:test', (_event, address: string, prefix = '') => testConnection(address, prefix))

  handle('auth:captcha', async (_event, address?: string, prefix?: string) => {
    // 未登录也要能取验证码：优先用渲染进程传入的地址，回退到已保存配置
    try {
      const server = resolveCaptchaServer({ address, prefix }, currentServer() ?? getSettings().server)
      return fetchCaptcha(server, (target) => requestRaw(target, { path: '/captchaImage', timeoutMs: 10000 }))
    } catch {
      return null
    }
  })
  handle('auth:login', (_event, input) => login(input))
  handle('auth:restore', () => restoreSession())
  handle('auth:logout', () => logout())
  handle('auth:session', () => currentSession())
  handle('auth:pauseReason', () => authPauseReason())

  handle('meeting:list', (_event, params) => meetingApi.listMeetings(params))
  handle('meeting:detail', (_event, meetingId: number) => meetingApi.getMeeting(meetingId))
  handle('meeting:seriesPending', (_event, seriesKey: string, excludeMeetingId?: number | null) =>
    meetingApi.seriesPending(seriesKey, excludeMeetingId ?? null),
  )
  handle('meeting:update', (_event, input) => meetingApi.updateMeeting(input))
  handle('push:channels', () => meetingApi.pushChannels())
  handle('meeting:transcripts', (_event, meetingId: number) => meetingApi.listTranscripts(meetingId))
  handle('meeting:minutes', (_event, meetingId: number) => meetingApi.getMinutes(meetingId))
  handle('meeting:recordings', (_event, meetingId: number) => meetingApi.listRecordings(meetingId))
  handle('minutes:update', (_event, minutesId: number, input) => meetingApi.updateMinutes(minutesId, input))
  handle('minutes:push', (_event, minutesId: number, input) => meetingApi.pushMinutes(minutesId, input))
  handle('transcript:rename', (_event, meetingId: number, input) =>
    meetingApi.renameSpeaker(meetingId, input),
  )

  handle('meeting:create', async (_event, input: CreateMeetingInput) => {
    // 先确定唯一 localMeetingId：在线请求与失败回退草稿都复用同一个幂等键（协议 6.2 第 3 条）
    const localMeetingId = (input.localMeetingId || '').trim() || newLocalMeetingId()
    const keyed = withIdempotencyKey(input, localMeetingId)
    const settings = getSettings()
    const online = Boolean(settings.server.baseUrl)
    const fallback = (): { ok: true; data: { local: true; localMeetingId: string } } => {
      // 计划开始时间随草稿持久化，恢复同步建会时带回，避免离线建会丢失会前提醒
      addLocalMeeting(
        createLocalMeeting(
          input.title,
          input.description ?? '',
          input.seriesKey ?? '',
          localMeetingId,
          input.plannedStartTime ?? null,
        ),
      )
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

  handle('action:list', (_event, params) => meetingApi.listActions(params))
  handle('action:update', (_event, action) => meetingApi.updateAction(action))

  handle('local:list', () => listLocalMeetings())
  handle('queue:snapshot', () => {
    const reason = authPauseReason()
    // 401 暂停时只标记状态，不删除本地会议、录音、uploadId 或分片元数据
    return reason ? pauseLocalQueue(reason) : queueSnapshot()
  })
  handle('queue:sync', () => syncQueue())
  handle('sync:start', () => startSyncScheduler())

  handle('file:check', (_event, fileName: string, fileSize: number, mime: string) =>
    checkAudioFile(fileName, fileSize, mime),
  )

  handle('recording:capabilities', () => captureCapabilities(process.platform))
  handle('recording:status', () => ({ ...recordingStatus(), systemAudioError: lastSystemAudioError() }))
  handle('recording:start', async (_event, input) => {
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
  handle('recording:pause', () => {
    pauseRecording()
    return recordingStatus()
  })
  handle('recording:resume', () => {
    resumeRecording()
    return recordingStatus()
  })
  handle('recording:stop', () => stopRecording())
  handle('recording:cancel', () => cancelRecording())
  // 麦克风 PCM 帧高频推送，用 send/on 而不是 invoke
  ipcMain.on('recording:frame', (event, frame: ArrayBuffer) => {
    if (!isTrustedSender(event as Electron.IpcMainInvokeEvent)) return
    pushMicFrame(new Int16Array(frame))
  })

  handle('upload:list', () => listRecordings())
  handle('upload:snapshot', () => uploadQueueSnapshot())
  handle('upload:sync', () => runUploadQueue())
  handle('upload:retry', (_event, localRecordingId: string) => retryRecording(localRecordingId))

  handle('reminders:status', () => reminderSchedulerStatus())
  handle('reminders:refresh', () => refreshReminderCache())
  handle('reminders:run', () => runReminderCheck())

  handle('cache:status', () => cacheStatus())
  handle('cache:clean', () => runCleanup())

  handle('notify:send', (_event, kind: string, body: string) => {
    if (!isNoticeKind(kind)) return false
    return notify(kind as NoticeKind, body)
  })

  handle('net:online', () => notifyNetworkOnline())

  handle('window:closeToTray', () => {
    mainWindow?.hide()
    return true
  })
  handle('window:quit', () => {
    app.quit()
    return true
  })
  handle('server:normalize', (_event, address: string, prefix = '') => {
    try {
      return { ok: true, data: normalizeServer(address, prefix) }
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : '服务器地址不合法' }
    }
  })
}
