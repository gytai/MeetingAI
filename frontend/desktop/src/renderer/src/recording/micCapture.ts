/**
 * 麦克风采集：Web Audio 采集 16kHz 单声道 16 位 PCM，经 IPC 送入主进程。
 *
 * 系统声音（Windows / WASAPI loopback）由主进程采集器负责，渲染进程不请求系统声音权限。
 */

import type { InputDevice } from '@shared/recording'

export interface MicCaptureHandle {
  stop: () => Promise<void>
  stream: MediaStream
  label: string
  /** 设备断开时回调，由调用方自动重选可用麦克风 */
  onEnded: (handler: () => void) => void
}

/**
 * 列出可用输入设备。
 *
 * @returns 输入设备列表
 */
export async function listInputDevices(): Promise<InputDevice[]> {
  if (!navigator.mediaDevices?.enumerateDevices) return []
  const devices = await navigator.mediaDevices.enumerateDevices()
  return devices
    .filter((device) => device.kind === 'audioinput')
    .map((device, index) => ({
      deviceId: device.deviceId,
      label: device.label || `麦克风 ${index + 1}`,
      kind: 'microphone' as const,
    }))
}

/**
 * 启动麦克风采集。
 *
 * @param options 采集选项
 * @returns 采集句柄
 */
export async function startMicCapture(options: {
  deviceId?: string | null
  onFrame: (frame: ArrayBuffer) => void
}): Promise<MicCaptureHandle> {
  const constraints: MediaStreamConstraints = {
    audio: {
      deviceId: options.deviceId ? { exact: options.deviceId } : undefined,
      channelCount: 1,
      echoCancellation: false,
      noiseSuppression: false,
      autoGainControl: false,
    },
    video: false,
  }
  const stream = await navigator.mediaDevices.getUserMedia(constraints)
  const track = stream.getAudioTracks()[0]

  let context: AudioContext
  try {
    context = new AudioContext({ sampleRate: 16000 })
  } catch {
    context = new AudioContext()
  }
  const source = context.createMediaStreamSource(stream)
  // ScriptProcessor 在 Electron/Chromium 下可用且无需额外模块加载
  const processor = context.createScriptProcessor(4096, 1, 1)
  const ratio = context.sampleRate / 16000

  processor.onaudioprocess = (event) => {
    const input = event.inputBuffer.getChannelData(0)
    const outLength = Math.max(1, Math.floor(input.length / ratio))
    const pcm = new Int16Array(outLength)
    for (let index = 0; index < outLength; index += 1) {
      const start = Math.floor(index * ratio)
      const end = Math.min(input.length, Math.floor((index + 1) * ratio))
      let sum = 0
      for (let cursor = start; cursor < end; cursor += 1) sum += input[cursor]
      const sample = sum / Math.max(1, end - start)
      const clamped = sample > 1 ? 1 : sample < -1 ? -1 : sample
      pcm[index] = Math.round(clamped * 32767)
    }
    options.onFrame(pcm.buffer.slice(0) as ArrayBuffer)
  }

  source.connect(processor)
  processor.connect(context.destination)

  return {
    stream,
    label: track?.label || '默认麦克风',
    onEnded: (handler) => {
      track?.addEventListener('ended', () => handler())
    },
    stop: async () => {
      processor.disconnect()
      source.disconnect()
      for (const item of stream.getTracks()) item.stop()
      await context.close()
    },
  }
}

/**
 * 监听设备热插拔并回调。
 *
 * @param handler 回调
 * @returns 取消监听函数
 */
export function watchDeviceChanges(handler: () => void): () => void {
  if (!navigator.mediaDevices?.addEventListener) return () => undefined
  navigator.mediaDevices.addEventListener('devicechange', handler)
  return () => navigator.mediaDevices.removeEventListener('devicechange', handler)
}
