import { describe, expect, it } from 'vitest'

import {
  captureCapabilities,
  isCaptureConfigValid,
  mixPcm16,
  pickInputDevice,
  SAMPLE_RATE,
  wavHeader,
} from '../src/shared/recording'

describe('captureCapabilities', () => {
  it('Mac 首版仅麦克风，不提供系统声音选项', () => {
    const mac = captureCapabilities('darwin')
    expect(mac.microphone).toBe(true)
    expect(mac.systemAudio).toBe(false)
    expect(mac.systemAudioLabel).toBeNull()
    expect(mac.permissionHint).toContain('不请求系统声音权限')
  })

  it('Windows 支持麦克风与 WASAPI loopback，并明确标注', () => {
    const win = captureCapabilities('win32')
    expect(win.systemAudio).toBe(true)
    expect(win.systemAudioLabel).toContain('WASAPI loopback')
  })
})

describe('isCaptureConfigValid', () => {
  it('至少选一路', () => {
    expect(isCaptureConfigValid('win32', false, false)).toBe(false)
    expect(isCaptureConfigValid('win32', true, false)).toBe(true)
    expect(isCaptureConfigValid('win32', false, true)).toBe(true)
  })

  it('Mac 不允许系统声音', () => {
    expect(isCaptureConfigValid('darwin', true, true)).toBe(false)
    expect(isCaptureConfigValid('darwin', true, false)).toBe(true)
  })
})

describe('pickInputDevice', () => {
  const devices = [
    { deviceId: 'a', label: '内置麦克风', kind: 'microphone' as const },
    { deviceId: 'b', label: 'USB 麦克风', kind: 'microphone' as const },
  ]

  it('优先保留原设备', () => {
    expect(pickInputDevice(devices, 'b')).toBe('b')
  })

  it('设备断开时自动重选第一个可用输入', () => {
    expect(pickInputDevice(devices, 'gone')).toBe('a')
  })

  it('无可用设备时返回 null', () => {
    expect(pickInputDevice([], 'a')).toBeNull()
  })
})

describe('mixPcm16', () => {
  it('混合两路并裁剪到 int16 边界', () => {
    const mic = Int16Array.from([100, -100, 32767])
    const system = Int16Array.from([50, -50, 32767])
    const mixed = mixPcm16(mic, system)
    expect(Array.from(mixed)).toEqual([150, -150, 32767])
  })

  it('长度取较长一路，缺位补零', () => {
    const mixed = mixPcm16(Int16Array.from([10]), Int16Array.from([5, 7]))
    expect(Array.from(mixed)).toEqual([15, 7])
  })
})

describe('wavHeader', () => {
  it('生成 44 字节头并写入数据长度', () => {
    const header = wavHeader(3200, SAMPLE_RATE)
    expect(header.byteLength).toBe(44)
    const view = new DataView(header.buffer)
    expect(String.fromCharCode(header[0], header[1], header[2], header[3])).toBe('RIFF')
    expect(view.getUint32(4, true)).toBe(36 + 3200)
    expect(view.getUint16(22, true)).toBe(1) // 单声道
    expect(view.getUint32(24, true)).toBe(SAMPLE_RATE)
    expect(view.getUint32(40, true)).toBe(3200)
  })
})
