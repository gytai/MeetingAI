/**
 * 录音采集能力与 PCM 处理（纯函数，便于单测）。
 *
 * 边界：Mac 首版仅麦克风，不请求系统声音权限、不显示系统声音勾选项；
 * Windows 支持麦克风与 WASAPI loopback 系统声音。两者可配置选择或混合。
 */

/** 采集能力。 */
export interface CaptureCapabilities {
  microphone: boolean
  systemAudio: boolean
  /** 系统声音在界面上的标注；Mac 为 null（不显示该选项） */
  systemAudioLabel: string | null
  /** 权限说明 */
  permissionHint: string
}

/**
 * 按平台返回采集能力。
 *
 * @param platform process.platform
 * @returns 采集能力
 */
export function captureCapabilities(platform: string): CaptureCapabilities {
  if (platform === 'win32') {
    return {
      microphone: true,
      systemAudio: true,
      systemAudioLabel: '系统声音 · Windows / WASAPI loopback',
      permissionHint: '设置 → 隐私和安全性 → 麦克风，并允许系统声音捕捉（Windows / WASAPI loopback）',
    }
  }
  return {
    microphone: true,
    systemAudio: false,
    systemAudioLabel: null,
    permissionHint: '系统设置 → 隐私与安全性 → 麦克风 → 允许 MeetingAI。Mac 首版不请求系统声音权限。',
  }
}

/** 输入设备。 */
export interface InputDevice {
  deviceId: string
  label: string
  kind: 'microphone' | 'system'
}

/**
 * 设备热插拔后自动重选：优先保留原设备，否则选第一个可用输入。
 *
 * @param devices 当前可用设备
 * @param preferredId 之前选择的设备ID
 * @returns 选中的设备ID；无可用设备时返回 null
 */
export function pickInputDevice(devices: InputDevice[], preferredId: string | null): string | null {
  if (!devices.length) return null
  if (preferredId && devices.some((device) => device.deviceId === preferredId)) return preferredId
  return devices[0].deviceId
}

/**
 * 校验采集配置：Mac 不允许系统声音，Windows 允许麦克风、系统声音或混合。
 *
 * @param platform process.platform
 * @param microphone 是否采集麦克风
 * @param systemAudio 是否采集系统声音
 * @returns 是否合法
 */
export function isCaptureConfigValid(platform: string, microphone: boolean, systemAudio: boolean): boolean {
  if (!microphone && !systemAudio) return false
  if (systemAudio && !captureCapabilities(platform).systemAudio) return false
  return true
}

/**
 * 混合两路 16 位 PCM（单声道）。
 *
 * 超出范围时裁剪到 int16 边界，避免爆音。
 *
 * @param mic 麦克风采样
 * @param system 系统声音采样
 * @param micGain 麦克风增益
 * @param systemGain 系统声音增益
 * @returns 混合后的采样（长度取较长一路）
 */
export function mixPcm16(mic: Int16Array, system: Int16Array, micGain = 1, systemGain = 1): Int16Array {
  const length = Math.max(mic.length, system.length)
  const out = new Int16Array(length)
  for (let index = 0; index < length; index += 1) {
    const a = index < mic.length ? mic[index] * micGain : 0
    const b = index < system.length ? system[index] * systemGain : 0
    const mixed = Math.round(a + b)
    out[index] = mixed > 32767 ? 32767 : mixed < -32768 ? -32768 : mixed
  }
  return out
}

/**
 * 生成 WAV 文件头（16 位单声道）。
 *
 * @param dataBytes PCM 数据字节数
 * @param sampleRate 采样率
 * @returns 44 字节的 WAV 头
 */
export function wavHeader(dataBytes: number, sampleRate: number): Uint8Array {
  const header = new Uint8Array(44)
  const view = new DataView(header.buffer)
  const writeText = (offset: number, text: string) => {
    for (let index = 0; index < text.length; index += 1) view.setUint8(offset + index, text.charCodeAt(index))
  }
  writeText(0, 'RIFF')
  view.setUint32(4, 36 + dataBytes, true)
  writeText(8, 'WAVE')
  writeText(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // 单声道
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true) // 字节率
  view.setUint16(32, 2, true) // 块对齐
  view.setUint16(34, 16, true) // 位深
  writeText(36, 'data')
  view.setUint32(40, dataBytes, true)
  return header
}

/** 采集采样率：16kHz 单声道，兼顾体积与转写质量。 */
export const SAMPLE_RATE = 16000
