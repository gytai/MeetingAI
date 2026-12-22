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
  ConnectionTestResult,
  CreateMeetingInput,
  LocalMeeting,
  MeetingDetail,
  MeetingPage,
  MinutesResult,
  QueueSnapshot,
  RecordingItem,
  SessionInfo,
  TranscriptItem,
} from './types'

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
  localMeetingId?: string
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

  getCaptcha(): Promise<{ captchaEnabled?: boolean; img?: string; uuid?: string } | null>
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
  seriesPending(seriesKey: string): Promise<ApiResult<{ data?: ActionItem[] }>>
  listTranscripts(meetingId: number): Promise<ApiResult<{ data?: TranscriptItem[] }>>
  getMinutes(meetingId: number): Promise<ApiResult<{ data?: MinutesResult }>>
  listRecordings(meetingId: number): Promise<ApiResult<{ data?: RecordingItem[] }>>

  listActions(params?: { pageNum?: number; pageSize?: number; meetingId?: number; status?: string }): Promise<
    ApiResult<ActionPage>
  >
  updateAction(action: Partial<ActionItem> & { actionId: number }): Promise<ApiResult<unknown>>

  listLocalMeetings(): Promise<LocalMeeting[]>
  queueSnapshot(): Promise<QueueSnapshot>
  syncQueue(): Promise<QueueSnapshot>

  checkFile(fileName: string, fileSize: number, mime: string): Promise<FileCheck>

  setRecordingActive(active: boolean): Promise<boolean>
  isRecordingActive(): Promise<boolean>

  notify(kind: string, body: string): Promise<boolean>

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
