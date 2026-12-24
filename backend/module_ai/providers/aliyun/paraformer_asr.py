"""
阿里云百炼 / Maas 实时流式语音识别（ASR）适配器。

直接通过原生 `websockets` 对接 `/api-ws/v1/realtime` 双向流式语音识别协议
（内置 `fun-asr` + Server VAD，支持逐字临时字幕 `delta` 与句末定稿 `completed`），
无需额外专有 SDK，自动适配 `token-plan.cn-beijing.maas.aliyuncs.com` 与 `dashscope.aliyuncs.com`。
"""

import asyncio
import base64
import json
import math
import struct
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

import websockets

from module_ai.providers.base import BaseASRProvider, TranscriptChunk
from module_ai.speaker_diarizer import RealtimeSpeakerDiarizer
from utils.log_util import logger

# 支持 /api-ws/v1/realtime + fun-asr 实时流式转写的模型名
_DEFAULT_REALTIME_ASR_MODEL = 'qwen-audio-3.0-realtime-plus'

# 实时流式 ASR 的 Server VAD 参数：尽量等待说话人自然停顿时长，减少一句话被拆成多段
_REALTIME_VAD_THRESHOLD = 0.20
_REALTIME_VAD_PREFIX_PADDING_MS = 300
_REALTIME_VAD_SILENCE_MS = 950

# 离线/补录转写使用更宽松的 VAD 静音判定，并在结尾补足静音收尾
_OFFLINE_VAD_THRESHOLD = 0.20
_OFFLINE_VAD_PREFIX_PADDING_MS = 300
_OFFLINE_VAD_SILENCE_MS = 1200
_OFFLINE_SILENCE_TAIL_SEC = 1.5

# Realtime 协议中常见的非致命竞态错误（如 response.cancel 晚于回复结束、收尾空缓冲 commit），
# 这些事件不影响后续音频流转写，不应把语音服务标记为“不可达”。
_BENIGN_REALTIME_ERROR_CODES = {
    'response_cancel_not_active',
    'input_audio_buffer_commit_empty',
}
_BENIGN_REALTIME_ERROR_SUBSTRINGS = (
    'no active response',
    'response_cancel_not_active',
    'input_audio_buffer_commit_empty',
    'buffer too small',
)


def _is_benign_realtime_error(ev: dict[str, Any]) -> bool:
    """判断 Realtime WebSocket 下发的 error 事件是否为可忽略的非致命竞态提示。"""
    err = ev.get('error')
    err_dict = err if isinstance(err, dict) else {}
    code = str(err_dict.get('code') or '').strip().lower()
    if code in _BENIGN_REALTIME_ERROR_CODES:
        return True
    msg = str(err_dict.get('message') or '').strip().lower()
    return any(token in msg for token in _BENIGN_REALTIME_ERROR_SUBSTRINGS)


def _derive_realtime_ws_url(base_url: str, model: str) -> str:
    """根据用户配置的大模型 BaseURL 推导实时 WebSocket 接入地址。"""
    parsed = urlparse((base_url or '').strip())
    host = parsed.netloc or 'dashscope.aliyuncs.com'
    scheme = 'ws' if parsed.scheme == 'http' else 'wss'
    effective_model = (model or '').strip() or _DEFAULT_REALTIME_ASR_MODEL
    if 'maas.aliyuncs.com' in host and effective_model in {
        'qwen-audio-3.0-asr-flash',
        'paraformer-realtime-v2',
        'paraformer-realtime-8k-v2',
    }:
        effective_model = _DEFAULT_REALTIME_ASR_MODEL
    return f'{scheme}://{host}/api-ws/v1/realtime?model={effective_model}'


async def probe_realtime_asr(
    base_url: str,
    model: str,
    api_key: str,
    *,
    timeout: float = 4.0,
) -> tuple[bool, int, str]:
    """轻量探测云端实时语音识别 WebSocket 网关是否可达。"""
    if not (api_key or '').strip():
        return False, 0, '未配置语音服务 API Key'
    ws_url = _derive_realtime_ws_url(base_url, model)
    headers = {
        'Authorization': f'Bearer {api_key.strip()}',
        'OpenAI-Beta': 'realtime=v1',
    }
    start = time.perf_counter()
    try:
        async with websockets.connect(
            ws_url,
            additional_headers=headers,
            open_timeout=timeout,
            close_timeout=2.0,
            ping_interval=None,
        ) as ws:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=min(3.0, timeout))
                ev = json.loads(raw) if isinstance(raw, str) else {}
                if ev.get('type') == 'error':
                    err_msg = str((ev.get('error') or {}).get('message') or ev)
                    latency = int((time.perf_counter() - start) * 1000)
                    return False, latency, f'云端语音服务返回错误：{err_msg[:120]}'
            except TimeoutError:
                pass
            latency = int((time.perf_counter() - start) * 1000)
            return True, latency, f'云端语音服务（{model or _DEFAULT_REALTIME_ASR_MODEL}）连通正常'
    except Exception as exc:
        latency = int((time.perf_counter() - start) * 1000)
        return False, latency, f'云端语音服务不可达（{type(exc).__name__}）：{str(exc)[:120]}'


def _pcm16_stats(frame: bytes) -> tuple[float, int]:
    """计算 Int16 PCM 帧的归一化 RMS 与峰值，便于排查静音或设备选错。"""
    n = len(frame) // 2
    if n <= 0:
        return 0.0, 0
    samples = struct.unpack(f'<{n}h', frame[: n * 2])
    peak = max(abs(s) for s in samples)
    rms = math.sqrt(sum(s * s for s in samples) / n) / 32768.0
    return rms, peak


def _extract_cloud_speaker(ev: dict[str, Any]) -> str | None:
    """若云端 ASR 事件携带说话人字段（speaker_id / speaker），优先归一化使用。"""
    raw = ev.get('speaker_id')
    if raw is None:
        raw = ev.get('speaker')
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit():
        return f'说话人 {int(text) + 1}' if int(text) == 0 else f'说话人 {int(text)}'
    return text


class AliyunParaformerASRProvider(BaseASRProvider):
    """阿里云百炼 / Maas 实时流式语音识别实现（WebSocket Realtime + fun-asr）。"""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = _DEFAULT_REALTIME_ASR_MODEL,
        base_url: str = 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        on_status_change: Callable[[bool, str], Awaitable[None] | None] | None = None,
    ) -> None:
        self.api_key = (api_key or '').strip()
        self.model = (model or _DEFAULT_REALTIME_ASR_MODEL).strip()
        self.base_url = (base_url or '').strip()
        self._on_status_change = on_status_change

    async def _notify_status(self, available: bool, reason: str) -> None:
        if self._on_status_change is None:
            return
        try:
            res = self._on_status_change(available, reason)
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass

    async def stream_transcribe(
        self,
        audio_queue: asyncio.Queue[bytes | None],
        sample_rate: int = 16000,
        known_speakers: list[Any] | None = None,
        *,
        origin_wall_ms: int | None = None,
    ) -> AsyncIterator[TranscriptChunk]:
        if not self.api_key:
            logger.warning('AliyunParaformerASRProvider 未配置 API Key，无法启动实时转写')
            await self._notify_status(False, '未配置云端语音 API Key，已切换为录音留存模式')
            await self._drain_queue(audio_queue)
            return

        ws_url = _derive_realtime_ws_url(self.base_url, self.model)
        headers = {
            'Authorization': f'Bearer {self.api_key}',
            'OpenAI-Beta': 'realtime=v1',
        }
        # 相对时间基准：会话管理器传入会议真实开始时刻的墙钟毫秒，使晚开麦、重连后
        # 产出的 start_ms/end_ms 仍相对会议开始；未传入时回退为本次建流时刻。
        # 重连复用同一基准，保证断线前后时间轴连续。
        session_start_ms = origin_wall_ms if origin_wall_ms is not None else int(time.time() * 1000)
        from module_ai.speaker_diarizer import KnownSpeakerProfile  # noqa: PLC0415

        diarizer = RealtimeSpeakerDiarizer(
            sample_rate=sample_rate,
            known_speakers=[k for k in (known_speakers or []) if isinstance(k, KnownSpeakerProfile)],
        )

        while True:
            first_frame = await audio_queue.get()
            if first_frame is None:
                return

            result_queue: asyncio.Queue[TranscriptChunk | None] = asyncio.Queue()
            audio_ring: deque[tuple[int, bytes]] = deque(maxlen=450)  # 最近约 45 秒音频帧用于实时声纹分离
            stop_requested = False

            def _slice_ring_audio(start_wall_ms: int, end_wall_ms: int, min_start_ms: int = 0) -> bytes:
                eff_start = max(min_start_ms, start_wall_ms - 180)
                parts = [
                    pcm
                    for ts_ms, pcm in list(audio_ring)
                    if eff_start <= ts_ms <= (end_wall_ms + 120)
                ]
                return b''.join(parts)

            try:
                first_rms, first_peak = _pcm16_stats(first_frame)
                audio_ring.append((int(time.time() * 1000), first_frame))
                logger.info(
                    f'正在连接云端实时语音识别网关: {ws_url} '
                    f'(首帧 {len(first_frame)}B, rms={first_rms:.4f}, peak={first_peak})'
                )
                async with websockets.connect(
                    ws_url,
                    additional_headers=headers,
                    open_timeout=10,
                    ping_interval=20,
                    ping_timeout=20,
                ) as ws:
                    # 等待服务端 session.created 再发送 session.update
                    try:
                        init_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                        init_ev = json.loads(init_raw) if isinstance(init_raw, str) else {}
                        logger.info(f'云端 ASR 握手成功: event={init_ev.get("type")}')
                    except Exception as exc:
                        logger.warning(f'等待云端 ASR session.created 超时/异常: {exc}')

                    await ws.send(
                        json.dumps(
                            {
                                'type': 'session.update',
                                'session': {
                                    'modalities': ['text'],
                                    'input_audio_format': 'pcm16',
                                    'input_audio_transcription': {'model': 'fun-asr'},
                                    'turn_detection': {
                                        'type': 'server_vad',
                                        'threshold': _REALTIME_VAD_THRESHOLD,
                                        'prefix_padding_ms': _REALTIME_VAD_PREFIX_PADDING_MS,
                                        'silence_duration_ms': _REALTIME_VAD_SILENCE_MS,
                                        'create_response': False,
                                    },
                                },
                            }
                        )
                    )

                    if first_frame:
                        await ws.send(
                            json.dumps(
                                {
                                    'type': 'input_audio_buffer.append',
                                    'audio': base64.b64encode(first_frame).decode('ascii'),
                                }
                            )
                        )

                    async def _feeder() -> None:
                        nonlocal stop_requested
                        frames_sent = 1
                        max_rms_window = first_rms
                        max_peak_window = first_peak
                        last_log_ts = time.monotonic()
                        try:
                            while True:
                                frame = await audio_queue.get()
                                if frame is None:
                                    stop_requested = True
                                    try:
                                        await ws.send(json.dumps({'type': 'input_audio_buffer.commit'}))
                                    except Exception:
                                        pass
                                    break
                                if frame:
                                    audio_ring.append((int(time.time() * 1000), frame))
                                    rms, peak = _pcm16_stats(frame)
                                    if rms > max_rms_window:
                                        max_rms_window = rms
                                    if peak > max_peak_window:
                                        max_peak_window = peak
                                    await ws.send(
                                        json.dumps(
                                            {
                                                'type': 'input_audio_buffer.append',
                                                'audio': base64.b64encode(frame).decode('ascii'),
                                            }
                                        )
                                    )
                                    frames_sent += 1
                                    now_t = time.monotonic()
                                    if now_t - last_log_ts >= 5.0:
                                        logger.info(
                                            f'云端 ASR 音频推流心跳: frames={frames_sent}, '
                                            f'5s最大RMS={max_rms_window:.4f}, 最大峰值={max_peak_window}'
                                        )
                                        max_rms_window = 0.0
                                        max_peak_window = 0
                                        last_log_ts = now_t
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            logger.warning(f'云端 ASR 上行音频流结束: {type(exc).__name__}: {exc}')

                    async def _reader() -> None:
                        last_speech_start_ms = 0
                        speech_start_wall_ms = 0
                        last_utterance_end_wall_ms = 0
                        active_item_id: str | None = None
                        pending_audio_by_item: dict[str, bytes] = {}
                        pending_audio_fifo: deque[bytes] = deque(maxlen=20)
                        asr_marked_available = False
                        # 当前语音段是否经历过独立的 speech_started 事件，定稿时写入
                        # TranscriptChunk.has_speech_start，供实时入库阻止完整句被再次合并
                        cur_utterance_has_speech_start = False

                        async def _mark_available(reason: str) -> None:
                            nonlocal asr_marked_available
                            if not asr_marked_available:
                                asr_marked_available = True
                                await self._notify_status(True, reason)

                        try:
                            async for raw in ws:
                                if not isinstance(raw, str):
                                    continue
                                try:
                                    ev = json.loads(raw)
                                except json.JSONDecodeError:
                                    continue
                                ev_type = ev.get('type')
                                if ev_type == 'session.updated':
                                    logger.info(
                                        f'云端 ASR 会话参数已生效 (fun-asr + server_vad, 声纹引擎={diarizer.engine_name})'
                                    )
                                    asr_marked_available = True
                                    await self._notify_status(True, '云端实时语音识别已连接')
                                elif ev_type == 'input_audio_buffer.speech_started':
                                    speech_start_wall_ms = int(time.time() * 1000)
                                    active_item_id = str(ev.get('item_id') or '') or None
                                    last_speech_start_ms = max(0, speech_start_wall_ms - session_start_ms)
                                    cur_utterance_has_speech_start = True
                                    logger.info(f'云端 ASR 检测到人声开始 ({last_speech_start_ms}ms)')
                                elif ev_type == 'input_audio_buffer.speech_stopped':
                                    stop_wall_ms = int(time.time() * 1000)
                                    item_id = str(ev.get('item_id') or active_item_id or '')
                                    seg_start = speech_start_wall_ms or max(0, stop_wall_ms - 2500)
                                    seg_pcm = _slice_ring_audio(seg_start, stop_wall_ms, last_utterance_end_wall_ms)
                                    last_utterance_end_wall_ms = stop_wall_ms
                                    if seg_pcm:
                                        if item_id:
                                            pending_audio_by_item[item_id] = seg_pcm
                                            if len(pending_audio_by_item) > 30:
                                                oldest_key = next(iter(pending_audio_by_item))
                                                pending_audio_by_item.pop(oldest_key, None)
                                        pending_audio_fifo.append(seg_pcm)
                                    speech_start_wall_ms = 0
                                elif ev_type == 'conversation.item.input_audio_transcription.delta':
                                    combined = f'{ev.get("text") or ""}{ev.get("stash") or ""}'.strip()
                                    if combined:
                                        await _mark_available('云端实时语音识别正常')
                                        now_wall = int(time.time() * 1000)
                                        now_rel = max(0, now_wall - session_start_ms)
                                        speaker_label = _extract_cloud_speaker(ev)
                                        if not speaker_label:
                                            live_pcm = _slice_ring_audio(
                                                speech_start_wall_ms or max(0, now_wall - 2000),
                                                now_wall,
                                                last_utterance_end_wall_ms,
                                            )
                                            speaker_label = diarizer.peek(live_pcm) if live_pcm else diarizer.current_speaker
                                        await result_queue.put(
                                            TranscriptChunk(
                                                speaker_label=speaker_label,
                                                content=combined,
                                                start_ms=last_speech_start_ms or now_rel,
                                                end_ms=now_rel,
                                                is_final=False,
                                                confidence=0.92,
                                                source_type='realtime',
                                            )
                                        )
                                elif ev_type == 'conversation.item.input_audio_transcription.completed':
                                    transcript = str(ev.get('transcript') or '').strip()
                                    if transcript:
                                        await _mark_available('云端实时语音识别正常')
                                        now_wall = int(time.time() * 1000)
                                        now_rel = max(0, now_wall - session_start_ms)
                                        speaker_label = _extract_cloud_speaker(ev)
                                        if not speaker_label:
                                            item_id = str(ev.get('item_id') or '')
                                            seg_pcm = pending_audio_by_item.pop(item_id, b'') if item_id else b''
                                            if not seg_pcm and pending_audio_fifo:
                                                seg_pcm = pending_audio_fifo.popleft()
                                            if not seg_pcm:
                                                seg_pcm = _slice_ring_audio(
                                                    speech_start_wall_ms or max(0, now_wall - 2500),
                                                    now_wall,
                                                    last_utterance_end_wall_ms,
                                                )
                                                last_utterance_end_wall_ms = now_wall
                                            speaker_label = (
                                                diarizer.identify(seg_pcm, is_final=True)
                                                if seg_pcm
                                                else diarizer.current_speaker
                                            )
                                        logger.info(
                                            f'云端 ASR 定稿句 [{speaker_label}] ({diarizer.last_debug_info}): {transcript}'
                                        )
                                        await result_queue.put(
                                            TranscriptChunk(
                                                speaker_label=speaker_label,
                                                content=transcript,
                                                start_ms=last_speech_start_ms or max(0, now_rel - 1500),
                                                end_ms=now_rel,
                                                is_final=True,
                                                confidence=0.96,
                                                source_type='realtime',
                                                has_speech_start=cur_utterance_has_speech_start,
                                            )
                                        )
                                        cur_utterance_has_speech_start = False
                                elif ev_type == 'response.created':
                                    try:
                                        await ws.send(json.dumps({'type': 'response.cancel'}))
                                    except Exception:
                                        pass
                                elif ev_type == 'error':
                                    if _is_benign_realtime_error(ev):
                                        logger.debug(f'忽略云端 ASR 非致命竞态事件: {ev}')
                                        continue
                                    logger.warning(f'云端 ASR 返回错误事件: {ev}')
                                    err_msg = str((ev.get('error') or {}).get('message') or '云端语音服务异常')
                                    asr_marked_available = False
                                    await self._notify_status(False, f'云端语音服务异常：{err_msg[:100]}')
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            logger.warning(f'云端 ASR 下行监听结束: {type(exc).__name__}: {exc}')
                        finally:
                            await result_queue.put(None)

                    feeder_task = asyncio.create_task(_feeder())
                    reader_task = asyncio.create_task(_reader())
                    try:
                        while True:
                            item = await result_queue.get()
                            if item is None:
                                break
                            yield item
                    finally:
                        for t in (feeder_task, reader_task):
                            if not t.done():
                                t.cancel()
                                try:
                                    await t
                                except (asyncio.CancelledError, Exception):
                                    pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f'云端实时 ASR 连接异常，将等待后续音频重连: {type(exc).__name__}: {exc}')
                await self._notify_status(False, f'云端语音服务暂不可达（{type(exc).__name__}），已切换为录音留存模式')
                await asyncio.sleep(1.0)

            if stop_requested:
                return

    async def transcribe_pcm_bytes(
        self,
        pcm_bytes: bytes,
        *,
        sample_rate: int = 16000,
        diarizer: RealtimeSpeakerDiarizer | None = None,
        frame_interval_sec: float = 0.02,
    ) -> list[TranscriptChunk]:
        """
        将完整 16kHz 16-bit mono PCM 音频流送入云端 Realtime ASR 进行离线/补录转写。

        以可控倍速推送 PCM 分片并在结尾提交缓冲，自动配合声纹区分器标注说话人；
        若云端不可达或返回致命错误，直接抛出 RuntimeError（绝不静默降级）。
        """
        if not self.api_key:
            raise RuntimeError('未配置云端语音服务 API Key，无法转写录音')
        if not pcm_bytes:
            return []

        ws_url = _derive_realtime_ws_url(self.base_url, self.model)
        headers = {
            'Authorization': f'Bearer {self.api_key}',
            'OpenAI-Beta': 'realtime=v1',
        }
        active_diarizer = diarizer or RealtimeSpeakerDiarizer(sample_rate=sample_rate)
        bytes_per_sec = sample_rate * 2
        frame_bytes = max(3200, int(bytes_per_sec * 0.1))  # 每帧 100ms
        chunks: list[TranscriptChunk] = []
        fatal_error: list[str] = []

        # 记录已推送音频的时间偏移，便于回切声纹片段
        pushed_audio_cursor = 0
        speech_start_audio_ms = 0
        last_utterance_end_audio_ms = 0
        pending_audio_by_item: dict[str, bytes] = {}
        pending_audio_fifo: deque[bytes] = deque(maxlen=40)
        feeder_done = asyncio.Event()
        last_event_monotonic = time.monotonic()

        def _slice_pcm_ms(start_ms: int, end_ms: int) -> bytes:
            s_byte = max(0, int(start_ms * bytes_per_sec / 1000)) & ~1
            e_byte = min(len(pcm_bytes), int(end_ms * bytes_per_sec / 1000)) & ~1
            return pcm_bytes[s_byte:e_byte] if e_byte > s_byte else b''

        try:
            async with websockets.connect(
                ws_url,
                additional_headers=headers,
                open_timeout=10,
                ping_interval=20,
                ping_timeout=20,
            ) as ws:
                try:
                    init_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    init_ev = json.loads(init_raw) if isinstance(init_raw, str) else {}
                    if init_ev.get('type') == 'error':
                        raise RuntimeError(str((init_ev.get('error') or {}).get('message') or init_ev))
                except TimeoutError:
                    pass

                await ws.send(
                    json.dumps(
                        {
                            'type': 'session.update',
                            'session': {
                                'modalities': ['text'],
                                'input_audio_format': 'pcm16',
                                'input_audio_transcription': {'model': 'fun-asr'},
                                'turn_detection': {
                                    'type': 'server_vad',
                                    'threshold': _OFFLINE_VAD_THRESHOLD,
                                    'prefix_padding_ms': _OFFLINE_VAD_PREFIX_PADDING_MS,
                                    'silence_duration_ms': _OFFLINE_VAD_SILENCE_MS,
                                    'create_response': False,
                                },
                            },
                        }
                    )
                )

                async def _feed() -> None:
                    nonlocal pushed_audio_cursor
                    offset = 0
                    total = len(pcm_bytes)
                    while offset < total:
                        frame = pcm_bytes[offset : offset + frame_bytes]
                        offset += len(frame)
                        pushed_audio_cursor = offset
                        await ws.send(
                            json.dumps(
                                {
                                    'type': 'input_audio_buffer.append',
                                    'audio': base64.b64encode(frame).decode('ascii'),
                                }
                            )
                        )
                        if frame_interval_sec > 0:
                            await asyncio.sleep(frame_interval_sec)

                    # 补足静音帮助 server_vad 收尾并触发尾句定稿
                    silence_tail = b'\x00' * int(bytes_per_sec * _OFFLINE_SILENCE_TAIL_SEC)
                    await ws.send(
                        json.dumps(
                            {
                                'type': 'input_audio_buffer.append',
                                'audio': base64.b64encode(silence_tail).decode('ascii'),
                            }
                        )
                    )
                    await asyncio.sleep(0.1)
                    try:
                        await ws.send(json.dumps({'type': 'input_audio_buffer.commit'}))
                    except Exception:
                        pass
                    feeder_done.set()

                async def _read() -> None:
                    nonlocal speech_start_audio_ms, last_utterance_end_audio_ms, last_event_monotonic
                    active_item_id: str | None = None
                    while True:
                        timeout_sec = 3.5 if feeder_done.is_set() else 25.0
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
                        except TimeoutError:
                            if feeder_done.is_set():
                                break
                            continue
                        except websockets.ConnectionClosed:
                            break
                        if not isinstance(raw, str):
                            continue
                        last_event_monotonic = time.monotonic()
                        try:
                            ev = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        ev_type = ev.get('type')
                        cur_audio_ms = int(pushed_audio_cursor * 1000 / bytes_per_sec)
                        if ev_type == 'input_audio_buffer.speech_started':
                            speech_start_audio_ms = int(ev.get('audio_start_ms') or cur_audio_ms)
                            active_item_id = str(ev.get('item_id') or '') or None
                        elif ev_type == 'input_audio_buffer.speech_stopped':
                            stop_ms = int(ev.get('audio_end_ms') or cur_audio_ms)
                            seg_start = speech_start_audio_ms or max(last_utterance_end_audio_ms, stop_ms - 2500)
                            seg_pcm = _slice_pcm_ms(seg_start, stop_ms)
                            last_utterance_end_audio_ms = max(last_utterance_end_audio_ms, stop_ms)
                            item_id = str(ev.get('item_id') or active_item_id or '')
                            if seg_pcm:
                                if item_id:
                                    pending_audio_by_item[item_id] = seg_pcm
                                pending_audio_fifo.append(seg_pcm)
                        elif ev_type == 'conversation.item.input_audio_transcription.completed':
                            transcript = str(ev.get('transcript') or '').strip()
                            if transcript:
                                speaker_label = _extract_cloud_speaker(ev)
                                item_id = str(ev.get('item_id') or '')
                                end_ms = max(last_utterance_end_audio_ms, cur_audio_ms)
                                start_ms = speech_start_audio_ms or max(0, end_ms - 1800)
                                if not speaker_label:
                                    seg_pcm = pending_audio_by_item.pop(item_id, b'') if item_id else b''
                                    if not seg_pcm and pending_audio_fifo:
                                        seg_pcm = pending_audio_fifo.popleft()
                                    if not seg_pcm:
                                        seg_pcm = _slice_pcm_ms(start_ms, end_ms)
                                    speaker_label = (
                                        active_diarizer.identify(seg_pcm, is_final=True)
                                        if seg_pcm
                                        else active_diarizer.current_speaker
                                    )
                                chunks.append(
                                    TranscriptChunk(
                                        speaker_label=speaker_label,
                                        content=transcript,
                                        start_ms=max(0, start_ms),
                                        end_ms=max(start_ms, end_ms),
                                        is_final=True,
                                        confidence=0.96,
                                        source_type='offline',
                                    )
                                )
                                speech_start_audio_ms = 0
                        elif ev_type == 'response.created':
                            try:
                                await ws.send(json.dumps({'type': 'response.cancel'}))
                            except Exception:
                                pass
                        elif ev_type == 'error':
                            if _is_benign_realtime_error(ev):
                                logger.debug(f'离线转写忽略云端 ASR 非致命竞态事件: {ev}')
                                continue
                            err_msg = str((ev.get('error') or {}).get('message') or ev)
                            logger.warning(f'离线转写云端 ASR 返回错误: {err_msg}')
                            fatal_error.append(err_msg)
                            if 'invalid' in err_msg.lower() or 'auth' in err_msg.lower() or 'quota' in err_msg.lower():
                                break

                feed_task = asyncio.create_task(_feed())
                read_task = asyncio.create_task(_read())
                await asyncio.gather(feed_task, read_task)
        except Exception as exc:
            raise RuntimeError(f'云端语音转写服务不可达或连接中断（{type(exc).__name__}）：{str(exc)[:160]}') from exc

        if fatal_error and not chunks:
            raise RuntimeError(f'云端语音转写失败：{fatal_error[0][:160]}')
        return chunks

    @staticmethod
    async def _drain_queue(audio_queue: asyncio.Queue[bytes | None]) -> None:
        try:
            while True:
                frame = await audio_queue.get()
                if frame is None:
                    break
        except asyncio.CancelledError:
            raise
