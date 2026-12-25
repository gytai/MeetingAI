import request from '@/utils/request'
import { getToken } from '@/utils/auth'
import type { MeetingAttendeeItem, WecomDeliveryMode } from './wecom'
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

export * from './wecom'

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
  /** 创建人姓名（后端按 createBy 关联未删除 SysUser.nick_name，找不到时为 —） */
  creatorName?: string | null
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
  recordingCount?: number
  pendingRecordingCount?: number
  reprocessing?: boolean
  plannedStartTime?: string | null
  plannedEndTime?: string | null
  location?: string | null
  wecomScheduleId?: string | null
  attendees?: MeetingAttendeeItem[] | null
  syncWecomSchedule?: boolean
  seriesKey?: string | null
}

export type MeetingScope = 'mine' | 'all'

export interface MeetingQuery extends PageQuery, DateRangeQuery {
  title?: string
  status?: MeetingStatus | ''
  scope?: MeetingScope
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
  seriesKey?: string
  plannedStartTime?: string | null
  plannedEndTime?: string | null
  location?: string
  attendees?: MeetingAttendeeItem[]
  syncWecomSchedule?: boolean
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
  recordingCount?: number
  pendingRecordingCount?: number
  minutesSkippedReason?: string
}

export type RecordingSourceType = 'online_recording' | 'offline_import' | string
export type RecordingTranscribeStatus = 'pending' | 'transcribing' | 'completed' | 'failed' | string

export interface MeetingRecordingItem {
  recordingId: number
  meetingId: number
  title: string
  sourceType: RecordingSourceType
  fileName: string
  filePath?: string
  fileSize: number
  mimeType: string
  durationMs: number
  transcribeStatus: RecordingTranscribeStatus
  transcribeError?: string | null
  transcriptCount: number
  transcribedAt?: string | null
  createBy?: string | null
  createTime?: string | null
  updateTime?: string | null
}

export interface ImportRecordingsResult {
  meeting: MeetingItem
  recordings: MeetingRecordingItem[]
}

export interface ReprocessRecordingsRequest {
  recordingIds?: number[]
  retranscribeAll?: boolean
  regenerateMinutes?: boolean
  background?: boolean
}

export interface ReprocessRecordingsStatus {
  meetingId: number
  running: boolean
  stage: 'idle' | 'transcribing' | 'summarizing' | 'completed' | 'failed' | string
  totalRecordings: number
  completedRecordings: number
  failedRecordings: number
  currentRecordingTitle: string
  transcriptCountAdded: number
  minutesGenerated: boolean
  minutesId?: number | null
  minutesVersion?: number | null
  error: string
  message: string
}

export interface MeetingServiceHealth {
  mode: string
  effectiveMode: string
  asrOk: boolean
  asrLatencyMs: number
  asrMessage: string
  llmOk: boolean
  llmLatencyMs: number
  llmMessage: string
  allOk: boolean
  checkedAt?: string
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

export interface MinutesAnalysisHeroMeta {
  meetingDate: string
  topicCount: number
  durationLabel: string
  participantCount?: number
}

export interface MinutesAnalysisHero {
  category: string
  title: string
  timeLabel: string
  subtitle: string
  tags: string[]
  meta: MinutesAnalysisHeroMeta
}

export interface MinutesAnalysisOutlineItem {
  segmentId: string
  title: string
  timeRange: string
  accentColor: string
}

export interface MinutesAnalysisChapterOverview {
  segmentId: string
  timestamp: string
  title: string
  summary: string
}

export interface MinutesAnalysisBulletGroup {
  title: string
  icon?: string
  bullets: string[]
}

export interface MinutesAnalysisCompareColumn {
  title: string
  bullets: string[]
}

export interface MinutesAnalysisSpeakerQuote {
  style: 'quote_mark' | 'speaker_badge' | string
  speaker: string
  quote: string
}

export interface MinutesAnalysisModule {
  no: number
  title: string
  kind: 'list_watermark' | 'list_cards' | 'compare' | 'speakers' | 'insights' | string
  groups?: MinutesAnalysisBulletGroup[]
  compare?: {
    left: MinutesAnalysisCompareColumn
    right: MinutesAnalysisCompareColumn
  } | null
  quotes?: MinutesAnalysisSpeakerQuote[]
  insights?: string[]
}

export interface MinutesAnalysisSegment {
  segmentId: string
  title: string
  timeRange: string
  summary: string
  accentColor: string
  calloutParagraphs: string[]
  modules: MinutesAnalysisModule[]
}

export interface MinutesAnalysisSpeakerStat {
  speaker: string
  turnCount: number
  charCount: number
  ratio: number
  durationSec: number
  keyPoints: string[]
}

export interface MinutesAnalysisSceneScore {
  dimension: string
  score: number
  comment: string
}

export interface MinutesAnalysisSceneInsight {
  overallScore: number
  sceneType: string
  executiveSummary: string
  dimensions: MinutesAnalysisSceneScore[]
  highlights: string[]
  risksAndGaps: string[]
  speakerStats: MinutesAnalysisSpeakerStat[]
}

export interface MinutesAnalysisReport {
  schemaVersion: string
  generatedAt: string
  sourceMinutesId?: number | null
  sourceVersion?: number | null
  hero: MinutesAnalysisHero
  outline: MinutesAnalysisOutlineItem[]
  chapters: MinutesAnalysisChapterOverview[]
  segments: MinutesAnalysisSegment[]
  sceneInsight: MinutesAnalysisSceneInsight
  disclaimer: string
}

export interface MeetingMinutesAnalysisResponse {
  meetingId: number
  meetingTitle?: string
  minutesId?: number | null
  version?: number | null
  analyzing: boolean
  hasAnalysis: boolean
  analysisReport?: MinutesAnalysisReport | null
  needsMinutesRegenerate?: boolean
  minutesSyncHint?: string
}

export interface AnalyzeMinutesRequest {
  minutesId?: number | null
  forceRegenerate?: boolean
  background?: boolean
}

export interface MinutesStructuredJson {
  summary?: string
  topics?: Array<string | { title?: string; summary?: string; conclusion?: string }>
  decisions?: Array<string | { title?: string; detail?: string }>
  openIssues?: Array<string | { title?: string; detail?: string; owner?: string }>
  divergences?: Array<string | { topic?: string; detail?: string }>
  risks?: Array<string | { title?: string; detail?: string; severity?: number }>
  participants?: string[]
  analysisReport?: MinutesAnalysisReport | null
  analysis_report?: MinutesAnalysisReport | null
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
  wecomPushStatus?: '0' | '1' | '2' | null
  wecomPushTime?: string | null
  wecomPushMessage?: string | null
}

export interface MeetingMinutesDetail {
  meeting?: MeetingItem | null
  generating?: boolean
  analyzing?: boolean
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
  wecomUserid?: string | null
  wecomCardTaskId?: string | null
  completedTime?: string | null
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
  scope?: MeetingScope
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
  feishuMode: 'mock' | 'real' | 'webhook'
  feishuAppId: string
  feishuAppSecret: string
  feishuAppSecretConfigured?: boolean
  feishuDefaultChatId: string
  feishuBotName?: string
  feishuBotAvatar?: string
  feishuWebhookUrl?: string
  feishuWebhookSecret?: string
  feishuWebhookSecretConfigured?: boolean
  pushFeishuEnabled?: string
  pushWecomEnabled?: string
  pushWecomWebhookUrl?: string
  pushWecomSecret?: string
  pushWecomSecretConfigured?: boolean
  pushWecomDeliveryMode?: WecomDeliveryMode
  remindUpcomingEnabled?: string
  remindUpcomingLeadMinutes?: number
  remindOverdueEnabled?: string
  wecomMode?: 'mock' | 'real'
  wecomCorpId?: string
  wecomAgentId?: string
  wecomSecret?: string
  wecomSecretConfigured?: boolean
  wecomCallbackToken?: string
  wecomCallbackTokenConfigured?: boolean
  wecomCallbackAesKey?: string
  wecomCallbackAesKeyConfigured?: boolean
  wecomAppBaseUrl?: string
  wecomDocExportEnabled?: string
}

export interface PushChannelsStatus {
  feishuEnabled: boolean
  wecomEnabled: boolean
  wecomWebhookConfigured: boolean
  wecomDeliveryMode: WecomDeliveryMode
  wecomAppConfigured: boolean
  wecomMode?: 'mock' | 'real' | string
  remindUpcomingEnabled: boolean
  remindUpcomingLeadMinutes: number
  remindOverdueEnabled: boolean
}

export interface AIConfigTestResult {
  ok?: boolean
  mode?: string
  effectiveMode?: string
  model?: string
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

export interface LlmConfigTestResult {
  ok: boolean
  effectiveMode?: string
  model?: string
  latencyMs: number
  message: string
  llmOk?: boolean
  llmLatencyMs?: number
  llmMessage?: string
}

export interface SpeechConfigTestResult {
  ok: boolean
  effectiveMode?: string
  asrProvider?: string
  asrModel?: string
  asrOk?: boolean
  asrLatencyMs?: number
  latencyMs: number
  asrMessage?: string
  message: string
}

export interface MeetingTtsPreviewRequest {
  mode?: string
  llmBaseUrl?: string
  llmApiKey?: string
  ttsProvider?: string
  ttsVoice?: string
  sampleText?: string
}

export interface MeetingTtsPreviewResult {
  ok: boolean
  requestedProvider: string
  actualProvider: string
  voice: string
  audioFormat: 'mp3' | 'browser_tts' | string
  audioBase64: string
  latencyMs: number
  fallbackUsed: boolean
  message: string
}

export interface FeishuConfigTestResult {
  ok: boolean
  mode?: 'mock' | 'real' | 'webhook' | string
  latencyMs: number
  message: string
  feishuMode?: string
  feishuOk?: boolean
  feishuLatencyMs?: number
  feishuMessage?: string
}

export interface FeishuChatItem {
  chatId: string
  name: string
  description?: string
  memberCount?: number
  mode?: string
}

export type FeishuBrand = 'feishu' | 'lark'

export interface FeishuQrStartResult {
  sessionId: string
  verificationUri: string
  userCode: string
  expiresIn: number
  interval: number
  brand: FeishuBrand
}

export interface FeishuQrPollResult {
  status: 'pending' | 'completed' | 'denied' | 'expired' | 'failed'
  message: string
  interval: number
  appId?: string | null
  botName?: string | null
  botAvatar?: string | null
  openId?: string | null
  tenantBrand?: string | null
  feishuOk?: boolean | null
  feishuMessage?: string | null
  chats?: FeishuChatItem[] | null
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
  /** 会议真实开始时间（UTC RFC3339）；正在进入会议时 REST 可能为空，由 WS 下发 */
  startTime?: string | null
  wakeWord?: string
  interjectMode?: InterjectMode
  providerMode?: string
  rollingSummary?: string
  recordingCount?: number
  pendingRecordingCount?: number
  asrAvailable?: boolean
  llmAvailable?: boolean
  serviceStatusReason?: string
}

export interface WsServiceStatusPayload {
  effectiveMode?: string
  asrAvailable: boolean
  llmAvailable: boolean
  allAvailable: boolean
  asrMessage?: string
  llmMessage?: string
  reason?: string
  recordingOnlyMode?: boolean
}

export interface WsRecordingSavedPayload {
  recordingId: number
  meetingId: number
  title: string
  sourceType: string
  fileName: string
  fileSize: number
  durationMs: number
  transcribeStatus: string
  transcriptCount: number
  recordingCount: number
  pendingRecordingCount: number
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

export interface WsQaStartedPayload {
  turnId: string
  question: string
  askerLabel: string
  inputType: string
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
  reason?: string
}

export interface WsTtsStopPayload {
  turnId?: string
  reason?: string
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

export interface WsInsightVoiceConfirmedPayload {
  insightId: number
  notifyType: '2'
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
  turnId?: string
}

export interface WsServerEnvelope<T = Record<string, unknown>> {
  type:
    | 'SESSION_READY'
    | 'TRANSCRIPT_UPDATE'
    | 'AVATAR_STATE'
    | 'QA_STARTED'
    | 'QA_DELTA'
    | 'TTS_AUDIO'
    | 'TTS_STOP'
    | 'QA_DONE'
    | 'INTERRUPTED_ACK'
    | 'PROACTIVE_INSIGHT'
    | 'INSIGHT_VOICE_CONFIRMED'
    | 'ROLLING_SUMMARY'
    | 'SPEAKER_RENAMED'
    | 'SERVICE_STATUS'
    | 'RECORDING_SAVED'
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

export function getMeetingMinutesAnalysis(
  meetingId: EntityId,
  params?: { minutesId?: number | null }
) {
  return request<DataResponse<MeetingMinutesAnalysisResponse>>({
    url: `/meeting/minutes/${meetingId}/analysis`,
    method: 'get',
    params,
  })
}

export function analyzeMeetingMinutes(meetingId: EntityId, data?: AnalyzeMinutesRequest) {
  return request<DataResponse<MeetingMinutesAnalysisResponse>>({
    url: `/meeting/minutes/${meetingId}/analyze`,
    method: 'post',
    data: data ?? {},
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

export function testMeetingLlmConfig(data?: Partial<MeetingAIConfig>) {
  return request<DataResponse<LlmConfigTestResult>>({
    url: '/meeting/config/llm/test',
    method: 'post',
    data,
    timeout: 25000,
    headers: { repeatSubmit: false },
  })
}

export function testMeetingSpeechConfig(data?: Partial<MeetingAIConfig>) {
  return request<DataResponse<SpeechConfigTestResult>>({
    url: '/meeting/config/speech/test',
    method: 'post',
    data,
    timeout: 20000,
    headers: { repeatSubmit: false },
  })
}

export function previewMeetingTts(data?: MeetingTtsPreviewRequest) {
  return request<DataResponse<MeetingTtsPreviewResult>>({
    url: '/meeting/config/speech/tts-preview',
    method: 'post',
    data,
    timeout: 30000,
    headers: { repeatSubmit: false },
  })
}

export function testFeishuConfig(data?: Partial<MeetingAIConfig>) {
  return request<DataResponse<FeishuConfigTestResult>>({
    url: '/meeting/config/feishu/test',
    method: 'post',
    data,
    timeout: 25000,
    headers: { repeatSubmit: false },
  })
}

export function getPushChannels() {
  return request<DataResponse<PushChannelsStatus>>({
    url: '/meeting/config/push/channels',
    method: 'get',
  })
}

export function getMeetingAIServiceHealth() {
  return request<DataResponse<MeetingServiceHealth>>({
    url: '/meeting/config/ai/health',
    method: 'get',
    timeout: 12000,
  })
}

/* ==================== 5. 录音留存、离线导入与对话原文接口 ==================== */

export function listMeetingRecordings(meetingId: EntityId) {
  return request<DataResponse<MeetingRecordingItem[]>>({
    url: `/meeting/${meetingId}/recordings`,
    method: 'get',
  })
}

export function uploadMeetingRecordings(meetingId: EntityId, files: File[]) {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  return request<DataResponse<MeetingRecordingItem[]>>({
    url: `/meeting/${meetingId}/recordings/upload`,
    method: 'post',
    data: formData,
    timeout: 300000,
    headers: {
      'Content-Type': 'multipart/form-data',
      repeatSubmit: false,
      encrypt: false,
    },
  })
}

export function importRecordingsAsMeeting(payload: {
  files: File[]
  title?: string
  description?: string
}) {
  const formData = new FormData()
  for (const file of payload.files) {
    formData.append('files', file)
  }
  if (payload.title) formData.append('title', payload.title)
  if (payload.description) formData.append('description', payload.description)
  return request<DataResponse<ImportRecordingsResult>>({
    url: '/meeting/recordings/import',
    method: 'post',
    data: formData,
    timeout: 300000,
    headers: {
      'Content-Type': 'multipart/form-data',
      repeatSubmit: false,
      encrypt: false,
    },
  })
}

export function fetchMeetingRecordingBlob(recordingId: EntityId) {
  return request<Blob>({
    url: `/meeting/recordings/${recordingId}/stream`,
    method: 'get',
    responseType: 'blob',
    timeout: 120000,
    headers: {
      encrypt: false,
      encryptResponse: false,
    },
  })
}

export function deleteMeetingRecording(recordingId: EntityId) {
  return request<DataResponse<{ recordingId: number; meetingId: number }>>({
    url: `/meeting/recordings/${recordingId}`,
    method: 'delete',
  })
}

export function reprocessMeetingRecordings(
  meetingId: EntityId,
  data?: ReprocessRecordingsRequest
) {
  return request<DataResponse<ReprocessRecordingsStatus>>({
    url: `/meeting/${meetingId}/recordings/reprocess`,
    method: 'post',
    data: data ?? { regenerateMinutes: true, background: true },
    timeout: 180000,
    headers: { repeatSubmit: false },
  })
}

export function getMeetingReprocessStatus(meetingId: EntityId) {
  return request<DataResponse<ReprocessRecordingsStatus>>({
    url: `/meeting/${meetingId}/recordings/reprocess-status`,
    method: 'get',
  })
}

export function exportMeetingTranscripts(meetingId: EntityId) {
  return request<Blob>({
    url: `/meeting/${meetingId}/transcripts/export`,
    method: 'get',
    responseType: 'blob',
    headers: {
      encrypt: false,
      encryptResponse: false,
    },
  })
}

export function renameMeetingTranscriptSpeaker(
  meetingId: EntityId,
  data: { oldSpeaker?: string; newSpeaker: string; transcriptId?: number | null }
) {
  return request<DataResponse<{ updatedCount: number }>>({
    url: `/meeting/${meetingId}/transcripts/speaker`,
    method: 'patch',
    data,
  })
}

export function listFeishuChats(strict = false) {
  return request<DataResponse<FeishuChatItem[]> | RowsResponse<FeishuChatItem>>({
    url: '/meeting/config/feishu/chats',
    method: 'get',
    params: strict ? { strict: true } : undefined,
  })
}

export function startFeishuQrBind(brand: FeishuBrand = 'feishu') {
  return request<DataResponse<FeishuQrStartResult>>({
    url: '/meeting/config/feishu/qr/start',
    method: 'post',
    data: { brand },
    timeout: 20000,
    headers: { repeatSubmit: false },
  })
}

export function pollFeishuQrBind(sessionId: string) {
  return request<DataResponse<FeishuQrPollResult>>({
    url: '/meeting/config/feishu/qr/poll',
    method: 'get',
    params: { sessionId },
    timeout: 20000,
    headers: { repeatSubmit: false },
  })
}

export function unbindFeishuConfig() {
  return request<DataResponse<MeetingAIConfig>>({
    url: '/meeting/config/feishu/unbind',
    method: 'post',
    headers: { repeatSubmit: false },
  })
}

export function testFeishuWebhook(data?: { webhookUrl?: string; webhookSecret?: string }) {
  return request<DataResponse<{ ok: boolean; latencyMs: number; message: string }>>({
    url: '/meeting/config/feishu/webhook/test',
    method: 'post',
    data,
    timeout: 20000,
    headers: { repeatSubmit: false },
  })
}

export function testWecomWebhook(data?: { webhookUrl?: string; webhookSecret?: string }) {
  return request<DataResponse<{ ok: boolean; mode?: string; msgId?: string; latencyMs?: number; message: string }>>({
    url: '/meeting/config/wecom/webhook/test',
    method: 'post',
    data,
    timeout: 20000,
    headers: { repeatSubmit: false },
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
