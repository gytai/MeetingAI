/**
 * 会议相关接口封装（只覆盖前台会议管理，不暴露组织/系统管理）。
 */

import { authedRequest } from './session'
import type {
  ActionItem,
  ActionPage,
  CreateMeetingInput,
  MeetingDetail,
  MeetingItem,
  MeetingPage,
  MinutesResult,
  RecordingItem,
  TranscriptItem,
} from '../shared/types'
import type { PushReceipt } from '../shared/push'
import { normalizeActionList } from '../shared/actionFields'

interface PageEnvelope<T> {
  rows?: T[]
  total?: number
  data?: { rows?: T[]; total?: number }
}

/**
 * 会议分页列表。
 *
 * @param params 查询参数
 * @returns 分页结果
 */
export async function listMeetings(params: {
  pageNum?: number
  pageSize?: number
  title?: string
  status?: string
} = {}): Promise<import('../shared/types').ApiResult<MeetingPage>> {
  const result = await authedRequest<PageEnvelope<MeetingItem>>('/meeting/list', {
    query: { pageNum: params.pageNum ?? 1, pageSize: params.pageSize ?? 20, title: params.title, status: params.status },
  })
  if (!result.ok) return result
  const rows = result.data?.rows ?? result.data?.data?.rows ?? []
  const total = result.data?.total ?? result.data?.data?.total ?? rows.length
  return { ok: true, data: { rows, total } }
}

/**
 * 会议详情。
 *
 * @param meetingId 会议ID
 * @returns 详情
 */
export async function getMeeting(meetingId: number) {
  return authedRequest<{ data?: MeetingDetail } & MeetingDetail>(`/meeting/${meetingId}`)
}

/**
 * 新建会议。带幂等键时同键重试返回同一真实 meetingId。
 *
 * @param input 建会入参
 * @returns 创建结果
 */
export async function createMeeting(input: CreateMeetingInput) {
  return authedRequest<{ data?: { meetingId?: number } } & { meetingId?: number }>('/meeting', {
    method: 'POST',
    json: {
      title: input.title,
      description: input.description ?? '',
      seriesKey: input.seriesKey ?? '',
      plannedStartTime: input.plannedStartTime ?? null,
    },
    headers: input.idempotencyKey ? { 'X-Idempotency-Key': input.idempotencyKey } : undefined,
  })
}

/**
 * 编辑会议（复用后端 PUT /meeting）。
 *
 * @param input 会议字段（meetingId 必填）
 * @returns 编辑结果
 */
export async function updateMeeting(input: {
  meetingId: number
  title?: string
  description?: string
  seriesKey?: string
  plannedStartTime?: string | null
}) {
  return authedRequest<unknown>('/meeting', { method: 'PUT', json: input })
}

/**
 * 读取推送通道启用状态（区分「通道未开启」与「尚未推送」）。
 *
 * @returns 通道状态
 */
export async function pushChannels() {
  return authedRequest<{ data?: { feishuEnabled?: boolean; wecomEnabled?: boolean } }>('/meeting/config/push/channels')
}

/**
 * 按幂等键反查已建会议（响应丢失后确认映射，不新建会议）。
 *
 * @param key 幂等键（localMeetingId）
 * @returns 会议或 null
 */
export async function findMeetingByIdempotencyKey(key: string) {
  return authedRequest<{ data?: { meetingId?: number } | null }>('/meeting/idempotency', { query: { key } })
}

/**
 * 带出同系列上期未完成待办。
 *
 * @param seriesKey 会议系列键
 * @returns 未完成待办列表
 */
export async function seriesPending(seriesKey: string, excludeMeetingId?: number | null) {
  const result = await authedRequest<unknown>('/meeting/series/pending', {
    // 排除当前会议，避免把本场待办当成「上期」
    query: { seriesKey, excludeMeetingId: excludeMeetingId ?? undefined },
  })
  if (!result.ok) return result
  // 后端该接口返回 snake_case 字典，这里统一归一化为 camelCase
  const payload = (result.data as { data?: unknown })?.data ?? result.data
  return { ok: true as const, data: { data: normalizeActionList(payload) } }
}

/**
 * 会议逐字稿。
 *
 * @param meetingId 会议ID
 * @returns 逐字稿列表
 */
export async function listTranscripts(meetingId: number) {
  return authedRequest<{ data?: TranscriptItem[] }>(`/meeting/${meetingId}/transcripts`)
}

/**
 * 会议纪要版本与最新正文。
 *
 * @param meetingId 会议ID
 * @returns 纪要结果
 */
export async function getMinutes(meetingId: number) {
  return authedRequest<{ data?: MinutesResult }>(`/meeting/minutes/${meetingId}`)
}

/**
 * 会议录音段列表。
 *
 * @param meetingId 会议ID
 * @returns 录音段
 */
export async function listRecordings(meetingId: number) {
  return authedRequest<{ data?: RecordingItem[] }>(`/meeting/${meetingId}/recordings`)
}

/**
 * 待办分页列表。
 *
 * @param params 查询参数
 * @returns 分页结果
 */
export async function listActions(params: {
  pageNum?: number
  pageSize?: number
  meetingId?: number
  status?: string
} = {}): Promise<import('../shared/types').ApiResult<ActionPage>> {
  const result = await authedRequest<PageEnvelope<unknown>>('/meeting/action/list', {
    query: {
      pageNum: params.pageNum ?? 1,
      pageSize: params.pageSize ?? 50,
      meetingId: params.meetingId,
      status: params.status,
    },
  })
  if (!result.ok) return result
  const rawRows = result.data?.rows ?? result.data?.data?.rows ?? []
  const rows = normalizeActionList(rawRows)
  const total = result.data?.total ?? result.data?.data?.total ?? rows.length
  return { ok: true, data: { rows, total } }
}

/**
 * 在线编辑会议纪要（复用后端 PUT /meeting/minutes/{minutesId}）。
 *
 * @param minutesId 纪要ID
 * @param input 纪要正文与是否另存新版本
 * @returns 保存结果
 */
export async function updateMinutes(
  minutesId: number,
  input: { summaryMd: string; structuredJson?: Record<string, unknown> | null; createNewVersion?: boolean },
) {
  return authedRequest<{ data?: Record<string, unknown> }>(`/meeting/minutes/${minutesId}`, {
    method: 'PUT',
    json: {
      summaryMd: input.summaryMd,
      structuredJson: input.structuredJson ?? null,
      createNewVersion: Boolean(input.createNewVersion),
    },
  })
}

/**
 * 重命名转写原文中的发言人（复用后端 PATCH /meeting/{meetingId}/transcripts/speaker）。
 *
 * @param meetingId 会议ID
 * @param input 原说话人、新说话人或单条逐字稿ID
 * @returns 更新结果
 */
export async function renameSpeaker(
  meetingId: number,
  input: { oldSpeaker?: string; newSpeaker: string; transcriptId?: number },
) {
  return authedRequest<{ data?: { updatedCount?: number } }>(`/meeting/${meetingId}/transcripts/speaker`, {
    method: 'PATCH',
    json: {
      oldSpeaker: input.oldSpeaker ?? '',
      newSpeaker: input.newSpeaker,
      transcriptId: input.transcriptId,
    },
  })
}

/**
 * 推送纪要（复用后端统一 PushChannel，返回各通道回执）。
 *
 * @param minutesId 纪要ID
 * @param input 推送选项
 * @returns 推送回执
 */
export async function pushMinutes(
  minutesId: number,
  input: { feishuChatId?: string; syncDoc?: boolean; sendCard?: boolean; syncActions?: boolean } = {},
) {
  return authedRequest<{ data?: PushReceipt }>(`/meeting/minutes/${minutesId}/push-feishu`, {
    method: 'POST',
    json: input,
  })
}

/**
 * 更新待办状态（勾选完成回写站内状态）。
 *
 * @param action 待办（至少含 actionId 与 status）
 * @returns 结果
 */
export async function updateAction(action: Partial<ActionItem> & { actionId: number }) {
  return authedRequest<unknown>('/meeting/action', { method: 'PUT', json: action })
}
