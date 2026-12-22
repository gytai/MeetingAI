/**
 * 系统通知类型白名单（纯函数，便于单测）。
 */

export type NoticeKind = 'recording-started' | 'recording-stopped' | 'upload-completed' | 'upload-failed' | 'todo-overdue'

/** 允许的通知类型。 */
export const NOTICE_KINDS: readonly NoticeKind[] = [
  'recording-started',
  'recording-stopped',
  'upload-completed',
  'upload-failed',
  'todo-overdue',
]

/**
 * 判断通知类型是否在白名单内。
 *
 * @param kind 待校验类型
 * @returns 是否允许
 */
export function isNoticeKind(kind: string): kind is NoticeKind {
  return (NOTICE_KINDS as readonly string[]).includes(kind)
}
