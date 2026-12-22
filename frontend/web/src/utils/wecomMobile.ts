/**
 * 企微全闭环移动端纯工具函数（不依赖 Vue / Element Plus，便于单测）。
 */

export type WecomDeliveryMode = 'webhook' | 'app' | 'both'

export interface NormalizedWecomUser {
  bindId?: number
  userId?: number
  corpId?: string
  wecomUserid: string
  wecomName: string
  avatarUrl: string
  deptName: string
  createTime?: string
}

export interface NormalizedDispatchReceipt {
  ok: boolean
  mode: string
  deliveryMode: WecomDeliveryMode
  attendeeCount: number
  sentMinutesCount: number
  sentActionCardCount: number
  unassignedActionCount: number
  pushStatus: string
  pushTime: string
  message: string
}

export interface SelectedWecomContact {
  wecomUserid: string
  name: string
  avatar: string
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function asString(value: unknown, fallback = ''): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return fallback
}

function asNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return undefined
}

/** 归一化企微投递方式，非法值回退 webhook。 */
export function normalizeWecomDeliveryMode(value: unknown): WecomDeliveryMode {
  const mode = asString(value, 'webhook').trim().toLowerCase()
  if (mode === 'app' || mode === 'both' || mode === 'webhook') return mode
  return 'webhook'
}

/** 将后端可能返回 snake_case / camelCase 的企微用户绑定项归一化为统一结构。 */
export function normalizeWecomUser(raw: unknown): NormalizedWecomUser | null {
  if (!isRecord(raw)) return null
  const wecomUserid = asString(
    raw.wecomUserid ?? raw.wecom_userid ?? raw.userid ?? raw.userId
  ).trim()
  if (!wecomUserid) return null
  const result: NormalizedWecomUser = {
    wecomUserid,
    wecomName: asString(raw.wecomName ?? raw.wecom_name ?? raw.name ?? raw.displayName).trim(),
    avatarUrl: asString(raw.avatarUrl ?? raw.avatar_url ?? raw.avatar).trim(),
    deptName: asString(raw.deptName ?? raw.dept_name).trim(),
  }
  const bindId = asNumber(raw.bindId ?? raw.bind_id)
  if (bindId !== undefined) result.bindId = bindId
  const userId = asNumber(raw.userId ?? raw.user_id)
  if (userId !== undefined) result.userId = userId
  const corpId = asString(raw.corpId ?? raw.corp_id).trim()
  if (corpId) result.corpId = corpId
  const createTime = asString(raw.createTime ?? raw.create_time).trim()
  if (createTime) result.createTime = createTime
  return result
}

/** 兼容数组、DataResponse、RowsResponse 三种列表包装的企微用户归一化。 */
export function normalizeWecomUserList(input: unknown): NormalizedWecomUser[] {
  let source: unknown = input
  if (isRecord(source)) {
    if (Array.isArray(source.data)) source = source.data
    else if (Array.isArray(source.rows)) source = source.rows
  }
  if (!Array.isArray(source)) return []
  const users: NormalizedWecomUser[] = []
  const seen = new Set<string>()
  for (const item of source) {
    const normalized = normalizeWecomUser(item)
    if (!normalized || seen.has(normalized.wecomUserid)) continue
    seen.add(normalized.wecomUserid)
    users.push(normalized)
  }
  return users
}

/** 从企微免登响应中提取 JWT token（兼容嵌套 data 与 camel/snake 字段）。 */
export function extractWecomToken(data: unknown): string {
  if (isRecord(data)) {
    const direct = data.token ?? data.access_token ?? data.accessToken
    if (typeof direct === 'string' && direct.trim()) return direct.trim()
    if (isRecord(data.data)) return extractWecomToken(data.data)
  }
  return ''
}

/** 判断当前 UA 是否为企业微信内置浏览器。 */
export function isWecomUserAgent(
  ua: string = typeof navigator !== 'undefined' ? navigator.userAgent || '' : ''
): boolean {
  return /wxwork/i.test(ua)
}

/** 构造企微 OAuth 回调地址，自动清理已消费的 code/state 避免重复拼接。 */
export function buildWecomOauthRedirectUri(currentHref: string): string {
  try {
    const parsed = new URL(currentHref)
    parsed.searchParams.delete('code')
    parsed.searchParams.delete('state')
    parsed.hash = ''
    return parsed.toString()
  } catch {
    return currentHref
  }
}

/** 校验移动端登录后跳转地址，只允许站内绝对路径，避免开放重定向。 */
export function resolveWecomRedirect(raw: unknown, fallback = '/m/home'): string {
  const value = Array.isArray(raw) ? raw[0] : raw
  if (typeof value !== 'string') return fallback
  const trimmed = value.trim()
  if (!trimmed) return fallback
  if (!trimmed.startsWith('/')) return fallback
  if (trimmed.startsWith('//')) return fallback
  if (trimmed.includes('\\')) return fallback
  return trimmed
}

function writeAscii(view: DataView, offset: number, text: string) {
  for (let i = 0; i < text.length; i++) {
    view.setUint8(offset + i, text.charCodeAt(i))
  }
}

/** 将 16kHz 单声道 PCM16 编码为标准 WAV 文件。 */
export function encodeWav(pcm: Int16Array, sampleRate = 16000): Blob {
  const dataLength = pcm.length * 2
  const buffer = new ArrayBuffer(44 + dataLength)
  const view = new DataView(buffer)
  writeAscii(view, 0, 'RIFF')
  view.setUint32(4, 36 + dataLength, true)
  writeAscii(view, 8, 'WAVE')
  writeAscii(view, 12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  writeAscii(view, 36, 'data')
  view.setUint32(40, dataLength, true)
  let offset = 44
  for (let i = 0; i < pcm.length; i++) {
    view.setInt16(offset, pcm[i] ?? 0, true)
    offset += 2
  }
  return new Blob([buffer], { type: 'audio/wav' })
}

/** 将 AudioContext 采集的浮点 PCM 转为 16kHz 单声道 Int16 PCM（线性重采样）。 */
export function floatToPcm16(
  input: Float32Array,
  inputSampleRate: number,
  targetSampleRate = 16000
): Int16Array {
  const ratio = inputSampleRate / targetSampleRate
  const outLength = ratio === 1 ? input.length : Math.max(1, Math.floor(input.length / ratio))
  const output = new Int16Array(outLength)
  for (let i = 0; i < outLength; i++) {
    let sample: number
    if (Math.abs(ratio - 1) < 0.001) {
      sample = input[i] ?? 0
    } else {
      const srcIdx = i * ratio
      const i0 = Math.floor(srcIdx)
      const i1 = Math.min(i0 + 1, input.length - 1)
      const frac = srcIdx - i0
      sample = (input[i0] ?? 0) * (1 - frac) + (input[i1] ?? 0) * frac
    }
    const clamped = Math.max(-1, Math.min(1, sample))
    output[i] = clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff)
  }
  return output
}

/** 汇总逐字稿中不同说话人标签与出现次数（保持首次出现顺序）。 */
export function groupTranscriptSpeakers(
  items: Array<{ speakerLabel?: string | null }>
): Array<{ speakerLabel: string; count: number }> {
  const map = new Map<string, number>()
  for (const item of items) {
    const label = (item.speakerLabel || '').trim()
    if (!label) continue
    map.set(label, (map.get(label) || 0) + 1)
  }
  return Array.from(map.entries()).map(([speakerLabel, count]) => ({ speakerLabel, count }))
}

const GENERIC_SPEAKER_RE = /^(说话人|speaker|未知|unknown|访客|参会人)[\s_\-:：]*\d*$/i

/** 判断说话人标签是否已识别为真实姓名（用于高亮展示）。 */
export function isRealSpeakerLabel(label: string | null | undefined): boolean {
  const text = (label || '').trim()
  if (!text) return false
  return !GENERIC_SPEAKER_RE.test(text)
}

/** 判断待办是否逾期（已完成/已取消不视为逾期）。 */
export function isTodoOverdue(
  dueDate: string | null | undefined,
  status?: string | null,
  now: Date = new Date()
): boolean {
  if (!dueDate) return false
  if (status === '2' || status === '3') return false
  const match = String(dueDate).trim().match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (!match) return false
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  const today = `${year}-${month}-${day}`
  return `${match[1]}-${match[2]}-${match[3]}` < today
}

/** 归一化企微分发回执，保证前端展示字段始终为数值。 */
export function normalizeDispatchReceipt(raw: unknown): NormalizedDispatchReceipt {
  const data = isRecord(raw) ? raw : {}
  const delivery = normalizeWecomDeliveryMode(data.deliveryMode ?? data.delivery_mode)
  const pushStatus = asString(data.pushStatus ?? data.push_status)
  return {
    ok: Boolean(data.ok ?? pushStatus === '1'),
    mode: asString(data.mode, 'mock'),
    deliveryMode: delivery,
    attendeeCount: asNumber(data.attendeeCount ?? data.attendee_count) ?? 0,
    sentMinutesCount: asNumber(data.sentMinutesCount ?? data.sent_minutes_count) ?? 0,
    sentActionCardCount: asNumber(data.sentActionCardCount ?? data.sent_action_card_count) ?? 0,
    unassignedActionCount: asNumber(data.unassignedActionCount ?? data.unassigned_action_count) ?? 0,
    pushStatus,
    pushTime: asString(data.pushTime ?? data.push_time),
    message: asString(data.message),
  }
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInline(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
}

/** 轻量 Markdown 渲染（先转义 HTML，移动端纪要展示够用且安全）。 */
export function renderSimpleMarkdown(markdown: string): string {
  const lines = String(markdown || '').replace(/\r\n/g, '\n').split('\n')
  const html: string[] = []
  let listMode: 'ul' | 'ol' | null = null
  const closeList = () => {
    if (listMode) {
      html.push(`</${listMode}>`)
      listMode = null
    }
  }
  const openList = (mode: 'ul' | 'ol') => {
    if (listMode !== mode) {
      closeList()
      html.push(`<${mode}>`)
      listMode = mode
    }
  }

  for (const rawLine of lines) {
    const line = rawLine.trimEnd()
    const trimmed = line.trim()
    if (!trimmed) {
      closeList()
      continue
    }
    const heading = trimmed.match(/^(#{1,4})\s+(.*)$/)
    if (heading) {
      closeList()
      const level = Math.min(4, heading[1].length + 2)
      html.push(`<h${level}>${renderInline(escapeHtml(heading[2]))}</h${level}>`)
      continue
    }
    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      closeList()
      html.push('<hr />')
      continue
    }
    if (trimmed.startsWith('> ')) {
      closeList()
      html.push(`<blockquote>${renderInline(escapeHtml(trimmed.slice(2)))}</blockquote>`)
      continue
    }
    const unordered = trimmed.match(/^[-*]\s+(.*)$/)
    if (unordered) {
      openList('ul')
      html.push(`<li>${renderInline(escapeHtml(unordered[1]))}</li>`)
      continue
    }
    const ordered = trimmed.match(/^\d+\.\s+(.*)$/)
    if (ordered) {
      openList('ol')
      html.push(`<li>${renderInline(escapeHtml(ordered[1]))}</li>`)
      continue
    }
    closeList()
    html.push(`<p>${renderInline(escapeHtml(trimmed))}</p>`)
  }
  closeList()
  return html.join('')
}

function collectContactItems(value: unknown, depth = 0): unknown[] {
  if (depth > 4 || value == null) return []
  if (Array.isArray(value)) return value
  if (!isRecord(value)) return []
  const hasIdentity =
    'userid' in value ||
    'userId' in value ||
    'wecom_userid' in value ||
    'wecomUserid' in value ||
    ('id' in value && ('name' in value || 'userName' in value))
  if (hasIdentity) return [value]
  for (const key of ['userList', 'users', 'selectedUsers', 'contacts', 'result', 'list', 'data']) {
    if (key in value) {
      const collected = collectContactItems(value[key], depth + 1)
      if (collected.length > 0) return collected
    }
  }
  return []
}

/** 解析企微 JS-SDK selectEnterpriseContact 回调结果（兼容多种返回结构）。 */
export function parseSelectedWecomContacts(raw: unknown): SelectedWecomContact[] {
  const items = collectContactItems(raw)
  const contacts: SelectedWecomContact[] = []
  const seen = new Set<string>()
  for (const item of items) {
    if (!isRecord(item)) continue
    const wecomUserid = asString(
      item.userid ??
        item.userId ??
        item.wecom_userid ??
        item.wecomUserid ??
        item.id
    ).trim()
    if (!wecomUserid || seen.has(wecomUserid)) continue
    seen.add(wecomUserid)
    contacts.push({
      wecomUserid,
      name: asString(
        item.name ?? item.userName ?? item.displayName ?? item.display_name ?? item.wecomName
      ).trim(),
      avatar: asString(item.avatar ?? item.avatarUrl ?? item.avatar_url).trim(),
    })
  }
  return contacts
}
