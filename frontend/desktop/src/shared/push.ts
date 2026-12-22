/**
 * 推送状态与能力边界（纯函数，便于单测）。
 *
 * 复用后端 P0 统一 PushChannel：飞书支持纪要 bundle、待办状态回写与逾期催办；
 * 企微群机器人仅单向推送，不支持待办状态回写与原生任务创建，界面必须显式标注，不静默降级。
 */

export type PushState = 'pushed' | 'failed' | 'disabled' | 'pending' | 'unknown'

export interface ChannelStatus {
  channel: 'feishu' | 'wecom'
  label: string
  state: PushState
  message: string
  /** 该通道明确不支持的能力，界面必须展示 */
  unsupported: string[]
  /** 推送时间（ISO），未知时为 null */
  pushedAt: string | null
  /** 可跳转的文档链接 */
  url: string | null
}

/** 企微能力边界说明（不静默降级）。 */
export const WECOM_UNSUPPORTED = ['仅单向推送（纪要卡片、催办、连通测试）', '不支持企微侧待办状态回写与原生任务创建']

/** 飞书能力说明。 */
export const FEISHU_UNSUPPORTED: string[] = []

/** 纪要上持久化的飞书推送字段。 */
export interface MinutesPushFields {
  pushStatus?: string | null
  pushTime?: string | null
  feishuDocUrl?: string | null
}

/**
 * 由纪要字段得到飞书通道状态。
 *
 * @param minutes 纪要
 * @returns 飞书通道状态
 */
export function feishuStatus(minutes: MinutesPushFields | null | undefined): ChannelStatus {
  const base: ChannelStatus = {
    channel: 'feishu',
    label: '飞书推送',
    state: 'unknown',
    message: '尚未推送',
    unsupported: FEISHU_UNSUPPORTED,
    pushedAt: minutes?.pushTime ?? null,
    url: minutes?.feishuDocUrl ?? null,
  }
  if (!minutes) return base
  const status = String(minutes.pushStatus ?? '')
  if (status === '1') return { ...base, state: 'pushed', message: '已推送' }
  if (status === '2') return { ...base, state: 'failed', message: '推送失败，可重试' }
  if (status === '0') return { ...base, state: 'pending', message: '待推送' }
  return base
}

/** 推送通道启用状态（GET /meeting/config/push/channels）。 */
export interface PushChannels {
  feishuEnabled?: boolean
  wecomEnabled?: boolean
  wecomWebhookConfigured?: boolean
}

/** 纪要上持久化的企微推送字段。 */
export interface MinutesWecomFields {
  wecomPushStatus?: string | null
  wecomPushTime?: string | null
  wecomPushMessage?: string | null
}

/** 推送回执中的单通道结果。 */
export interface ChannelReceipt {
  ok?: boolean
  message?: string
  mode?: string
  supported?: boolean
}

/**
 * 得到企微通道状态。
 *
 * 优先用纪要表持久化的状态（刷新/重启后不回退），其次用本次推送回执；
 * 通道未开启时明确显示「通道未开启」，不静默降级为「尚未推送」。
 *
 * @param persisted 纪要上持久化的企微字段
 * @param receipt 本次推送回执中的 channelResults
 * @param channels 通道启用状态
 * @returns 企微通道状态
 */
export function wecomStatus(
  persisted: MinutesWecomFields | null | undefined,
  receipt?: Record<string, ChannelReceipt> | null,
  channels?: PushChannels | null,
): ChannelStatus {
  const base: ChannelStatus = {
    channel: 'wecom',
    label: '企业微信推送',
    state: 'pending',
    message: '尚未推送',
    unsupported: WECOM_UNSUPPORTED,
    pushedAt: persisted?.wecomPushTime ?? null,
    url: null,
  }

  if (channels && channels.wecomEnabled === false) {
    return { ...base, state: 'disabled', message: '通道未开启' }
  }

  const status = String(persisted?.wecomPushStatus ?? '')
  if (status === '1') {
    return { ...base, state: 'pushed', message: persisted?.wecomPushMessage || '已推送' }
  }
  if (status === '2') {
    return { ...base, state: 'failed', message: persisted?.wecomPushMessage || '推送失败，可重试' }
  }

  const result = receipt?.wecom
  if (result) {
    if (result.ok === false) return { ...base, state: 'failed', message: result.message || '推送失败，可重试' }
    return { ...base, state: 'pushed', message: result.mode === 'mock' ? '已推送（演示模式回执）' : '已推送' }
  }
  return base
}

/** 推送回执（POST /meeting/minutes/{minutesId}/push-feishu）。 */
export interface PushReceipt {
  mode?: string
  feishuDocUrl?: string
  feishuDocToken?: string
  feishuMsgId?: string
  syncedActionCount?: number
  pushStatus?: string
  pushTime?: string
  channelResults?: Record<string, ChannelReceipt>
}

/**
 * 判断回执是否表示飞书通道被关闭。
 *
 * @param receipt 推送回执
 * @returns 是否未推送任何通道
 */
export function isPushDisabled(receipt: PushReceipt | null | undefined): boolean {
  return String(receipt?.mode ?? '') === 'disabled'
}
