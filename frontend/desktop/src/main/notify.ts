/**
 * 系统通知：录音开始/结束、上传完成/失败、待办逾期。
 *
 * M2 只提供通道与开关；录音与上传事件由 M3 接入。
 */

import { Notification } from 'electron'

import { getSettings } from './config'

import { isNoticeKind, type NoticeKind } from '../shared/notice'

export { isNoticeKind, type NoticeKind }

/** 允许的通知类型白名单。 */
const TITLES: Record<NoticeKind, string> = {
  'recording-started': '录音已开始',
  'recording-stopped': '录音已结束',
  'upload-completed': '上传完成',
  'upload-failed': '上传失败',
  'todo-overdue': '待办逾期',
}

/**
 * 发送一条系统通知（受设置开关控制）。
 *
 * @param kind 通知类型
 * @param body 通知正文
 * @returns 是否真正发出
 */
export function notify(kind: NoticeKind, body: string): boolean {
  if (!getSettings().notifications) return false
  if (!Notification.isSupported()) return false
  const title = TITLES[kind]
  if (!title) return false
  new Notification({ title, body }).show()
  return true
}
