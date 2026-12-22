/**
 * 系统声音采集（Windows / WASAPI loopback）。
 *
 * 边界：Mac 首版不请求系统声音权限，也不实例化任何系统声音采集器。
 * 真机需要外部采集助手（原生 WASAPI loopback 进程，输出 s16le PCM 到 stdout）；
 * 未配置助手时使用 Mock 实现，便于无真机环境下联调与单测。
 */

import { spawn, type ChildProcess } from 'node:child_process'

import { SAMPLE_RATE } from '../../shared/recording'

/** 系统声音采集器接口。 */
export interface SystemAudioCapture {
  /** 是否可用（平台支持且助手已配置） */
  readonly available: boolean
  /** 采集器说明，用于界面标注 */
  readonly label: string
  start(onFrame: (pcm: Int16Array) => void): Promise<void>
  stop(): Promise<void>
  /** 采集器异常（启动失败、进程异常退出）时回调，用于界面提示 */
  onError?: (message: string) => void
}

/** 采集助手配置。 */
export interface SystemAudioHelperConfig {
  /** 助手可执行文件路径 */
  command: string
  /** 额外参数 */
  args: string[]
  sampleRate?: number
}

/**
 * Mock 采集器：产生静音帧，用于无真机环境的联调与测试。
 */
export class MockSystemAudioCapture implements SystemAudioCapture {
  readonly available = true
  readonly label = '系统声音 · Windows / WASAPI loopback（Mock）'
  private timer: NodeJS.Timeout | null = null

  async start(onFrame: (pcm: Int16Array) => void): Promise<void> {
    if (this.timer) return
    const frameBytes = (SAMPLE_RATE / 10) * 2
    this.timer = setInterval(() => onFrame(new Int16Array(frameBytes / 2)), 100)
  }

  async stop(): Promise<void> {
    if (!this.timer) return
    clearInterval(this.timer)
    this.timer = null
  }
}

/**
 * 助手进程采集器：从外部进程的 stdout 读取 s16le PCM。
 *
 * 真机验证项：助手需以 WASAPI loopback 打开系统声音并按 16kHz 单声道输出。
 */
export class HelperSystemAudioCapture implements SystemAudioCapture {
  readonly available: boolean
  readonly label = '系统声音 · Windows / WASAPI loopback'
  private child: ChildProcess | null = null

  constructor(private readonly config: SystemAudioHelperConfig) {
    this.available = Boolean(config.command)
  }

  onError?: (message: string) => void

  async start(onFrame: (pcm: Int16Array) => void): Promise<void> {
    if (!this.available) throw new Error('未配置系统声音采集助手')
    if (this.child) return
    const child = spawn(this.config.command, this.config.args, { stdio: ['ignore', 'pipe', 'pipe'] })
    this.child = child
    // 启动失败（路径不存在等）不得抛未捕获异常，回报错误并释放采集器
    child.on('error', (error: Error) => {
      this.child = null
      this.onError?.(`系统声音采集助手启动失败：${error.message}`)
    })
    // 消费 stderr，避免助手大量输出阻塞进程
    child.stderr.on('data', () => undefined)
    child.on('exit', (code) => {
      this.child = null
      if (code !== 0) this.onError?.(`系统声音采集助手异常退出（code=${code}）`)
    })
    let pending = Buffer.alloc(0)
    child.stdout.on('data', (chunk: Buffer) => {
      pending = Buffer.concat([pending, chunk])
      const frameBytes = ((this.config.sampleRate ?? SAMPLE_RATE) / 10) * 2
      while (pending.length >= frameBytes) {
        const frame = pending.subarray(0, frameBytes)
        pending = pending.subarray(frameBytes)
        const samples = new Int16Array(frameBytes / 2)
        for (let index = 0; index < samples.length; index += 1) {
          samples[index] = frame.readInt16LE(index * 2)
        }
        onFrame(samples)
      }
    })
  }

  async stop(): Promise<void> {
    if (!this.child) return
    this.child.kill()
    this.child = null
  }
}

/**
 * 按平台与配置创建系统声音采集器。
 *
 * @param platform process.platform
 * @param helper 助手配置（未配置时返回 Mock）
 * @returns 采集器；Mac 返回 null
 */
export function createSystemAudioCapture(
  platform: string,
  helper: SystemAudioHelperConfig | null,
): SystemAudioCapture | null {
  // Mac 首版不请求系统声音权限，直接不提供该能力
  if (platform !== 'win32') return null
  if (helper?.command) return new HelperSystemAudioCapture(helper)
  return new MockSystemAudioCapture()
}
