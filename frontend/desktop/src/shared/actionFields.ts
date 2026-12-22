/**
 * 待办字段归一化（纯函数，便于单测）。
 *
 * 后端各接口返回形态不一致：`/meeting/action/list` 走驼峰转换，
 * `GET /meeting/series/pending` 直接返回 snake_case 字典。
 * 客户端统一归一化为 camelCase，避免界面读到 undefined。
 */

import type { ActionItem } from './types'

/** 原始待办（snake_case 或 camelCase）。 */
export type RawAction = Record<string, unknown>

function pick(raw: RawAction, camel: string, snake: string): unknown {
  if (raw[camel] !== undefined) return raw[camel]
  return raw[snake]
}

function asString(value: unknown): string | null {
  if (value === undefined || value === null) return null
  return String(value)
}

function asNumber(value: unknown, fallback: number): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

/**
 * 归一化单条待办。
 *
 * @param raw 原始待办
 * @param index 兜底序号（ID 缺失时用于界面 key）
 * @returns camelCase 待办
 */
export function normalizeActionItem(raw: RawAction, index = 0): ActionItem {
  return {
    actionId: asNumber(pick(raw, 'actionId', 'action_id'), index),
    meetingId: (pick(raw, 'meetingId', 'meeting_id') as number | null) ?? null,
    meetingTitle: asString(pick(raw, 'meetingTitle', 'meeting_title')),
    taskTitle: asString(pick(raw, 'taskTitle', 'task_title')) ?? '',
    taskDetail: asString(pick(raw, 'taskDetail', 'task_detail')),
    assigneeName: asString(pick(raw, 'assigneeName', 'assignee_name')),
    priority: asString(pick(raw, 'priority', 'priority')),
    dueDate: asString(pick(raw, 'dueDate', 'due_date')),
    status: asString(pick(raw, 'status', 'status')),
  }
}

/**
 * 归一化待办列表。
 *
 * @param raw 原始列表（可能是数组，也可能是 { data: [] } / { rows: [] } 封装）
 * @returns camelCase 待办列表
 */
export function normalizeActionList(raw: unknown): ActionItem[] {
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray((raw as { data?: unknown })?.data)
      ? ((raw as { data: unknown[] }).data)
      : Array.isArray((raw as { rows?: unknown })?.rows)
        ? ((raw as { rows: unknown[] }).rows)
        : []
  return list
    .filter((item): item is RawAction => typeof item === 'object' && item !== null)
    .map((item, index) => normalizeActionItem(item, index))
}
