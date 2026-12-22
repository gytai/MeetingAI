import { describe, expect, it } from 'vitest'

import {
  checkAudioFile,
  defaultSettings,
  LOCAL_RETENTION_DAYS,
  MAX_FILE_BYTES,
  mergeSettings,
} from '../src/shared/settings'

describe('defaultSettings', () => {
  it('默认不写任何服务器地址，避免误导', () => {
    const settings = defaultSettings()
    expect(settings.server.baseUrl).toBe('')
    expect(settings.server.apiPrefix).toBe('')
    expect(settings.closeToTray).toBe(true)
    expect(settings.autoLaunch).toBe(false)
    expect(settings.localRetentionDays).toBe(LOCAL_RETENTION_DAYS)
  })
})

describe('mergeSettings', () => {
  it('容忍损坏或缺字段的持久化数据', () => {
    expect(mergeSettings(null).server.baseUrl).toBe('')
    expect(mergeSettings('broken').closeToTray).toBe(true)
    expect(mergeSettings({ server: { baseUrl: 'http://192.168.1.20:8000' } }).server.baseUrl).toBe(
      'http://192.168.1.20:8000',
    )
  })

  it('保留天数固定为协议值，不接受外部覆盖', () => {
    expect(mergeSettings({ localRetentionDays: 30 }).localRetentionDays).toBe(LOCAL_RETENTION_DAYS)
  })
})

describe('checkAudioFile', () => {
  it('接受支持的扩展名并归一化 MIME', () => {
    expect(checkAudioFile('周会.m4a', 1024, 'audio/x-m4a')).toEqual({
      ok: true,
      contentType: 'audio/mp4',
      reason: '',
    })
    expect(checkAudioFile('录音.mp4', 1024, 'video/mp4').contentType).toBe('audio/mp4')
    expect(checkAudioFile('录音.webm', 1024, 'video/webm').contentType).toBe('audio/webm')
  })

  it('拒绝不支持的扩展名', () => {
    const result = checkAudioFile('录音.txt', 1024)
    expect(result.ok).toBe(false)
    expect(result.reason).toContain('格式不支持')
  })

  it('拒绝空文件', () => {
    expect(checkAudioFile('录音.wav', 0).ok).toBe(false)
  })

  it('单文件超过 500MB 拒绝，但不限制同一会议累计', () => {
    expect(checkAudioFile('录音.wav', MAX_FILE_BYTES).ok).toBe(true)
    const over = checkAudioFile('录音.wav', MAX_FILE_BYTES + 1)
    expect(over.ok).toBe(false)
    expect(over.reason).toContain('单文件超过 500MB')
  })

  it('MIME 与扩展名不匹配时拒绝', () => {
    const result = checkAudioFile('录音.wav', 1024, 'audio/mpeg')
    expect(result.ok).toBe(false)
    expect(result.reason).toContain('不匹配')
  })

  it('空 MIME 或 octet-stream 按扩展名归一化', () => {
    expect(checkAudioFile('录音.wav', 1024, '').ok).toBe(true)
    expect(checkAudioFile('录音.wav', 1024, 'application/octet-stream').ok).toBe(true)
  })
})
