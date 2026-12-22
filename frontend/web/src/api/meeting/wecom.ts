import request from '@/utils/request'
import type { DataResponse } from '@/types/api/contracts'
import {
  extractWecomToken,
  normalizeDispatchReceipt,
  normalizeWecomDeliveryMode,
  normalizeWecomUserList,
  type NormalizedDispatchReceipt,
  type NormalizedWecomUser,
  type WecomDeliveryMode,
} from '@/utils/wecomMobile'

export type { NormalizedDispatchReceipt, NormalizedWecomUser, WecomDeliveryMode }

export interface WecomOauthUrlResult {
  url: string
}

export interface WecomLoginResult {
  token: string
  accessToken: string
  tokenType: string
  userId?: number
  userName: string
  wecomUserid: string
  displayName: string
  bindId?: number
}

export interface WecomJssdkSignature {
  corpId: string
  agentId: string
  timestamp: number
  nonceStr: string
  signature: string
  mode: string
}

export interface WecomAppTestResult {
  ok: boolean
  mode?: string
  latencyMs?: number
  message?: string
  token?: string
  jsapiTicket?: string
}

export interface WecomBindUserResult {
  bindId?: number
  userId?: number
  corpId: string
  wecomUserid: string
  wecomName: string
}

export interface MeetingAttendeeItem {
  attendeeId?: number
  meetingId?: number
  userId?: number | null
  wecomUserid?: string | null
  displayName?: string | null
  role?: string
  createTime?: string | null
}

export interface MeetingAttendeePayload {
  userId?: number | null
  wecomUserid: string
  displayName: string
  role?: string
}

export type DispatchMinutesWecomResult = NormalizedDispatchReceipt & {
  raw?: Record<string, unknown>
}

export interface VoiceprintStatus {
  enrolled: boolean
  userId?: number | null
  wecomUserid?: string | null
  displayName?: string | null
  speakerLabel?: string
  sampleCount: number
  engineVersion: string
  dimension: number
  updatedAt?: string | null
}

export interface VoiceprintEnrollResult {
  enrolled: boolean
  sampleCount: number
  dimension: number
  speakerLabel?: string
}

export interface BindSpeakerPayload {
  speakerLabel: string
  displayName: string
  wecomUserid?: string | null
  userId?: number | null
  enrollVoiceprint?: boolean
}

export interface BindSpeakerResult {
  speakerLabel: string
  displayName: string
  updated: number
}

type RawRecord = Record<string, unknown>

const PUBLIC_HEADERS = { isToken: false, repeatSubmit: false }
const UPLOAD_HEADERS = {
  'Content-Type': 'multipart/form-data',
  repeatSubmit: false,
  encrypt: false,
}

function isRecord(value: unknown): value is RawRecord {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function asString(value: unknown): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

function asNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return undefined
}

function normalizeAttendee(raw: unknown): MeetingAttendeeItem | null {
  if (!isRecord(raw)) return null
  const wecomUserid = asString(raw.wecomUserid ?? raw.wecom_userid)
  const displayName = asString(raw.displayName ?? raw.display_name)
  if (!wecomUserid && !displayName) return null
  const item: MeetingAttendeeItem = {
    wecomUserid,
    displayName,
    role: asString(raw.role) || 'attendee',
  }
  const attendeeId = asNumber(raw.attendeeId ?? raw.attendee_id)
  if (attendeeId !== undefined) item.attendeeId = attendeeId
  const meetingId = asNumber(raw.meetingId ?? raw.meeting_id)
  if (meetingId !== undefined) item.meetingId = meetingId
  const userId = asNumber(raw.userId ?? raw.user_id)
  if (userId !== undefined) item.userId = userId
  const createTime = asString(raw.createTime ?? raw.create_time)
  if (createTime) item.createTime = createTime
  return item
}

function normalizeAttendeeList(input: unknown): MeetingAttendeeItem[] {
  if (!Array.isArray(input)) return []
  return input
    .map((item) => normalizeAttendee(item))
    .filter((item): item is MeetingAttendeeItem => item !== null)
}

/* ==================== 企微 OAuth 免登与 JSSDK ==================== */

export function getWecomOauthUrl(redirectUri = '', state = 'wecom_login') {
  return request<DataResponse<WecomOauthUrlResult>>({
    url: '/wecom/auth/oauth-url',
    method: 'get',
    params: { redirect_uri: redirectUri, state },
    headers: PUBLIC_HEADERS,
  })
}

export async function loginByWecomCode(payload: {
  code?: string
  mockUserid?: string
  mockName?: string
}): Promise<DataResponse<WecomLoginResult>> {
  const res = await request<DataResponse<RawRecord>>({
    url: '/wecom/auth/login',
    method: 'post',
    data: {
      code: payload.code || '',
      mock_userid: payload.mockUserid || undefined,
      mock_name: payload.mockName || undefined,
    },
    headers: PUBLIC_HEADERS,
  })
  const data = isRecord(res.data) ? res.data : {}
  const login: WecomLoginResult = {
    token: extractWecomToken(data),
    accessToken: asString(data.access_token ?? data.accessToken),
    tokenType: asString(data.token_type ?? data.tokenType) || 'Bearer',
    userName: asString(data.user_name ?? data.userName),
    wecomUserid: asString(data.wecom_userid ?? data.wecomUserid),
    displayName: asString(data.display_name ?? data.displayName),
  }
  const userId = asNumber(data.user_id ?? data.userId)
  if (userId !== undefined) login.userId = userId
  const bindId = asNumber(data.bind_id ?? data.bindId)
  if (bindId !== undefined) login.bindId = bindId
  return { ...res, data: login }
}

export function getWecomJssdkConfig(url: string) {
  return request<DataResponse<WecomJssdkSignature>>({
    url: '/wecom/jssdk-config',
    method: 'get',
    params: { url },
  })
}

/* ==================== 企微用户绑定与连通测试 ==================== */

export async function listWecomUsers(keyword = ''): Promise<DataResponse<NormalizedWecomUser[]>> {
  const res = await request<DataResponse<unknown>>({
    url: '/wecom/users',
    method: 'get',
    params: keyword ? { keyword } : undefined,
  })
  return { ...res, data: normalizeWecomUserList(res.data) }
}

export async function bindWecomUser(payload: {
  userId: number
  wecomUserid: string
  corpId?: string
  wecomName?: string
  avatarUrl?: string
  deptName?: string
}): Promise<DataResponse<WecomBindUserResult>> {
  const res = await request<DataResponse<RawRecord>>({
    url: '/wecom/users/bind',
    method: 'post',
    data: {
      user_id: payload.userId,
      wecom_userid: payload.wecomUserid,
      corp_id: payload.corpId || '',
      wecom_name: payload.wecomName || '',
      avatar_url: payload.avatarUrl || '',
      dept_name: payload.deptName || '',
    },
    headers: { repeatSubmit: false },
  })
  const data = isRecord(res.data) ? res.data : {}
  const result: WecomBindUserResult = {
    corpId: asString(data.corp_id ?? data.corpId),
    wecomUserid: asString(data.wecom_userid ?? data.wecomUserid),
    wecomName: asString(data.wecom_name ?? data.wecomName),
  }
  const bindId = asNumber(data.bind_id ?? data.bindId)
  if (bindId !== undefined) result.bindId = bindId
  const userId = asNumber(data.user_id ?? data.userId)
  if (userId !== undefined) result.userId = userId
  return { ...res, data: result }
}

export function testWecomApp(payload?: { corpId?: string; agentId?: string; secret?: string }) {
  return request<DataResponse<WecomAppTestResult>>({
    url: '/wecom/test',
    method: 'post',
    data: payload
      ? {
          corpId: payload.corpId ?? '',
          agentId: payload.agentId ?? '',
          secret: payload.secret ?? '',
        }
      : undefined,
    headers: { repeatSubmit: false },
    timeout: 20000,
  })
}

/* ==================== 会议参会人名册 ==================== */

export async function getMeetingAttendees(
  meetingId: number | string
): Promise<DataResponse<MeetingAttendeeItem[]>> {
  const res = await request<DataResponse<unknown>>({
    url: `/meeting/${meetingId}/attendees`,
    method: 'get',
  })
  return { ...res, data: normalizeAttendeeList(res.data) }
}

export async function updateMeetingAttendees(
  meetingId: number | string,
  attendees: MeetingAttendeePayload[]
): Promise<DataResponse<MeetingAttendeeItem[]>> {
  const payload = attendees.map((item) => ({
    user_id: item.userId ?? null,
    wecom_userid: item.wecomUserid,
    display_name: item.displayName,
    role: item.role || 'attendee',
  }))
  const res = await request<DataResponse<unknown>>({
    url: `/meeting/${meetingId}/attendees`,
    method: 'put',
    data: payload,
    headers: { repeatSubmit: false },
  })
  return { ...res, data: normalizeAttendeeList(res.data) }
}

/* ==================== 纪要企微精准分发 ==================== */

export async function dispatchMinutesWecom(
  minutesId: number | string
): Promise<DataResponse<DispatchMinutesWecomResult>> {
  const res = await request<DataResponse<RawRecord>>({
    url: `/meeting/minutes/${minutesId}/dispatch-wecom`,
    method: 'post',
    timeout: 60000,
    headers: { repeatSubmit: false },
  })
  const raw = isRecord(res.data) ? res.data : {}
  return { ...res, data: { ...normalizeDispatchReceipt(raw), raw } }
}

/* ==================== 员工声纹建档与说话人绑定 ==================== */

export function getMyVoiceprint() {
  return request<DataResponse<VoiceprintStatus>>({
    url: '/meeting/voiceprint/me',
    method: 'get',
  })
}

export async function enrollVoiceprint(
  file: File | Blob,
  fileName = 'voiceprint.wav'
): Promise<DataResponse<VoiceprintEnrollResult>> {
  const formData = new FormData()
  formData.append('file', file, fileName)
  const res = await request<DataResponse<RawRecord>>({
    url: '/meeting/voiceprint/enroll',
    method: 'post',
    data: formData,
    timeout: 60000,
    headers: UPLOAD_HEADERS,
  })
  const data = isRecord(res.data) ? res.data : {}
  const result: VoiceprintEnrollResult = {
    enrolled: Boolean(data.enrolled ?? true),
    sampleCount: asNumber(data.sample_count ?? data.sampleCount) ?? 0,
    dimension: asNumber(data.dimension) ?? 0,
  }
  const speakerLabel = asString(data.speaker_label ?? data.speakerLabel)
  if (speakerLabel) result.speakerLabel = speakerLabel
  return {
    ...res,
    data: result,
  }
}

export function deleteMyVoiceprint() {
  return request<DataResponse<{ deleted: number }>>({
    url: '/meeting/voiceprint/me',
    method: 'delete',
  })
}

export async function bindMeetingSpeaker(
  meetingId: number | string,
  payload: BindSpeakerPayload
): Promise<DataResponse<BindSpeakerResult>> {
  const res = await request<DataResponse<RawRecord>>({
    url: `/meeting/${meetingId}/speakers/bind`,
    method: 'post',
    data: {
      speaker_label: payload.speakerLabel,
      display_name: payload.displayName,
      wecom_userid: payload.wecomUserid || undefined,
      user_id: payload.userId ?? undefined,
      enroll_voiceprint: Boolean(payload.enrollVoiceprint),
    },
    headers: { repeatSubmit: false },
  })
  const data = isRecord(res.data) ? res.data : {}
  return {
    ...res,
    data: {
      speakerLabel: asString(data.speaker_label ?? data.speakerLabel) || payload.speakerLabel,
      displayName: asString(data.display_name ?? data.displayName) || payload.displayName,
      updated: asNumber(data.updated) ?? 0,
    },
  }
}

