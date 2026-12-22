/**
 * 本地设置持久化：userData/config.json。
 *
 * 只保存服务器地址、托盘、开机启动、通知与缓存策略，不保存任何凭据。
 */

import { app } from 'electron'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

import { mergeSettings } from '../shared/settings'
import type { AppSettings } from '../shared/types'

let cached: AppSettings | null = null

function configPath(): string {
  return join(app.getPath('userData'), 'config.json')
}

/**
 * 读取设置（带默认值兜底）。
 *
 * @returns 完整设置
 */
export function getSettings(): AppSettings {
  if (cached) return cached
  const path = configPath()
  let persisted: unknown = null
  if (existsSync(path)) {
    try {
      persisted = JSON.parse(readFileSync(path, 'utf-8'))
    } catch {
      persisted = null
    }
  }
  cached = mergeSettings(persisted)
  return cached
}

/**
 * 局部更新设置并落盘。
 *
 * @param patch 待更新字段
 * @returns 更新后的设置
 */
export function updateSettings(patch: Partial<AppSettings>): AppSettings {
  const current = getSettings()
  const next: AppSettings = {
    ...current,
    ...patch,
    server: { ...current.server, ...(patch.server ?? {}) },
  }
  const path = configPath()
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, JSON.stringify(next, null, 2), 'utf-8')
  cached = next
  return next
}
