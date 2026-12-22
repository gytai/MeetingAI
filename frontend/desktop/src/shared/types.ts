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
  /** Windows WASAPI loopback 采集助手配置；未配置时使用 Mock 采集器 */
  systemAudioHelper?: SystemAudioHelperConfig | null
  /** 首次启动权限引导是否已展示 */
  permissionGuideShown?: boolean
}

/** 系统声音采集助手配置（外部进程以 s16le PCM 输出到 stdout）。 */
export interface SystemAudioHelperConfig {
  /** 助手可执行文件路径 */
  command: string
  /** 额外参数 */
  args: string[]
  /** 采样率，默认 16000 */
  sampleRate?: number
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
      /** 429 等场景下服务端要求的等待时长（毫秒） */
      retryAfterMs?: number | null
    }

/** 错误分类：与协议第 7 节错误态一一对应。 */
export type ErrorKind =
  | 'network'
  | 'timeout'
  | 'certificate'
  | 'auth'
  | 'forbidden'
  | 'version'
  | 'client'
  | 'server'
  | 'expired'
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
  /** 计划开始时间（UTC），供会前提醒 */
  plannedStartTime?: string | null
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
  meetingId?: number
  version: number
  summaryMd?: string | null
  structuredJson?: Record<string, unknown> | null
  createTime?: string | null
  updateTime?: string | null
  /** 飞书推送状态（0未推送 1已推送 2失败） */
  pushStatus?: string | null
  pushTime?: string | null
  feishuDocUrl?: string | null
  feishuDocToken?: string | null
  feishuMsgId?: string | null
  /** 企微推送状态（0未推送 1已推送 2失败），持久化在 mt_minutes */
  wecomPushStatus?: string | null
  wecomPushTime?: string | null
  wecomPushMessage?: string | null
}

/** 纪要查询结果（与后端 get_minutes_list_services 对齐）。 */
export interface MinutesResult {
  meetingId?: number
  meetingTitle?: string
  generating?: boolean
  analyzing?: boolean
  minutesSyncStatus?: string | null
  needsMinutesRegenerate?: boolean
  pendingTranscriptCount?: number
  minutesSyncHint?: string
  /** 版本列表，最新在前 */
  versions: MinutesItem[]
  latest: MinutesItem | null
}

/** 提醒缓存（服务端数据的本地副本，断网时兜底触发）。 */
export interface ReminderCache {
  actions: import('./reminders').ReminderAction[]
  meetings: import('./reminders').ReminderMeeting[]
  syncedAt: string
  /** 已提醒过的去重键 */
  notifiedKeys: string[]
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
  /** 离线建会时使用的幂等键（localMeetingId）；不传时由主进程生成唯一值 */
  idempotencyKey?: string
  /** 渲染进程可显式指定 localMeetingId，失败回退与后续同步复用同一键 */
  localMeetingId?: string
  /** 计划开始时间（ISO），供会前 10 分钟提醒 */
  plannedStartTime?: string | null
}

/** 本地会议草稿（离线建会）。 */
export interface LocalMeeting {
  localMeetingId: string
  serverMeetingId: number | null
  title: string
  description: string
  seriesKey: string
  createdAt: string
  /** 计划开始时间（ISO）；离线草稿持久化并在恢复同步建会时带回，供会前 10 分钟提醒 */
  plannedStartTime?: string | null
  /** 同步状态，见协议第 7 节 */
  syncState: 'local_draft' | 'waiting_meeting' | 'meeting_create_retry' | 'mapping_saved'
  lastError: string
  /** 已尝试次数（持久化，重启后恢复退避） */
  attempts?: number
  /** 下次重试时间（ISO，持久化） */
  nextRetryAt?: string | null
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

/** 本地录音元数据（不含音频内容）。 */
export interface LocalRecording {
  localRecordingId: string
  localMeetingId: string
  /** 真实会议ID；未建会时为 null */
  serverMeetingId: number | null
  /** 上传会话ID；未 init 时为 null */
  uploadId: string | null
  fileName: string
  contentType: string
  fileSize: number
  fileSha256: string
  chunkSize: number
  totalChunks: number
  /** 逐片明文摘要（按 seq 升序） */
  chunkDigests: string[]
  /** 本地加密文件路径 */
  localPath: string
  durationMs: number
  sampleRate: number
  state: import('./cleanup').RecordingState
  /** 幂等键尝试次数：会话过期后换新键新建 uploadId */
  uploadAttempt: number
  attempts: number
  nextRetryAt: string | null
  lastError: string
  createdAt: string
  /** 上传完成时间（ISO），未完成为 null */
  uploadedAt: string | null
  /** 服务端返回的转写任务ID */
  transcriptionJobId: string | null
  /** 本地文件是否仍存在（重启后复核） */
  fileExists: boolean
}

/** 录音中会话状态（供界面展示）。 */
export interface RecordingStatus {
  active: boolean
  paused: boolean
  elapsedMs: number
  localRecordingId: string | null
  localMeetingId: string | null
  deviceLabel: string
  systemAudioEnabled: boolean
  /** 采集来源：mic / system / mixed */
  source: 'mic' | 'system' | 'mixed'
  /** 系统声音采集助手错误（启动失败/异常退出） */
  systemAudioError?: string
}

/** 上传队列快照（录音维度）。 */
export interface UploadQueueSnapshot {
  items: {
    localRecordingId: string
    fileName: string
    state: import('./cleanup').RecordingState
    progress: number
    attempts: number
    nextRetryAt: string | null
    lastError: string
  }[]
  paused: boolean
  pauseReason: string
  running: boolean
}

/** 本地缓存占用与清理策略。 */
export interface CacheStatus {
  totalBytes: number
  count: number
  protectedCount: number
  protectedBytes: number
  retainedCount: number
  retainedBytes: number
  retentionDays: number
  cleanableIds: string[]
}
