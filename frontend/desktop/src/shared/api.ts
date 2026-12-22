/**
 * 渲染进程可用的主进程能力契约（preload 暴露 window.desktop）。
 *
 * 渲染进程拿不到 token、Node API 或文件系统；所有网络请求都在主进程完成。
 */

import type {
  ActionItem,
  ActionPage,
  ApiResult,
  AppSettings,
  CacheStatus,
  ConnectionTestResult,
  CreateMeetingInput,
  LocalMeeting,
  LocalRecording,
  MeetingDetail,
  MeetingPage,
  MinutesResult,
  QueueSnapshot,
  RecordingItem,
  ReminderCache,
  RecordingStatus,
  SessionInfo,
  TranscriptItem,
  UploadQueueSnapshot,
} from './types'
import type { CaptureCapabilities } from './recording'
import type { PushReceipt } from './push'

export interface LoginInput {
  serverAddress: string
  apiPrefix?: string
  account: string
  password: string
  code?: string
  uuid?: string
}

export interface CreateMeetingResult {
  /** true 表示只写了本地草稿，等待联网后按同一幂等键同步 */
  local: boolean
  /** 本次建会使用的唯一幂等键 */
  localMeetingId: string
  /** 在线建会成功后的真实会议ID */
  meetingId?: number
}

export interface FileCheck {
  ok: boolean
  contentType: string
  reason: string
}

export interface DesktopApi {
  appInfo(): Promise<{ version: string; platform: string; electron: string }>

  getSettings(): Promise<AppSettings>
  updateSettings(patch: Partial<AppSettings>): Promise<AppSettings>

  testConnection(address: string, prefix?: string): Promise<ConnectionTestResult>
  normalizeServer(
    address: string,
    prefix?: string,
  ): Promise<{ ok: true; data: { baseUrl: string; apiPrefix: string } } | { ok: false; message: string }>

  getCaptcha(address?: string, prefix?: string): Promise<{
    captchaEnabled: boolean
    registerEnabled: boolean
    img: string
    uuid: string
  } | null>
  login(input: LoginInput): Promise<ApiResult<SessionInfo>>
  restoreSession(): Promise<ApiResult<SessionInfo> | null>
  logout(): Promise<boolean>
  getSession(): Promise<SessionInfo | null>
  getAuthPauseReason(): Promise<string>

  listMeetings(params?: { pageNum?: number; pageSize?: number; title?: string; status?: string }): Promise<
    ApiResult<MeetingPage>
  >
  getMeeting(meetingId: number): Promise<ApiResult<{ data?: MeetingDetail } & MeetingDetail>>
  createMeeting(input: CreateMeetingInput): Promise<ApiResult<CreateMeetingResult>>
  seriesPending(seriesKey: string, excludeMeetingId?: number | null): Promise<ApiResult<{ data?: ActionItem[] }>>
  updateMeeting(input: {
    meetingId: number
    title?: string
    description?: string
    seriesKey?: string
    plannedStartTime?: string | null
  }): Promise<ApiResult<unknown>>
  pushChannels(): Promise<ApiResult<{ data?: { feishuEnabled?: boolean; wecomEnabled?: boolean } }>>
  listTranscripts(meetingId: number): Promise<ApiResult<{ data?: TranscriptItem[] }>>
  getMinutes(meetingId: number): Promise<ApiResult<{ data?: MinutesResult }>>
  updateMinutes(
    minutesId: number,
    input: { summaryMd: string; structuredJson?: Record<string, unknown> | null; createNewVersion?: boolean },
  ): Promise<ApiResult<{ data?: Record<string, unknown> }>>
  pushMinutes(
    minutesId: number,
    input?: { feishuChatId?: string; syncDoc?: boolean; sendCard?: boolean; syncActions?: boolean },
  ): Promise<ApiResult<{ data?: PushReceipt }>>
  renameSpeaker(
    meetingId: number,
    input: { oldSpeaker?: string; newSpeaker: string; transcriptId?: number },
  ): Promise<ApiResult<{ data?: { updatedCount?: number } }>>
  listRecordings(meetingId: number): Promise<ApiResult<{ data?: RecordingItem[] }>>

  listActions(params?: { pageNum?: number; pageSize?: number; meetingId?: number; status?: string }): Promise<
    ApiResult<ActionPage>
  >
  updateAction(action: Partial<ActionItem> & { actionId: number }): Promise<ApiResult<unknown>>

  listLocalMeetings(): Promise<LocalMeeting[]>
  queueSnapshot(): Promise<QueueSnapshot>
  syncQueue(): Promise<QueueSnapshot>

  checkFile(fileName: string, fileSize: number, mime: string): Promise<FileCheck>

  captureCapabilities(): Promise<CaptureCapabilities>
  recordingStatus(): Promise<RecordingStatus>
  startRecording(input: {
    localMeetingId: string
    serverMeetingId: number | null
    meetingTitle?: string
    fileName?: string
    microphone: boolean
    systemAudio: boolean
    deviceLabel?: string
  }): Promise<{ ok: boolean; message?: string; localRecordingId?: string }>
  pauseRecording(): Promise<RecordingStatus>
  resumeRecording(): Promise<RecordingStatus>
  stopRecording(): Promise<LocalRecording | null>
  cancelRecording(): Promise<void>
  sendMicFrame(frame: ArrayBuffer): void

  listLocalRecordings(): Promise<LocalRecording[]>
  uploadSnapshot(): Promise<UploadQueueSnapshot>
  syncUploads(): Promise<UploadQueueSnapshot>
  retryUpload(localRecordingId: string): Promise<boolean>

  reminderStatus(): Promise<{
    running: boolean
    lastCheckAt: string | null
    lastError: string
    syncedAt: string
    cachedActions: number
    cachedMeetings: number
  }>
  refreshReminders(): Promise<ReminderCache>
  runReminders(): Promise<{ overdue: number; soon: number }>

  cacheStatus(): Promise<CacheStatus>
  cleanCache(): Promise<{ cleaned: string[]; kept: string[] }>

  notify(
    kind: 'recording-started' | 'recording-stopped' | 'upload-completed' | 'upload-failed' | 'todo-overdue',
    body: string,
  ): Promise<boolean>
  notifyNetworkOnline(): Promise<boolean>

  closeToTray(): Promise<boolean>
  quitApp(): Promise<boolean>

  onAuthExpired(handler: (payload: { reason: string; server: unknown; account: string }) => void): () => void
  onCloseRequested(handler: (payload: { recording: boolean }) => void): () => void
}

declare global {
  interface Window {
    desktop: DesktopApi
  }
}
