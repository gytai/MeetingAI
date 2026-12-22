import { describe, expect, it } from 'vitest'

import {
  HelperSystemAudioCapture,
  MockSystemAudioCapture,
  createSystemAudioCapture,
} from '../src/main/recording/systemAudio'

describe('createSystemAudioCapture', () => {
  it('Mac 首版不提供系统声音采集器', () => {
    expect(createSystemAudioCapture('darwin', { command: 'helper', args: [] })).toBeNull()
    expect(createSystemAudioCapture('darwin', null)).toBeNull()
  })

  it('Windows 未配置助手时使用 Mock（仅联调，不可作为真机验收）', () => {
    const capture = createSystemAudioCapture('win32', null)
    expect(capture).toBeInstanceOf(MockSystemAudioCapture)
    expect(capture?.label).toContain('Mock')
  })

  it('Windows 配置助手后可实例化 HelperSystemAudioCapture', () => {
    const capture = createSystemAudioCapture('win32', {
      command: 'C:/tools/wasapi-loopback.exe',
      args: ['--rate', '16000'],
      sampleRate: 16000,
    })
    expect(capture).toBeInstanceOf(HelperSystemAudioCapture)
    expect(capture?.available).toBe(true)
    expect(capture?.label).toContain('WASAPI loopback')
  })

  it('未配置 command 时 Helper 不可用', async () => {
    const capture = new HelperSystemAudioCapture({ command: '', args: [] })
    expect(capture.available).toBe(false)
    await expect(capture.start(() => undefined)).rejects.toThrow('未配置系统声音采集助手')
  })
})
