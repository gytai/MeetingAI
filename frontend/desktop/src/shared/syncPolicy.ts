/**
 * 同步调度判定（纯函数，便于单测）。
 *
 * 网络在线、未因 401 暂停且存在到期条目时才执行同步。
 */

export interface SyncDecisionInput {
  online: boolean
  pauseReason: string
  hasDue: boolean
}

/**
 * 判断当前是否应执行同步。
 *
 * @param input 在线状态、暂停原因与是否有到期条目
 * @returns 是否执行
 */
export function shouldRunSync(input: SyncDecisionInput): boolean {
  if (!input.online) return false
  if (input.pauseReason) return false
  return input.hasDue
}
