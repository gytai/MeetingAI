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
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

import websockets

from module_ai.providers.base import BaseASRProvider, TranscriptChunk
from module_ai.speaker_diarizer import RealtimeSpeakerDiarizer
from utils.log_util import logger

# 支持 /api-ws/v1/realtime + fun-asr 实时流式转写的模型名
_DEFAULT_REALTIME_ASR_MODEL = 'qwen-audio-3.0-realtime-plus'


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
    ) -> None:
        self.api_key = (api_key or '').strip()
        self.model = (model or _DEFAULT_REALTIME_ASR_MODEL).strip()
        self.base_url = (base_url or '').strip()

    async def stream_transcribe(
        self,
        audio_queue: asyncio.Queue[bytes | None],
        sample_rate: int = 16000,
    ) -> AsyncIterator[TranscriptChunk]:
        if not self.api_key:
            logger.warning('AliyunParaformerASRProvider 未配置 API Key，无法启动实时转写')
            await self._drain_queue(audio_queue)
            return

        ws_url = _derive_realtime_ws_url(self.base_url, self.model)
        headers = {
            'Authorization': f'Bearer {self.api_key}',
            'OpenAI-Beta': 'realtime=v1',
        }
        session_start_ms = int(time.time() * 1000)
        diarizer = RealtimeSpeakerDiarizer(sample_rate=sample_rate)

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
                                        'threshold': 0.15,
                                        'silence_duration_ms': 500,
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
                                elif ev_type == 'input_audio_buffer.speech_started':
                                    speech_start_wall_ms = int(time.time() * 1000)
                                    active_item_id = str(ev.get('item_id') or '') or None
                                    last_speech_start_ms = max(0, speech_start_wall_ms - session_start_ms)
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
                                            )
                                        )
                                elif ev_type == 'response.created':
                                    try:
                                        await ws.send(json.dumps({'type': 'response.cancel'}))
                                    except Exception:
                                        pass
                                elif ev_type == 'error':
                                    logger.warning(f'云端 ASR 返回错误事件: {ev}')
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
                await asyncio.sleep(1.0)

            if stop_requested:
                return

    @staticmethod
    async def _drain_queue(audio_queue: asyncio.Queue[bytes | None]) -> None:
        try:
            while True:
                frame = await audio_queue.get()
                if frame is None:
                    break
        except asyncio.CancelledError:
            raise
