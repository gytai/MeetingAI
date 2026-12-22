import { describe, expect, it } from 'vitest'

import {
  dayOf,
  dueTodayActions,
  isActionOpen,
  meetingsStartingSoon,
  overdueActions,
  reminderKey,
  MEETING_LEAD_MINUTES,
} from '../src/shared/reminders'

const today = '2026-12-22'

describe('isActionOpen', () => {
  it('已完成与已取消视为关闭', () => {
    expect(isActionOpen('0')).toBe(true)
    expect(isActionOpen('1')).toBe(true)
    expect(isActionOpen(null)).toBe(true)
    expect(isActionOpen('2')).toBe(false)
    expect(isActionOpen('3')).toBe(false)
  })
})

describe('overdueActions / dueTodayActions', () => {
  const actions = [
    { actionId: 1, taskTitle: '逾期', dueDate: '2026-12-20', status: '0' },
    { actionId: 2, taskTitle: '今天到期', dueDate: today, status: '1' },
    { actionId: 3, taskTitle: '未到期', dueDate: '2026-12-30', status: '0' },
    { actionId: 4, taskTitle: '已完成逾期', dueDate: '2026-12-01', status: '2' },
    { actionId: 5, taskTitle: '无截止', dueDate: null, status: '0' },
  ]

  it('只取未完成且已过截止的待办', () => {
    expect(overdueActions(actions, today).map((item) => item.actionId)).toEqual([1])
  })

  it('今天到期单独统计', () => {
    expect(dueTodayActions(actions, today).map((item) => item.actionId)).toEqual([2])
  })
})

describe('meetingsStartingSoon', () => {
  const now = Date.parse('2026-12-22T09:00:00Z')

  it('只取未开始且在提前量窗口内的会议', () => {
    const meetings = [
      { meetingId: 1, title: '5 分钟后', status: '0', startTime: '2026-12-22T09:05:00Z' },
      { meetingId: 2, title: '30 分钟后', status: '0', startTime: '2026-12-22T09:30:00Z' },
      { meetingId: 3, title: '已开始', status: '1', startTime: '2026-12-22T08:50:00Z' },
      { meetingId: 4, title: '无开始时间', status: '0', startTime: null },
      { meetingId: 5, title: '已结束状态', status: '2', startTime: '2026-12-22T09:05:00Z' },
    ]
    expect(meetingsStartingSoon(meetings, now).map((item) => item.meetingId)).toEqual([1])
    expect(MEETING_LEAD_MINUTES).toBe(10)
  })

  it('优先使用计划开始时间，缺失时回退实际开始时间', () => {
    const meetings = [
      { meetingId: 8, title: '有计划时间', status: '0', plannedStartTime: '2026-12-22T09:05:00Z', startTime: null },
      { meetingId: 9, title: '仅实际时间', status: '0', plannedStartTime: null, startTime: '2026-12-22T09:06:00Z' },
      { meetingId: 10, title: '计划时间在窗口外', status: '0', plannedStartTime: '2026-12-22T09:40:00Z', startTime: '2026-12-22T09:05:00Z' },
    ]
    expect(meetingsStartingSoon(meetings, now).map((item) => item.meetingId)).toEqual([8, 9])
  })

  it('窗口边界：刚好 10 分钟内命中，超过不命中', () => {
    const meetings = [
      { meetingId: 6, title: '边界内', status: '0', startTime: '2026-12-22T09:10:00Z' },
      { meetingId: 7, title: '边界外', status: '0', startTime: '2026-12-22T09:10:01Z' },
    ]
    expect(meetingsStartingSoon(meetings, now).map((item) => item.meetingId)).toEqual([6])
  })
})

describe('reminderKey / dayOf', () => {
  it('同一待办同一天只提醒一次', () => {
    expect(reminderKey('todo-overdue', 1, today)).toBe(`todo-overdue:1:${today}`)
    expect(reminderKey('meeting-soon', 1, today)).not.toBe(reminderKey('todo-overdue', 1, today))
  })

  it('按本地时区生成日期，避免 UTC 偏移一天', () => {
    // 本地凌晨时段：UTC 日期仍是前一天，必须取本地日期
    expect(dayOf(new Date(2026, 11, 22, 1, 0).getTime())).toBe('2026-12-22')
    expect(dayOf(new Date(2026, 11, 22, 23, 59).getTime())).toBe('2026-12-22')
    const instant = new Date('2026-12-22T23:30:00Z')
    const pad = (value: number) => String(value).padStart(2, '0')
    expect(dayOf(instant.getTime())).toBe(
      `${instant.getFullYear()}-${pad(instant.getMonth() + 1)}-${pad(instant.getDate())}`,
    )
  })
})
