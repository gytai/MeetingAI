/**
 * 共享类型定义：主进程、preload 与渲染进程共用。
 */

/** 服务器连接配置。 */
export interface ServerConfig {
  /** 服务器地址，例如 http://192.168.1.20:8000 或 https://meeting.example.com */
  baseUrl: string
  /** 可选接口前缀，例如 /prod-api；为空表示直连后端注册路径 */
  apiPrefix: string
}

/** 本地设置（持久化到 userData/config.json）。 */
export interface AppSettings {
  server: ServerConfig
  /** 关闭窗口后留在托盘 */
  closeToTray: boolean
  /** 开机自动启动 */
  autoLaunch: boolean
  /** 系统通知总开关 */
  notifications: boolean
  /** 上传成功后本地原件保留天数（协议固定 7 天，M3 实现清理） */
  localRetentionDays: number
  /** 最近一次登录账号（仅用于回填，不含凭据） */
  lastAccount: string
}

/** 登录结果（不含 token，token 只留在主进程）。 */
export interface SessionInfo {
  server: ServerConfig
  account: string
  nickName: string
  userId: number | null
  roles: string[]
  permissions: string[]
}

/** 主进程统一响应包装：成功带 data，失败带错误分类。 */
export type ApiResult<T> =
  | { ok: true; data: T }
  | {
      ok: false
      kind: ErrorKind
      message: string
      /** HTTP 状态码，网络层失败时为 null */
      status: number | null
      /** 业务 code */
      code: number | null
    }

/** 错误分类：与协议第 7 节错误态一一对应。 */
export type ErrorKind =
  | 'network'
  | 'timeout'
  | 'certificate'
  | 'auth'
  | 'version'
  | 'client'
  | 'server'
  | 'unknown'

/** 会议列表项（只取前台需要的字段）。 */
export interface MeetingItem {
  meetingId: number
  title: string
  description?: string | null
  status: string
  seriesKey?: string | null
  hostUserName?: string | null
  createTime?: string | null
  startTime?: string | null
  endTime?: string | null
  transcriptCount?: number
  actionCount?: number
  latestMinutesVersion?: number | null
  minutesSyncStatus?: string | null
  recordingCount?: number
  pendingRecordingCount?: number
}

/** 会议分页结果。 */
export interface MeetingPage {
  rows: MeetingItem[]
  total: number
}

/** 会议详情。 */
export interface MeetingDetail extends MeetingItem {
  insightCount?: number
  latestMinutesId?: number | null
}

/** 逐字稿条目。 */
export interface TranscriptItem {
  transcriptId: number
  seqNo: number
  speakerLabel: string
  content: string
  startMs: number
  endMs: number
  isFinal: boolean
}

/** 纪要版本。 */
export interface MinutesItem {
  minutesId: number
  version: number
  summaryMd?: string | null
  structuredJson?: Record<string, unknown> | null
  createTime?: string | null
}

/** 纪要查询结果。 */
export interface MinutesResult {
  list: MinutesItem[]
  latest: MinutesItem | null
}

/** 待办条目。 */
export interface ActionItem {
  actionId: number
  meetingId?: number | null
  meetingTitle?: string | null
  taskTitle: string
  taskDetail?: string | null
  assigneeName?: string | null
  priority?: string | null
  dueDate?: string | null
  status?: string | null
}

/** 待办分页结果。 */
export interface ActionPage {
  rows: ActionItem[]
  total: number
}

/** 录音段。 */
export interface RecordingItem {
  recordingId: number
  meetingId: number
  title: string
  fileName: string
  fileSize: number
  mimeType: string
  durationMs: number
  transcribeStatus: string
  transcriptCount: number
}

/** 新建会议入参。 */
export interface CreateMeetingInput {
  title: string
  description?: string
  seriesKey?: string
  /** 离线建会时使用的幂等键（localMeetingId） */
  idempotencyKey?: string
}

/** 本地会议草稿（离线建会）。 */
export interface LocalMeeting {
  localMeetingId: string
  serverMeetingId: number | null
  title: string
  description: string
  seriesKey: string
  createdAt: string
  /** 同步状态，见协议第 7 节 */
  syncState: 'local_draft' | 'waiting_meeting' | 'meeting_create_retry' | 'mapping_saved'
  lastError: string
}

/** 同步队列条目。 */
export interface QueueItem {
  localMeetingId: string
  state: LocalMeeting['syncState'] | 'auth_paused'
  attempts: number
  nextRetryAt: string | null
  lastError: string
}

/** 同步队列快照。 */
export interface QueueSnapshot {
  items: QueueItem[]
  /** 401 后暂停，重新登录同一账号与服务器后恢复 */
  paused: boolean
  pauseReason: string
}

/** 连接测试结果。 */
export interface ConnectionTestResult {
  ok: boolean
  kind: ErrorKind | null
  message: string
  /** 服务端传输加密模式，用于判断是否需要信封加密 */
  transportCryptoMode: string | null
  transportCryptoActive: boolean
}
