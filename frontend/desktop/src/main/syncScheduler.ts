/**
 * 同步调度：定时检查到期条目 + 网络恢复触发。
 *
 * 协议 6.2「启动或网络恢复时」同步、协议 7「网络失败指数退避」：
 * 每 30 秒检查一次是否存在到期条目，网络在线且未因 401 暂停时才触发 syncQueue()。
 */

import { net } from 'electron'

import { syncQueue } from './sync'
import { authPauseReason } from './session'
import { queueSnapshot } from './localStore'
import { hasDueItem } from '../shared/queue'
import { shouldRunSync } from '../shared/syncPolicy'

export { shouldRunSync }

/** 调度间隔（毫秒）。 */
export const SYNC_INTERVAL_MS = 30 * 1000

let timer: NodeJS.Timeout | null = null

/** 执行一次调度判断并按需同步。 */
export async function tickSync(): Promise<boolean> {
  const should = shouldRunSync({
    online: net.isOnline(),
    pauseReason: authPauseReason(),
    hasDue: hasDueItem(queueSnapshot()),
  })
  if (!should) return false
  await syncQueue()
  return true
}

/** 启动调度器。 */
export function startSyncScheduler(): void {
  if (timer) return
  timer = setInterval(() => {
    void tickSync()
  }, SYNC_INTERVAL_MS)
}

/** 停止调度器。 */
export function stopSyncScheduler(): void {
  if (!timer) return
  clearInterval(timer)
  timer = null
}

/**
 * 网络恢复时立即触发一次（渲染进程 online 事件或系统网络变化）。
 *
 * @returns 是否触发
 */
export async function notifyNetworkOnline(): Promise<boolean> {
  return tickSync()
}
