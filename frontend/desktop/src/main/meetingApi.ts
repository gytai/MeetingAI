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
    },
    headers: input.idempotencyKey ? { 'X-Idempotency-Key': input.idempotencyKey } : undefined,
  })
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
export async function seriesPending(seriesKey: string) {
  return authedRequest<{ data?: ActionItem[] }>('/meeting/series/pending', { query: { seriesKey } })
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
  const result = await authedRequest<PageEnvelope<ActionItem>>('/meeting/action/list', {
    query: {
      pageNum: params.pageNum ?? 1,
      pageSize: params.pageSize ?? 50,
      meetingId: params.meetingId,
      status: params.status,
    },
  })
  if (!result.ok) return result
  const rows = result.data?.rows ?? result.data?.data?.rows ?? []
  const total = result.data?.total ?? result.data?.data?.total ?? rows.length
  return { ok: true, data: { rows, total } }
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
