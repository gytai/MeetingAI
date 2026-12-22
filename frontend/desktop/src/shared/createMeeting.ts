/**
 * 建会幂等键与回退判定（纯函数，便于单测）。
 *
 * 协议 6.2 第 3 条：建会响应丢失时不得换新键再次 POST。
 * 因此进入建会流程前先确定唯一 localMeetingId，在线请求与失败回退草稿都复用同一个键。
 */

import type { CreateMeetingInput, ErrorKind } from './types'

/** 生成随机 localMeetingId，作为建会幂等键。 */
export function newLocalMeetingId(): string {
  const random = Math.random().toString(36).slice(2, 10)
  return `local_mtg_${Date.now().toString(36)}${random}`
}

/**
 * 构造带幂等键的建会入参。
 *
 * @param input 渲染进程传入的建会入参
 * @param localMeetingId 唯一本地会议ID（幂等键）
 * @returns 带 idempotencyKey 的入参
 */
export function withIdempotencyKey(input: CreateMeetingInput, localMeetingId: string): CreateMeetingInput {
  return { ...input, idempotencyKey: localMeetingId }
}

/**
 * 判断失败是否应回退为本地草稿（保留同一幂等键等待重试）。
 *
 * 401 需要重新登录，不能当作离线草稿；可操作原因（403/404/409/413/415/422、版本不兼容）直接提示用户。
 *
 * @param kind 错误分类
 * @param status HTTP 状态码
 * @returns 是否回退草稿
 */
export function shouldFallbackToDraft(kind: ErrorKind, status: number | null): boolean {
  if (kind === 'network' || kind === 'timeout' || kind === 'server' || kind === 'certificate') return true
  if (status === 429 || status === 408) return true
  return false
}


/**
 * 建会成功后应进入的路由。
 *
 * 在线建会进服务端会议详情；离线草稿进本机会议页（可直接录音）。
 *
 * @param result 建会结果
 * @returns 路由路径
 */
export function createMeetingRoute(result: { local: boolean; localMeetingId: string; meetingId?: number }): string {
  if (result.local || !result.meetingId) return `/local/${result.localMeetingId}`
  return `/meeting/${result.meetingId}`
}
