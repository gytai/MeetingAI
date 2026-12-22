/**
 * 提醒调度：待办逾期与会前 10 分钟提醒。
 *
 * 以服务端数据为准；断网时用最近一次同步的本地缓存兜底触发，本地不另建手动提醒清单。
 * 同一待办/会议同一天只提醒一次。
 */

import { listActions, listMeetings } from './meetingApi'
import { getReminderCache, saveReminderCache } from './localStore'
import { notify } from './notify'
import {
  dayOf,
  dueTodayActions,
  meetingsStartingSoon,
  overdueActions,
  reminderKey,
  type ReminderAction,
  type ReminderMeeting,
} from '../shared/reminders'
import type { ReminderCache } from '../shared/types'

/** 轮询间隔：60 秒。 */
const POLL_INTERVAL_MS = 60 * 1000

let timer: NodeJS.Timeout | null = null
let lastCheckAt: string | null = null
let lastError = ''

function emptyCache(): ReminderCache {
  return { actions: [], meetings: [], syncedAt: '', notifiedKeys: [] }
}

/**
 * 从服务端刷新提醒缓存。
 *
 * @returns 最新缓存；服务端不可达时保留旧缓存
 */
export async function refreshReminderCache(): Promise<ReminderCache> {
  const previous = getReminderCache() ?? emptyCache()
  const [actionsResult, meetingsResult] = await Promise.all([
    listActions({ pageNum: 1, pageSize: 100 }),
    listMeetings({ pageNum: 1, pageSize: 50 }),
  ])

  if (!actionsResult.ok && !meetingsResult.ok) {
    lastError = actionsResult.ok ? '' : actionsResult.message
    return previous
  }

  const actions: ReminderAction[] = actionsResult.ok
    ? actionsResult.data.rows.map((item) => ({
        actionId: item.actionId,
        taskTitle: item.taskTitle,
        dueDate: item.dueDate ?? null,
        status: item.status ?? null,
        assigneeName: item.assigneeName ?? null,
        meetingTitle: item.meetingTitle ?? null,
      }))
    : previous.actions

  const meetings: ReminderMeeting[] = meetingsResult.ok
    ? meetingsResult.data.rows.map((item) => ({
        meetingId: item.meetingId,
        title: item.title,
        status: item.status ?? null,
        startTime: item.startTime ?? null,
      }))
    : previous.meetings

  const today = dayOf(Date.now())
  const cache: ReminderCache = {
    actions,
    meetings,
    syncedAt: new Date().toISOString(),
    // 只保留当天的去重键，避免无限增长
    notifiedKeys: previous.notifiedKeys.filter((key) => key.endsWith(today)),
  }
  saveReminderCache(cache)
  lastError = ''
  return cache
}

/**
 * 执行一次提醒检查。
 *
 * @param now 当前时间戳（毫秒）
 * @returns 本次触发的提醒数量
 */
export async function runReminderCheck(now = Date.now()): Promise<{ overdue: number; soon: number }> {
  const cache = await refreshReminderCache()
  const today = dayOf(now)
  const notified = new Set(cache.notifiedKeys)
  let overdueCount = 0
  let soonCount = 0

  for (const action of overdueActions(cache.actions, today)) {
    const key = reminderKey('todo-overdue', action.actionId, today)
    if (notified.has(key)) continue
    notified.add(key)
    overdueCount += 1
    notify('todo-overdue', `${action.taskTitle}${action.dueDate ? `（截止 ${action.dueDate}）` : ''}`)
  }

  for (const action of dueTodayActions(cache.actions, today)) {
    const key = reminderKey('todo-overdue', action.actionId, today)
    if (notified.has(key)) continue
    notified.add(key)
    overdueCount += 1
    notify('todo-overdue', `${action.taskTitle}（今天到期）`)
  }

  for (const meeting of meetingsStartingSoon(cache.meetings, now)) {
    const key = reminderKey('meeting-soon', meeting.meetingId, today)
    if (notified.has(key)) continue
    notified.add(key)
    soonCount += 1
    notify('recording-started', `「${meeting.title}」将在 10 分钟内开始`)
  }

  saveReminderCache({ ...cache, notifiedKeys: Array.from(notified) })
  lastCheckAt = new Date(now).toISOString()
  return { overdue: overdueCount, soon: soonCount }
}

/** 启动调度器。 */
export function startReminderScheduler(): void {
  if (timer) return
  void runReminderCheck()
  timer = setInterval(() => {
    void runReminderCheck()
  }, POLL_INTERVAL_MS)
}

/** 停止调度器。 */
export function stopReminderScheduler(): void {
  if (!timer) return
  clearInterval(timer)
  timer = null
}

/** 调度器状态（设置页与提醒页展示）。 */
export function reminderSchedulerStatus(): {
  running: boolean
  lastCheckAt: string | null
  lastError: string
  syncedAt: string
  cachedActions: number
  cachedMeetings: number
} {
  const cache = getReminderCache()
  return {
    running: timer !== null,
    lastCheckAt,
    lastError,
    syncedAt: cache?.syncedAt ?? '',
    cachedActions: cache?.actions.length ?? 0,
    cachedMeetings: cache?.meetings.length ?? 0,
  }
}
