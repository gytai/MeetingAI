/**
 * 提醒计算（纯函数，便于单测）。
 *
 * 提醒以服务端数据为准：待办逾期与会议开始时间都来自服务端接口，
 * 断网时用最近一次同步的本地缓存触发，本地不另建手动提醒清单。
 */

/** 待办条目（提醒计算所需的最小字段）。 */
export interface ReminderAction {
  actionId: number
  taskTitle: string
  dueDate?: string | null
  status?: string | null
  assigneeName?: string | null
  meetingTitle?: string | null
}

/** 会议条目（会前提醒所需字段）。 */
export interface ReminderMeeting {
  meetingId: number
  title: string
  status?: string | null
  startTime?: string | null
}

/** 会前提醒提前量（分钟）。 */
export const MEETING_LEAD_MINUTES = 10

/**
 * 判断待办是否仍未完成（2 已完成、3 已取消视为关闭）。
 *
 * @param status 待办状态
 * @returns 是否仍需跟进
 */
export function isActionOpen(status: string | null | undefined): boolean {
  return status !== '2' && status !== '3'
}

/**
 * 取逾期未完成待办。
 *
 * @param actions 待办列表
 * @param today 今天（YYYY-MM-DD）
 * @returns 逾期待办
 */
export function overdueActions(actions: ReminderAction[], today: string): ReminderAction[] {
  return actions.filter(
    (action) => isActionOpen(action.status) && Boolean(action.dueDate) && String(action.dueDate) < today,
  )
}

/**
 * 取即将到期（今天到期）的未完成待办。
 *
 * @param actions 待办列表
 * @param today 今天（YYYY-MM-DD）
 * @returns 今天到期待办
 */
export function dueTodayActions(actions: ReminderAction[], today: string): ReminderAction[] {
  return actions.filter(
    (action) => isActionOpen(action.status) && Boolean(action.dueDate) && String(action.dueDate) === today,
  )
}

/**
 * 取即将开始（会前 leadMinutes 内）的会议。
 *
 * @param meetings 会议列表
 * @param now 当前时间戳（毫秒）
 * @param leadMinutes 提前量（分钟）
 * @returns 即将开始的会议
 */
export function meetingsStartingSoon(
  meetings: ReminderMeeting[],
  now: number,
  leadMinutes = MEETING_LEAD_MINUTES,
): ReminderMeeting[] {
  const window = leadMinutes * 60 * 1000
  return meetings.filter((meeting) => {
    if (String(meeting.status ?? '') !== '0') return false
    if (!meeting.startTime) return false
    const start = Date.parse(meeting.startTime)
    if (Number.isNaN(start)) return false
    const delta = start - now
    return delta > 0 && delta <= window
  })
}

/**
 * 生成提醒去重键：同一待办/会议同一天只提醒一次。
 *
 * @param kind 提醒类型
 * @param id 待办或会议ID
 * @param day 日期（YYYY-MM-DD）
 * @returns 去重键
 */
export function reminderKey(kind: 'todo-overdue' | 'meeting-soon', id: number, day: string): string {
  return `${kind}:${id}:${day}`
}

/**
 * 生成当前日期字符串。
 *
 * @param now 当前时间戳（毫秒）
 * @returns YYYY-MM-DD
 */
export function dayOf(now: number): string {
  return new Date(now).toISOString().slice(0, 10)
}
