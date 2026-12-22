import { describe, expect, it } from 'vitest'

import { formatBytes, isCleanable, planCleanup, summarizeCache, type CleanableRecording } from '../src/shared/cleanup'
import { LOCAL_RETENTION_DAYS } from '../src/shared/settings'

const now = Date.parse('2026-12-22T00:00:00Z')
const day = 24 * 60 * 60 * 1000

function rec(partial: Partial<CleanableRecording>): CleanableRecording {
  return {
    localRecordingId: 'rec_1',
    state: 'completed',
    uploadedAt: new Date(now - 8 * day).toISOString(),
    fileSize: 1024,
    fileExists: true,
    ...partial,
  }
}

describe('isCleanable', () => {
  it('上传完成且超过保留期才可清理', () => {
    expect(isCleanable(rec({}), now)).toBe(true)
    expect(isCleanable(rec({ uploadedAt: new Date(now - 6 * day).toISOString() }), now)).toBe(false)
  })

  it('未完成、失败、暂停与受保护数据一律不清理', () => {
    for (const state of ['recording', 'recorded', 'waiting_meeting', 'uploading', 'retry_wait', 'auth_paused', 'failed', 'aborting', 'aborted', 'protected'] as const) {
      expect(isCleanable(rec({ state }), now)).toBe(false)
    }
  })

  it('本地文件缺失或无上传时间不清理', () => {
    expect(isCleanable(rec({ fileExists: false }), now)).toBe(false)
    expect(isCleanable(rec({ uploadedAt: null }), now)).toBe(false)
  })
})

describe('planCleanup / summarizeCache', () => {
  it('只清理过期副本，其余继续保护', () => {
    const recordings = [
      rec({ localRecordingId: 'old' }),
      rec({ localRecordingId: 'fresh', uploadedAt: new Date(now - day).toISOString() }),
      rec({ localRecordingId: 'pending', state: 'uploading', uploadedAt: null }),
    ]
    const plan = planCleanup(recordings, now)
    expect(plan.clean).toEqual(['old'])
    expect(plan.keep).toEqual(['fresh', 'pending'])
  })

  it('汇总占用并区分受保护与保留期内数据', () => {
    const summary = summarizeCache([
      rec({ localRecordingId: 'a', fileSize: 100 }),
      rec({ localRecordingId: 'b', state: 'uploading', fileSize: 200, uploadedAt: null }),
      rec({ localRecordingId: 'c', fileExists: false, fileSize: 999 }),
    ])
    expect(summary.count).toBe(2)
    expect(summary.totalBytes).toBe(300)
    expect(summary.retainedBytes).toBe(100)
    expect(summary.protectedBytes).toBe(200)
    expect(summary.protectedCount).toBe(1)
  })

  it('保留天数默认 7 天', () => {
    expect(LOCAL_RETENTION_DAYS).toBe(7)
  })
})

describe('formatBytes', () => {
  it('可读展示', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.0 KB')
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB')
    expect(formatBytes(2 * 1024 * 1024 * 1024)).toBe('2.00 GB')
  })
})
