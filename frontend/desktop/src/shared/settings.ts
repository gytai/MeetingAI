/**
 * 本地设置默认值与校验（纯函数，便于单测）。
 *
 * 边界：默认不写任何服务器地址，避免误导用户以为客户端已预置服务器。
 */

import type { AppSettings } from './types'

/** 协议固定：上传成功后本地原件保留 7 天（M3 实现清理）。 */
export const LOCAL_RETENTION_DAYS = 7

/** 单文件上限 500MB，与服务端同一口径。 */
export const MAX_FILE_BYTES = 500 * 1024 * 1024

/** 分片大小 4MB，与服务端同一口径。 */
export const CHUNK_SIZE = 4 * 1024 * 1024

/** 客户端版本，用于 X-Client-Version 请求头。 */
export const CLIENT_VERSION = '0.2.0'

/** 默认设置。 */
export function defaultSettings(): AppSettings {
  return {
    server: { baseUrl: '', apiPrefix: '' },
    closeToTray: true,
    autoLaunch: false,
    notifications: true,
    localRetentionDays: LOCAL_RETENTION_DAYS,
    lastAccount: '',
    systemAudioHelper: null,
    permissionGuideShown: false,
  }
}

/**
 * 合并持久化设置与默认值，容忍旧版本缺字段。
 *
 * @param persisted 磁盘上的设置（可能不完整或损坏）
 * @returns 完整设置
 */
export function mergeSettings(persisted: unknown): AppSettings {
  const base = defaultSettings()
  if (typeof persisted !== 'object' || persisted === null) return base
  const raw = persisted as Partial<AppSettings>
  return {
    server: {
      baseUrl: typeof raw.server?.baseUrl === 'string' ? raw.server.baseUrl : '',
      apiPrefix: typeof raw.server?.apiPrefix === 'string' ? raw.server.apiPrefix : '',
    },
    closeToTray: typeof raw.closeToTray === 'boolean' ? raw.closeToTray : base.closeToTray,
    autoLaunch: typeof raw.autoLaunch === 'boolean' ? raw.autoLaunch : base.autoLaunch,
    notifications: typeof raw.notifications === 'boolean' ? raw.notifications : base.notifications,
    localRetentionDays: LOCAL_RETENTION_DAYS,
    lastAccount: typeof raw.lastAccount === 'string' ? raw.lastAccount : '',
    systemAudioHelper: normalizeHelper(raw.systemAudioHelper),
    permissionGuideShown: raw.permissionGuideShown === true,
  }
}

/**
 * 规范化系统声音采集助手配置。
 *
 * @param value 持久化值
 * @returns 合法配置或 null
 */
function normalizeHelper(value: unknown): import('./types').SystemAudioHelperConfig | null {
  if (typeof value !== 'object' || value === null) return null
  const raw = value as { command?: unknown; args?: unknown; sampleRate?: unknown }
  const command = typeof raw.command === 'string' ? raw.command.trim() : ''
  if (!command) return null
  const args = Array.isArray(raw.args) ? raw.args.map((item) => String(item)) : []
  const sampleRate = typeof raw.sampleRate === 'number' && raw.sampleRate > 0 ? raw.sampleRate : undefined
  return { command, args, sampleRate }
}

/** 允许的音频扩展名与规范 MIME，与服务端 ALLOWED_AUDIO_EXTENSIONS 同一口径。 */
export const ALLOWED_AUDIO_MIME: Record<string, string> = {
  '.wav': 'audio/wav',
  '.mp3': 'audio/mpeg',
  '.m4a': 'audio/mp4',
  '.mp4': 'audio/mp4',
  '.webm': 'audio/webm',
  '.ogg': 'audio/ogg',
  '.opus': 'audio/ogg',
  '.flac': 'audio/flac',
  '.aac': 'audio/aac',
  '.amr': 'audio/amr',
  '.wma': 'audio/x-ms-wma',
}

/** 浏览器可能给出的等价 MIME，按扩展名归一化后再提交。 */
const MIME_ALIASES: Record<string, string> = {
  'audio/x-m4a': 'audio/mp4',
  'audio/x-wav': 'audio/wav',
  'audio/wave': 'audio/wav',
  'audio/x-flac': 'audio/flac',
  'video/mp4': 'audio/mp4',
  'video/webm': 'audio/webm',
}

export interface FileCheckResult {
  ok: boolean
  /** 规范化后的 contentType */
  contentType: string
  /** 拒绝原因（面向用户） */
  reason: string
}

/**
 * 校验待上传文件：扩展名、归一化 MIME、空文件与 500MB 上限。
 *
 * 同一会议可追加多段录音，默认不设单会议累计上限，因此这里只判单文件。
 *
 * @param fileName 文件名
 * @param fileSize 字节数
 * @param browserMime 浏览器给出的 MIME（可为空）
 * @returns 校验结果
 */
export function checkAudioFile(fileName: string, fileSize: number, browserMime = ''): FileCheckResult {
  const dot = fileName.lastIndexOf('.')
  const ext = dot >= 0 ? fileName.slice(dot).toLowerCase() : ''
  const expected = ALLOWED_AUDIO_MIME[ext]
  if (!expected) {
    return {
      ok: false,
      contentType: '',
      reason: '格式不支持，请选择 WAV、MP3、M4A、MP4、WEBM、OGG、OPUS、FLAC、AAC、AMR 或 WMA',
    }
  }
  if (fileSize <= 0) {
    return { ok: false, contentType: expected, reason: '文件为空，无法加入上传队列' }
  }
  if (fileSize > MAX_FILE_BYTES) {
    return {
      ok: false,
      contentType: expected,
      reason: '单文件超过 500MB，已拒绝；同一会议仍可追加其他合规文件',
    }
  }
  const raw = (browserMime || '').toLowerCase()
  const normalized = MIME_ALIASES[raw] || raw
  if (normalized && normalized !== 'application/octet-stream' && normalized !== expected) {
    return {
      ok: false,
      contentType: expected,
      reason: `contentType ${raw} 与扩展名 ${ext} 不匹配，已拒绝选择`,
    }
  }
  return { ok: true, contentType: expected, reason: '' }
}
