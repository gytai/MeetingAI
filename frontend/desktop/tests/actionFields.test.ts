import { describe, expect, it } from 'vitest'

import { normalizeActionItem, normalizeActionList } from '../src/shared/actionFields'

describe('normalizeActionItem', () => {
  it('兼容后端 snake_case 返回（series/pending）', () => {
    const item = normalizeActionItem({
      action_id: 12,
      meeting_id: 3,
      meeting_title: '数据工程部周会',
      task_title: '补充压测报告',
      assignee_name: '张三',
      priority: 'high',
      due_date: '2026-12-30',
      status: '0',
    })
    expect(item).toEqual({
      actionId: 12,
      meetingId: 3,
      meetingTitle: '数据工程部周会',
      taskTitle: '补充压测报告',
      taskDetail: null,
      assigneeName: '张三',
      priority: 'high',
      dueDate: '2026-12-30',
      status: '0',
    })
  })

  it('兼容 camelCase 返回（action/list）', () => {
    const item = normalizeActionItem({
      actionId: 7,
      taskTitle: '确认灰度范围',
      assigneeName: '李四',
      dueDate: '2026-12-25',
      status: '1',
    })
    expect(item.actionId).toBe(7)
    expect(item.taskTitle).toBe('确认灰度范围')
    expect(item.assigneeName).toBe('李四')
  })

  it('ID 缺失时用序号兜底，避免界面 key 为 undefined', () => {
    const item = normalizeActionItem({ task_title: '无 ID' }, 4)
    expect(item.actionId).toBe(4)
    expect(item.taskTitle).toBe('无 ID')
  })
})

describe('normalizeActionList', () => {
  it('支持数组、data 封装与 rows 封装', () => {
    expect(normalizeActionList([{ action_id: 1, task_title: 'A' }])).toHaveLength(1)
    expect(normalizeActionList({ data: [{ action_id: 2, task_title: 'B' }] })).toHaveLength(1)
    expect(normalizeActionList({ rows: [{ actionId: 3, taskTitle: 'C' }] })[0].taskTitle).toBe('C')
  })

  it('非法输入返回空列表', () => {
    expect(normalizeActionList(null)).toEqual([])
    expect(normalizeActionList('oops')).toEqual([])
    expect(normalizeActionList({ data: 'nope' })).toEqual([])
  })
})
