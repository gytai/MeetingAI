/**
 * 基于本地 WebRTC 回环（Loopback RTCPeerConnection）的 TTS 播放器。
 *
 * 原理说明：
 * 在 Chrome / Edge 等浏览器中，麦克风的 `echoCancellation: true`（WebRTC APM AEC3）
 * 主要对通过 `RTCPeerConnection` 远端音轨播出的声音具备完整参考信号；
 * 直接通过 `<audio>` 或 `AudioContext.destination` 播放音频往往拿不到精确的回声参考，
 * 在“笔记本直接外放 + 笔记本自带麦”场景下极易漏音并被 ASR 录回。
 *
 * 本播放器在浏览器本地零网络开销建立一条 `txPc -> rxPc` 音频回环：
 *   MP3 Base64 -> decodeAudioData -> AudioBufferSourceNode -> AnalyserNode -> MediaStreamDestination
 *   -> txPc -> rxPc -> <audio autoplay> -> 扬声器
 * 既能让底层回声消除精准拿到小美播放声波，又能通过 AnalyserNode 精确驱动数字人口型；
 * 若当前浏览器不支持回环或握手失败，自动无缝降级为直接 WebAudio 输出。
 */

export interface Mp3PlaybackHooks {
  onLevel?: (level: number) => void
  onProgress?: (ratio: number) => void
  isCancelled?: () => boolean
}

export interface WebRtcAecTtsPlayer {
  readonly isUsingWebRtcAec: boolean
  preloadBase64: (audioBase64: string) => void
  playMp3Base64: (audioBase64: string, hooks?: Mp3PlaybackHooks) => Promise<boolean>
  stopCurrent: () => void
  dispose: () => void
}

const LOOPBACK_CONNECT_TIMEOUT_MS = 1200
const MAX_DECODED_CACHE = 16

function decodeBase64ToArrayBuffer(b64: string): ArrayBuffer {
  const binary = atob(b64)
  const len = binary.length
  const bytes = new Uint8Array(len)
  for (let i = 0; i < len; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes.buffer
}

export function createWebRtcAecTtsPlayer(): WebRtcAecTtsPlayer {
  let audioCtx: AudioContext | null = null
  let analyser: AnalyserNode | null = null
  let mediaDest: MediaStreamAudioDestinationNode | null = null
  let txPc: RTCPeerConnection | null = null
  let rxPc: RTCPeerConnection | null = null
  let remoteAudioEl: HTMLAudioElement | null = null
  let routeMode: 'uninitialized' | 'webrtc' | 'direct' = 'uninitialized'
  let initPromise: Promise<void> | null = null

  let currentSource: AudioBufferSourceNode | null = null
  let currentRafId: number | null = null
  let finishActivePlay: ((played: boolean) => void) | null = null

  const decodedCache = new Map<string, Promise<AudioBuffer | null>>()

  function ensureAudioContext(): AudioContext | null {
    if (typeof window === 'undefined') return null
    const AudioCtx = window.AudioContext
    if (!AudioCtx) return null
    if (!audioCtx || audioCtx.state === 'closed') {
      audioCtx = new AudioCtx()
      analyser = audioCtx.createAnalyser()
      analyser.fftSize = 256
      routeMode = 'uninitialized'
      initPromise = null
    }
    return audioCtx
  }

  function cleanupLoopbackOnly() {
    if (remoteAudioEl) {
      try {
        remoteAudioEl.pause()
        remoteAudioEl.srcObject = null
      } catch {
        // ignore
      }
      remoteAudioEl = null
    }
    if (txPc) {
      try {
        txPc.close()
      } catch {
        // ignore
      }
      txPc = null
    }
    if (rxPc) {
      try {
        rxPc.close()
      } catch {
        // ignore
      }
      rxPc = null
    }
    if (mediaDest && analyser) {
      try {
        analyser.disconnect(mediaDest)
      } catch {
        // ignore
      }
    }
    mediaDest = null
  }

  function switchToDirectOutput(ctx: AudioContext) {
    cleanupLoopbackOnly()
    if (analyser) {
      try {
        analyser.disconnect()
      } catch {
        // ignore
      }
      analyser.connect(ctx.destination)
    }
    routeMode = 'direct'
  }

  async function initOutputRoute(ctx: AudioContext): Promise<void> {
    if (routeMode === 'webrtc' || routeMode === 'direct') return
    if (initPromise) return initPromise

    initPromise = (async () => {
      if (
        !analyser ||
        typeof RTCPeerConnection === 'undefined' ||
        typeof ctx.createMediaStreamDestination !== 'function'
      ) {
        switchToDirectOutput(ctx)
        return
      }

      try {
        const dest = ctx.createMediaStreamDestination()
        mediaDest = dest
        analyser.disconnect()
        analyser.connect(dest)

        const localTx = new RTCPeerConnection()
        const localRx = new RTCPeerConnection()
        txPc = localTx
        rxPc = localRx

        const track = dest.stream.getAudioTracks()[0]
        if (!track) {
          throw new Error('no_audio_track')
        }
        localTx.addTrack(track, dest.stream)

        const remoteStreamReady = new Promise<MediaStream>((resolve, reject) => {
          const timer = window.setTimeout(() => reject(new Error('webrtc_loopback_timeout')), LOOPBACK_CONNECT_TIMEOUT_MS)
          localRx.ontrack = (ev: RTCTrackEvent) => {
            window.clearTimeout(timer)
            const stream = ev.streams[0] || new MediaStream([ev.track])
            resolve(stream)
          }
        })

        localTx.onicecandidate = (ev) => {
          if (ev.candidate && localRx.signalingState !== 'closed') {
            void localRx.addIceCandidate(ev.candidate).catch(() => {})
          }
        }
        localRx.onicecandidate = (ev) => {
          if (ev.candidate && localTx.signalingState !== 'closed') {
            void localTx.addIceCandidate(ev.candidate).catch(() => {})
          }
        }

        const offer = await localTx.createOffer({ offerToReceiveAudio: false })
        await localTx.setLocalDescription(offer)
        await localRx.setRemoteDescription(offer)
        const answer = await localRx.createAnswer()
        await localRx.setLocalDescription(answer)
        await localTx.setRemoteDescription(answer)

        const remoteStream = await remoteStreamReady
        const audioEl = new Audio()
        audioEl.autoplay = true
        ;(audioEl as HTMLAudioElement & { playsInline?: boolean }).playsInline = true
        audioEl.muted = false
        audioEl.srcObject = remoteStream
        remoteAudioEl = audioEl
        await audioEl.play()

        routeMode = 'webrtc'
      } catch {
        switchToDirectOutput(ctx)
      }
    })()

    return initPromise
  }

  function decodeCached(audioBase64: string): Promise<AudioBuffer | null> {
    if (!audioBase64) return Promise.resolve(null)
    const cached = decodedCache.get(audioBase64)
    if (cached) return cached

    const ctx = ensureAudioContext()
    if (!ctx) return Promise.resolve(null)

    const task = (async () => {
      try {
        const raw = decodeBase64ToArrayBuffer(audioBase64)
        return await ctx.decodeAudioData(raw)
      } catch {
        return null
      }
    })()

    if (decodedCache.size >= MAX_DECODED_CACHE) {
      const oldestKey = decodedCache.keys().next().value
      if (oldestKey !== undefined) decodedCache.delete(oldestKey)
    }
    decodedCache.set(audioBase64, task)
    return task
  }

  function stopCurrent() {
    if (currentRafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(currentRafId)
      currentRafId = null
    }
    if (currentSource) {
      try {
        currentSource.onended = null
        currentSource.stop()
        currentSource.disconnect()
      } catch {
        // ignore
      }
      currentSource = null
    }
    if (finishActivePlay) {
      const done = finishActivePlay
      finishActivePlay = null
      done(true)
    }
  }

  function preloadBase64(audioBase64: string) {
    if (!audioBase64) return
    void decodeCached(audioBase64)
  }

  async function playMp3Base64(audioBase64: string, hooks?: Mp3PlaybackHooks): Promise<boolean> {
    const ctx = ensureAudioContext()
    if (!ctx || !analyser) return false
    if (hooks?.isCancelled?.()) return true

    try {
      if (ctx.state === 'suspended') {
        await ctx.resume()
      }
    } catch {
      return false
    }

    await initOutputRoute(ctx)
    if (hooks?.isCancelled?.()) return true

    if (routeMode === 'webrtc' && remoteAudioEl && remoteAudioEl.paused) {
      try {
        await remoteAudioEl.play()
      } catch {
        switchToDirectOutput(ctx)
      }
    }

    const buffer = await decodeCached(audioBase64)
    if (!buffer) return false
    if (hooks?.isCancelled?.()) return true

    stopCurrent()

    return await new Promise<boolean>((resolve) => {
      let settled = false
      const settle = (ok: boolean) => {
        if (settled) return
        settled = true
        if (currentRafId !== null && typeof cancelAnimationFrame === 'function') {
          cancelAnimationFrame(currentRafId)
          currentRafId = null
        }
        if (currentSource === source) {
          currentSource = null
        }
        if (finishActivePlay === settle) {
          finishActivePlay = null
        }
        resolve(ok)
      }
      finishActivePlay = settle

      const source = ctx.createBufferSource()
      source.buffer = buffer
      source.connect(analyser!)
      currentSource = source

      const activeAnalyser = analyser!
      const freqBuf = new Uint8Array(new ArrayBuffer(activeAnalyser.frequencyBinCount))
      const startedAt = ctx.currentTime
      const durationSec = Math.max(0.05, buffer.duration)

      const tick = () => {
        if (settled || hooks?.isCancelled?.()) {
          if (hooks?.isCancelled?.()) stopCurrent()
          return
        }
        activeAnalyser.getByteFrequencyData(freqBuf)
        let sum = 0
        for (let i = 0; i < freqBuf.length; i++) sum += freqBuf[i]
        const avg = sum / freqBuf.length / 255
        hooks?.onLevel?.(Math.min(1, avg * 2.8))
        const ratio = Math.min(1, Math.max(0, (ctx.currentTime - startedAt) / durationSec))
        hooks?.onProgress?.(ratio)
        currentRafId = requestAnimationFrame(tick)
      }

      source.onended = () => {
        hooks?.onProgress?.(1)
        settle(true)
      }

      try {
        source.start(0)
        if (typeof requestAnimationFrame === 'function') {
          currentRafId = requestAnimationFrame(tick)
        }
      } catch {
        settle(false)
      }
    })
  }

  function dispose() {
    stopCurrent()
    decodedCache.clear()
    cleanupLoopbackOnly()
    if (audioCtx && audioCtx.state !== 'closed') {
      void audioCtx.close().catch(() => {})
    }
    audioCtx = null
    analyser = null
    routeMode = 'uninitialized'
    initPromise = null
  }

  return {
    get isUsingWebRtcAec() {
      return routeMode === 'webrtc'
    },
    preloadBase64,
    playMp3Base64,
    stopCurrent,
    dispose,
  }
}
