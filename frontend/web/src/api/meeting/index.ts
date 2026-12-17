import request from '@/utils/request'
import { getToken } from '@/utils/auth'
import type {
  ApiResponse,
  DataResponse,
  DateRangeQuery,
  EntityId,
  IdBatch,
  PageQuery,
  PageResponse,
  RowsResponse,
} from '@/types/api/contracts'

export type MeetingStatus = '0' | '1' | '2' | '3'
export type MinutesSyncStatus = 'empty' | 'missing' | 'stale' | 'synced' | 'generating'
export type InterjectMode = '0' | '1' | '2'
export type InsightCategory =
  | 'logic_conflict'
  | 'data_anomaly'
  | 'schedule_conflict'
  | 'missing_risk'
  | 'rule_violation'
  | 'factual_error'
  | 'summary'
  | string
export type InsightNotifyType = '0' | '1' | '2'
export type InsightFeedback = '0' | '1' | '2'
export type ActionPriority = '1' | '2' | '3'
export type ActionStatus = '0' | '1' | '2' | '3'
export type AvatarState = 'listening' | 'thinking' | 'speaking' | 'alert' | 'followup'

export interface MeetingItem {
  meetingId: number
  title: string
  description?: string | null
  contextRules?: string | null
  status: MeetingStatus
  wakeWord: string
  interjectMode: InterjectMode
  severityThreshold: number
  cooldownSeconds: number
  feishuChatId?: string | null
  feishuChatName?: string | null
  hostUserId?: number | null
  hostUserName?: string | null
  deptId?: number | null
  rollingSummary?: string | null
  audioFilePath?: string | null
  startTime?: string | null
  endTime?: string | null
  createBy?: string | null
  createTime?: string | null
  updateBy?: string | null
  updateTime?: string | null
  remark?: string | null
  transcriptCount?: number
  insightCount?: number
  qaCount?: number
  actionCount?: number
  latestMinutesVersion?: number | null
  minutesSyncStatus?: MinutesSyncStatus | null
  needsMinutesRegenerate?: boolean
  pendingTranscriptCount?: number
  minutesSyncHint?: string | null
}

export interface MeetingQuery extends PageQuery, DateRangeQuery {
  title?: string
  status?: MeetingStatus | ''
}

export interface MeetingForm {
  meetingId?: number
  title: string
  description?: string
  contextRules?: string
  wakeWord: string
  interjectMode: InterjectMode
  severityThreshold: number
  cooldownSeconds: number
  feishuChatId?: string
  feishuChatName?: string
  remark?: string
}

export interface MeetingEndRequest {
  autoGenerateMinutes?: boolean
}

export interface MeetingEndResult {
  meetingId: number
  status: MeetingStatus
  minutesId?: number | null
  minutesVersion?: number | null
  actionCount?: number
}

export interface TranscriptItem {
  transcriptId?: number
  meetingId?: number
  seqNo: number
  speakerLabel: string
  content: string
  startMs: number
  endMs: number
  isFinal: boolean | number
  sourceType?: string
  confidence?: number | null
  createTime?: string | null
}

export interface TranscriptQuery {
  isFinal?: boolean | number
  speakerLabel?: string
}

export interface InsightItem {
  insightId: number
  meetingId?: number
  category: InsightCategory
  severity: number
  title: string
  content: string
  spokenScript?: string | null
  triggerQuote?: string | null
  notifyType: InsightNotifyType
  userFeedback: InsightFeedback
  cooldownSeconds?: number
  createTime?: string | null
  updateTime?: string | null
}

export interface InsightQuery {
  category?: string
  minSeverity?: number
  userFeedback?: InsightFeedback
}

export interface QaLogItem {
  qaId?: number
  meetingId?: number
  turnId: string
  inputType?: string
  askerLabel?: string
  question: string
  fullAnswer: string
  spokenAnswer: string
  wasInterrupted: boolean | number
  interruptedCharIdx?: number | null
  interruptedAudioMs?: number | null
  firstTokenMs?: number | null
  createTime?: string | null
}

export interface MinutesStructuredJson {
  summary?: string
  topics?: Array<string | { title?: string; summary?: string; conclusion?: string }>
  decisions?: Array<string | { title?: string; detail?: string }>
  openIssues?: Array<string | { title?: string; detail?: string; owner?: string }>
  divergences?: Array<string | { topic?: string; detail?: string }>
  risks?: Array<string | { title?: string; detail?: string; severity?: number }>
  participants?: string[]
  [key: string]: unknown
}

export interface MeetingMinutesItem {
  minutesId: number
  meetingId: number
  version: number
  summaryMd: string
  structuredJson?: MinutesStructuredJson | string | null
  feishuDocToken?: string | null
  feishuDocUrl?: string | null
  feishuMsgId?: string | null
  pushStatus: '0' | '1' | '2'
  pushTime?: string | null
  createBy?: string | null
  createTime?: string | null
  updateBy?: string | null
  updateTime?: string | null
}

export interface MeetingMinutesDetail {
  meeting?: MeetingItem | null
  generating?: boolean
  minutesSyncStatus?: MinutesSyncStatus | null
  needsMinutesRegenerate?: boolean
  pendingTranscriptCount?: number
  minutesSyncHint?: string | null
  versions?: MeetingMinutesItem[]
  latest?: MeetingMinutesItem | null
  actions?: ActionItem[]
}

export interface UpdateMinutesRequest {
  summaryMd: string
  structuredJson?: MinutesStructuredJson | null
  createNewVersion?: boolean
}

export interface PushFeishuRequest {
  feishuChatId: string
  syncDoc: boolean
  sendCard: boolean
  syncActions: boolean
}

export interface PushFeishuResult {
  mode: string
  feishuDocToken?: string | null
  feishuDocUrl?: string | null
  feishuMsgId?: string | null
  syncedActionCount: number
  pushStatus: '0' | '1' | '2'
  pushTime?: string | null
}

export interface ActionItem {
  actionId: number
  meetingId: number
  meetingTitle?: string | null
  minutesId?: number | null
  taskTitle: string
  taskDetail?: string | null
  assigneeName?: string | null
  assigneeUserId?: number | null
  feishuOpenId?: string | null
  priority: ActionPriority
  dueDate?: string | null
  feishuTaskGuid?: string | null
  status: ActionStatus
  createBy?: string | null
  createTime?: string | null
  updateTime?: string | null
}

export interface ActionQuery extends PageQuery {
  meetingId?: number
  status?: ActionStatus | ''
  assigneeName?: string
  priority?: ActionPriority | ''
  taskTitle?: string
}

export interface ActionForm {
  actionId?: number
  meetingId: number
  minutesId?: number | null
  taskTitle: string
  taskDetail?: string
  assigneeName?: string
  assigneeUserId?: number | null
  feishuOpenId?: string
  priority: ActionPriority
  dueDate?: string | null
  status: ActionStatus
}

export interface SyncActionFeishuResult {
  actionId: number
  feishuTaskGuid: string
  mode?: string
}

export interface MeetingAIConfig {
  mode: 'auto' | 'mock' | 'cloud'
  effectiveMode?: string
  llmProvider: string
  llmBaseUrl: string
  llmApiKey: string
  llmApiKeyConfigured?: boolean
  llmFastModel: string
  llmStrongModel: string
  llmFallbackModel: string
  asrProvider: string
  asrModel: string
  ttsProvider: string
  ttsVoice: string
  slowBrainInterval: number
  slowBrainThreshold: number
  slowBrainCooldown: number
  followupWindow: number
  feishuMode: 'mock' | 'real'
  feishuAppId: string
  feishuAppSecret: string
  feishuAppSecretConfigured?: boolean
  feishuDefaultChatId: string
}

export interface AIConfigTestResult {
  mode?: string
  effectiveMode?: string
  llmOk?: boolean
  llmLatencyMs?: number
  llmMessage?: string
  feishuMode?: string
  feishuOk?: boolean
  feishuLatencyMs?: number
  feishuMessage?: string
  latencyMs?: number
  message?: string
  details?: Record<string, unknown>
}

export interface FeishuChatItem {
  chatId: string
  name: string
  description?: string
  memberCount?: number
  mode?: string
}

/* ==================== WebSocket 协议类型 ==================== */

export interface WsClientEnvelope<T = Record<string, unknown>> {
  type: 'AUDIO_CHUNK' | 'SIMULATE_SPEECH' | 'TEXT_QUERY' | 'INTERRUPT' | 'CONTROL' | 'PING'
  requestId?: string
  payload: T
}

export interface WsSessionReadyPayload {
  meetingId: number
  title?: string
  state?: string
  wakeWord?: string
  interjectMode?: InterjectMode
  providerMode?: string
  rollingSummary?: string
}

export interface WsTranscriptUpdatePayload {
  transcriptId?: number
  seqNo: number
  speakerLabel: string
  content: string
  startMs: number
  endMs: number
  isFinal: boolean
}

export interface WsAvatarStatePayload {
  state: string
  emotion?: string
  reason?: string
  turnId?: string
  followupRemainSec?: number
}

export interface WsQaDeltaPayload {
  turnId: string
  question?: string
  delta: string
  accumulatedText: string
  isFinal: boolean
}

export interface WsTtsAudioPayload {
  turnId: string
  seq: number
  text: string
  audioBase64?: string
  audioFormat: 'mp3' | 'pcm' | 'browser_tts' | string
  durationMs: number
  lipSyncLevels?: number[]
  charStart: number
  charEnd: number
  isEnd: boolean
}

export interface WsQaDonePayload {
  turnId: string
  qaId?: number
  fullAnswer: string
  spokenAnswer: string
  wasInterrupted: boolean
  firstTokenMs?: number
}

export interface WsInterruptedAckPayload {
  turnId: string
  spokenAnswer: string
  discardedChars: number
  state?: string
}

export interface WsProactiveInsightPayload {
  insightId: number
  category: InsightCategory
  severity: number
  title: string
  content: string
  spokenScript?: string
  triggerQuote?: string
  notifyType: InsightNotifyType
  cooldownSeconds?: number
}

export interface WsRollingSummaryPayload {
  summary: string
  updatedAt?: string
  turnCount?: number
}

export interface WsSpeakerRenamedPayload {
  oldSpeaker: string
  newSpeaker: string
  transcriptId?: number | null
}

export interface WsErrorPayload {
  code?: string
  message: string
}

export interface WsServerEnvelope<T = Record<string, unknown>> {
  type:
    | 'SESSION_READY'
    | 'TRANSCRIPT_UPDATE'
    | 'AVATAR_STATE'
    | 'QA_DELTA'
    | 'TTS_AUDIO'
    | 'QA_DONE'
    | 'INTERRUPTED_ACK'
    | 'PROACTIVE_INSIGHT'
    | 'ROLLING_SUMMARY'
    | 'SPEAKER_RENAMED'
    | 'ERROR'
    | 'PONG'
  ts?: number
  payload: T
}

/* ==================== 工具函数 ==================== */

export function buildMeetingWsUrl(meetingId: number | string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const baseApi = (import.meta.env.VITE_APP_BASE_API || '/dev-api').replace(/\/$/, '')
  const token = encodeURIComponent(getToken() || '')
  return `${protocol}//${window.location.host}${baseApi}/ws/meeting/${meetingId}?token=${token}`
}

function joinIds(ids: IdBatch): string {
  return Array.isArray(ids) ? ids.join(',') : String(ids)
}

/* ==================== 1. 会议管理接口 ==================== */

export function listMeetings(query: MeetingQuery) {
  return request<PageResponse<MeetingItem>>({
    url: '/meeting/list',
    method: 'get',
    params: query,
  })
}

export function getMeeting(meetingId: EntityId) {
  return request<DataResponse<MeetingItem>>({
    url: `/meeting/${meetingId}`,
    method: 'get',
  })
}

export function addMeeting(data: MeetingForm) {
  return request<DataResponse<MeetingItem>>({
    url: '/meeting',
    method: 'post',
    data,
  })
}

export function updateMeeting(data: MeetingForm) {
  return request<ApiResponse>({
    url: '/meeting',
    method: 'put',
    data,
  })
}

export function delMeeting(meetingIds: IdBatch) {
  return request<ApiResponse>({
    url: `/meeting/${joinIds(meetingIds)}`,
    method: 'delete',
  })
}

export function startMeeting(meetingId: EntityId) {
  return request<DataResponse<MeetingItem>>({
    url: `/meeting/${meetingId}/start`,
    method: 'post',
    headers: { repeatSubmit: false },
  })
}

export function endMeeting(meetingId: EntityId, data: MeetingEndRequest = { autoGenerateMinutes: true }) {
  return request<DataResponse<MeetingEndResult>>({
    url: `/meeting/${meetingId}/end`,
    method: 'post',
    data,
    timeout: 180000,
    headers: { repeatSubmit: false },
  })
}

export function listMeetingTranscripts(meetingId: EntityId, params?: TranscriptQuery) {
  return request<DataResponse<TranscriptItem[]> | RowsResponse<TranscriptItem>>({
    url: `/meeting/${meetingId}/transcripts`,
    method: 'get',
    params,
  })
}

export function listMeetingInsights(meetingId: EntityId, params?: InsightQuery) {
  return request<DataResponse<InsightItem[]> | RowsResponse<InsightItem>>({
    url: `/meeting/${meetingId}/insights`,
    method: 'get',
    params,
  })
}

export function feedbackInsight(insightId: EntityId, userFeedback: InsightFeedback) {
  return request<ApiResponse>({
    url: `/meeting/insight/${insightId}/feedback`,
    method: 'patch',
    data: { userFeedback },
  })
}

export function listMeetingQaLogs(meetingId: EntityId) {
  return request<DataResponse<QaLogItem[]> | RowsResponse<QaLogItem>>({
    url: `/meeting/${meetingId}/qa-logs`,
    method: 'get',
  })
}

/* ==================== 2. 会议纪要与飞书同步接口 ==================== */

export function getMeetingMinutes(meetingId: EntityId) {
  return request<DataResponse<MeetingMinutesDetail | MeetingMinutesItem[]>>({
    url: `/meeting/minutes/${meetingId}`,
    method: 'get',
  })
}

export function generateMeetingMinutes(meetingId: EntityId) {
  return request<DataResponse<MeetingMinutesItem>>({
    url: `/meeting/minutes/${meetingId}/generate`,
    method: 'post',
    timeout: 180000,
    headers: { repeatSubmit: false },
  })
}

export function updateMeetingMinutes(minutesId: EntityId, data: UpdateMinutesRequest) {
  return request<DataResponse<MeetingMinutesItem>>({
    url: `/meeting/minutes/${minutesId}`,
    method: 'put',
    data,
  })
}

export function exportMeetingMinutes(minutesId: EntityId) {
  return request<Blob>({
    url: `/meeting/minutes/${minutesId}/export`,
    method: 'get',
    responseType: 'blob',
    headers: {
      encrypt: false,
      encryptResponse: false,
    },
  })
}

export function pushMinutesToFeishu(minutesId: EntityId, data: PushFeishuRequest) {
  return request<DataResponse<PushFeishuResult>>({
    url: `/meeting/minutes/${minutesId}/push-feishu`,
    method: 'post',
    data,
    timeout: 30000,
    headers: { repeatSubmit: false },
  })
}

/* ==================== 3. 会议待办/行动项接口 ==================== */

export function listMeetingActions(query: ActionQuery) {
  return request<PageResponse<ActionItem>>({
    url: '/meeting/action/list',
    method: 'get',
    params: query,
  })
}

export function addMeetingAction(data: ActionForm) {
  return request<DataResponse<ActionItem>>({
    url: '/meeting/action',
    method: 'post',
    data,
  })
}

export function updateMeetingAction(data: ActionForm) {
  return request<ApiResponse>({
    url: '/meeting/action',
    method: 'put',
    data,
  })
}

export function delMeetingAction(actionIds: IdBatch) {
  return request<ApiResponse>({
    url: `/meeting/action/${joinIds(actionIds)}`,
    method: 'delete',
  })
}

export function syncActionToFeishu(actionId: EntityId) {
  return request<DataResponse<SyncActionFeishuResult>>({
    url: `/meeting/action/${actionId}/sync-feishu`,
    method: 'post',
    timeout: 20000,
    headers: { repeatSubmit: false },
  })
}

/* ==================== 4. AI 引擎与飞书配置接口 ==================== */

export function getMeetingAIConfig() {
  return request<DataResponse<MeetingAIConfig>>({
    url: '/meeting/config/ai',
    method: 'get',
  })
}

export function updateMeetingAIConfig(data: Partial<MeetingAIConfig>) {
  return request<ApiResponse>({
    url: '/meeting/config/ai',
    method: 'put',
    data,
  })
}

export function testMeetingAIConfig(data?: Partial<MeetingAIConfig>) {
  return request<DataResponse<AIConfigTestResult>>({
    url: '/meeting/config/ai/test',
    method: 'post',
    data,
    timeout: 25000,
    headers: { repeatSubmit: false },
  })
}

export function listFeishuChats() {
  return request<DataResponse<FeishuChatItem[]> | RowsResponse<FeishuChatItem>>({
    url: '/meeting/config/feishu/chats',
    method: 'get',
  })
}

/* ==================== 响应提取辅助 ==================== */

export function unwrapListResponse<T>(
  res: DataResponse<T[]> | RowsResponse<T> | null | undefined
): T[] {
  if (!res) return []
  if ('rows' in res && Array.isArray(res.rows)) {
    return res.rows
  }
  if ('data' in res && Array.isArray(res.data)) {
    return res.data
  }
  return []
}
