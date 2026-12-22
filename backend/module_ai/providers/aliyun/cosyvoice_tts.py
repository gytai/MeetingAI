"""
阿里云百炼 CosyVoice 流式语音合成（TTS）适配器。

直接通过原生 `websockets` 对接 DashScope `/api-ws/v1/inference` 双向流式协议，
零 `dashscope` SDK 依赖；若未配置 API Key、云端合成超时或异常，自动切换
`EdgeNeuralTTSProvider` 高清神经语音兜底，仅当 CosyVoice 与 Edge 均失败时才
降级为 `browser_tts` 浏览器原生语音。
"""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import websockets

from module_ai.providers.base import BaseTTSProvider, TTSChunk
from module_ai.providers.edge_tts_provider import (
    EdgeNeuralTTSProvider,
    clean_tts_text,
    estimate_tts_duration_ms,
    generate_lip_sync_levels,
    split_tts_sentences,
)
from utils.log_util import logger

# 兼容旧模块私有命名
_estimate_duration_ms = estimate_tts_duration_ms
_generate_lip_sync_levels = generate_lip_sync_levels

_COSYVOICE_WS_TIMEOUT_SEC = 12.0
_DEFAULT_DASHSCOPE_HOST = 'dashscope.aliyuncs.com'


def _derive_inference_ws_url(base_url: str) -> str:
    """根据大模型 BaseURL 推导 DashScope 语音推理 WebSocket 地址。"""
    parsed = urlparse((base_url or '').strip())
    host = parsed.netloc or _DEFAULT_DASHSCOPE_HOST
    scheme = 'ws' if parsed.scheme == 'http' else 'wss'
    return f'{scheme}://{host}/api-ws/v1/inference'


class AliyunCosyVoiceTTSProvider(BaseTTSProvider):
    """阿里云百炼 CosyVoice 流式语音合成实现（带 Edge 神经语音高清兜底）。"""

    def __init__(
        self,
        *,
        api_key: str,
        voice_spec: str = 'cosyvoice-v3-flash:longxiaochun',
        base_url: str = 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        fallback_edge_voice: str = 'zh-CN-XiaoxiaoNeural',
    ) -> None:
        """初始化 CosyVoice 模型、音色、网关地址与高清兜底音色。"""
        self.api_key = (api_key or '').strip()
        spec = (voice_spec or 'cosyvoice-v3-flash:longxiaochun').strip()
        if ':' in spec:
            model_name, voice_name = spec.split(':', 1)
        else:
            model_name, voice_name = 'cosyvoice-v3-flash', spec
        self.model = model_name.strip() or 'cosyvoice-v3-flash'
        self.voice = voice_name.strip() or 'longxiaochun'
        self.base_url = (base_url or '').strip()
        self.fallback_edge_voice = (fallback_edge_voice or '').strip() or 'zh-CN-XiaoxiaoNeural'

    @staticmethod
    def _parse_ws_event(raw: Any) -> dict[str, Any]:
        """将 WebSocket 文本帧解析为事件字典（非 JSON 或异常帧返回空字典）。"""
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, (bytes, bytearray)):
            try:
                raw = raw.decode('utf-8')
            except Exception:
                return {}
        if not isinstance(raw, str):
            return {}
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _extract_event_name(event: dict[str, Any]) -> str:
        """提取事件名（兼容 header.event 与顶层 event/type）。"""
        header = event.get('header')
        if isinstance(header, dict):
            name = header.get('event')
            if name:
                return str(name).strip()
        for key in ('event', 'type'):
            if event.get(key):
                return str(event[key]).strip()
        return ''

    @staticmethod
    def _extract_error_message(event: dict[str, Any]) -> str:
        """提取 task-failed 事件中的错误信息。"""
        header = event.get('header') if isinstance(event.get('header'), dict) else {}
        payload = event.get('payload') if isinstance(event.get('payload'), dict) else {}
        for candidate in (
            header.get('error_message') if isinstance(header, dict) else None,
            header.get('error_code') if isinstance(header, dict) else None,
            payload.get('error_message'),
            payload.get('message'),
            payload.get('error'),
            event.get('message'),
        ):
            if candidate:
                return str(candidate)[:160]
        return '未知错误'

    async def _synthesize_cosyvoice_ws(self, sentence: str) -> bytes:
        """
        通过原生 WebSocket 调用 CosyVoice 合成单句 mp3 音频。

        协议流程：run-task -> task-started -> continue-task -> finish-task -> 二进制音频帧 -> task-finished。
        """
        if not self.api_key:
            raise RuntimeError('未配置阿里云 API Key')
        ws_url = _derive_inference_ws_url(self.base_url)
        headers = {'Authorization': f'Bearer {self.api_key}'}
        task_id = uuid4().hex

        async def _run() -> bytes:
            audio = bytearray()
            async with websockets.connect(
                ws_url,
                additional_headers=headers,
                open_timeout=min(8.0, _COSYVOICE_WS_TIMEOUT_SEC),
                close_timeout=2.0,
                ping_interval=None,
                max_size=None,
            ) as ws:
                await ws.send(
                    json.dumps(
                        {
                            'header': {
                                'action': 'run-task',
                                'task_id': task_id,
                                'streaming': 'duplex',
                            },
                            'payload': {
                                'task_group': 'audio',
                                'task': 'tts',
                                'function': 'SpeechSynthesizer',
                                'model': self.model,
                                'parameters': {
                                    'text_type': 'PlainText',
                                    'voice': self.voice,
                                    'format': 'mp3',
                                    'sample_rate': 22050,
                                    'volume': 50,
                                    'rate': 1.0,
                                    'pitch': 1.0,
                                },
                                'input': {},
                            },
                        }
                    )
                )

                # 等待 task-started；期间若收到 task-failed 立即失败
                while True:
                    raw = await ws.recv()
                    if isinstance(raw, (bytes, bytearray)):
                        audio.extend(raw)
                        continue
                    event = self._parse_ws_event(raw)
                    event_name = self._extract_event_name(event)
                    if event_name == 'task-failed':
                        raise RuntimeError(f'CosyVoice 任务启动失败：{self._extract_error_message(event)}')
                    if event_name == 'task-started':
                        break

                await ws.send(
                    json.dumps(
                        {
                            'header': {
                                'action': 'continue-task',
                                'task_id': task_id,
                                'streaming': 'duplex',
                            },
                            'payload': {'input': {'text': sentence}},
                        }
                    )
                )
                await ws.send(
                    json.dumps(
                        {
                            'header': {
                                'action': 'finish-task',
                                'task_id': task_id,
                                'streaming': 'duplex',
                            },
                            'payload': {'input': {}},
                        }
                    )
                )

                while True:
                    raw = await ws.recv()
                    if isinstance(raw, (bytes, bytearray)):
                        if raw:
                            audio.extend(raw)
                        continue
                    event = self._parse_ws_event(raw)
                    event_name = self._extract_event_name(event)
                    if event_name == 'task-failed':
                        raise RuntimeError(f'CosyVoice 合成失败：{self._extract_error_message(event)}')
                    if event_name == 'task-finished':
                        break

            return bytes(audio)

        return await asyncio.wait_for(_run(), timeout=_COSYVOICE_WS_TIMEOUT_SEC)

    async def synthesize_with_fallback(self, sentence: str) -> tuple[str, str, str, str]:
        """
        合成单句音频并自动兜底。

        :param sentence: 待朗读文本（内部自动清洗 Markdown 符号）
        :return: (audio_base64, audio_format, actual_provider, detail)
        """
        clean = clean_tts_text(sentence)
        if not clean:
            return '', 'browser_tts', 'browser_tts', '待合成文本为空，已降级为浏览器语音'

        reason = ''
        if not self.api_key:
            reason = '未配置阿里云 API Key'
        else:
            try:
                audio_bytes = await self._synthesize_cosyvoice_ws(clean)
                if audio_bytes:
                    audio_b64 = base64.b64encode(audio_bytes).decode('ascii')
                    return audio_b64, 'mp3', 'aliyun_cosyvoice', '阿里云 CosyVoice 合成成功'
                reason = '云端返回空音频'
            except Exception as exc:
                reason = f'{type(exc).__name__}: {exc}'
                reason = reason[:120]
                logger.warning(f'CosyVoice 云端合成失败，准备切换 Edge 神经语音兜底: {reason}')
            else:
                logger.warning(f'CosyVoice 云端返回空音频，准备切换 Edge 神经语音兜底: {clean[:30]}')

        # 云端 CosyVoice 不可用：自动切换 Edge 神经语音高清兜底
        edge_provider = EdgeNeuralTTSProvider(voice=self.fallback_edge_voice)
        try:
            edge_b64, _edge_fmt = await edge_provider.synthesize_text(clean)
        except Exception as exc:
            logger.warning(f'Edge 神经语音兜底异常: {type(exc).__name__}: {exc}')
            edge_b64 = ''
        if edge_b64:
            return (
                edge_b64,
                'mp3',
                'edge_tts',
                f'云端 CosyVoice 不可用（{reason}），已自动切换 Edge 神经语音兜底',
            )

        logger.warning(f'CosyVoice 与 Edge 神经语音均不可用，降级为 browser_tts（{reason}）')
        return (
            '',
            'browser_tts',
            'browser_tts',
            f'云端 CosyVoice 与 Edge 神经语音均不可用（{reason}），已降级为浏览器语音',
        )

    async def synthesize_stream(
        self,
        text_stream: AsyncIterator[str],
        turn_id: str,
    ) -> AsyncIterator[TTSChunk]:
        buffer = ''
        char_cursor = 0
        seq = 0

        async for delta in text_stream:
            if not delta:
                continue
            buffer += delta
            before_len = len(buffer)
            sentences, remaining = split_tts_sentences(buffer)
            consumed_len = before_len - len(remaining)
            if sentences:
                consumed_text = buffer[:consumed_len]
                search_pos = 0
                for sentence in sentences:
                    rel = consumed_text.find(sentence, search_pos)
                    if rel < 0:
                        rel = search_pos
                    end_rel = min(consumed_len, rel + len(sentence))
                    search_pos = end_rel
                    clean = clean_tts_text(sentence)
                    if not clean:
                        continue
                    audio_b64, audio_fmt, _provider, _detail = await self.synthesize_with_fallback(clean)
                    duration_ms = estimate_tts_duration_ms(clean)
                    seq += 1
                    yield TTSChunk(
                        turn_id=turn_id,
                        seq=seq,
                        text=clean,
                        audio_base64=audio_b64,
                        audio_format=audio_fmt,
                        duration_ms=duration_ms,
                        lip_sync_levels=generate_lip_sync_levels(clean, duration_ms),
                        char_start=char_cursor + rel,
                        char_end=char_cursor + end_rel,
                        is_end=False,
                    )
                char_cursor += consumed_len
                buffer = remaining

        # 冲刷尾句
        tail = clean_tts_text(buffer)
        if tail:
            start_offset = char_cursor
            char_cursor += len(buffer)
            seq += 1
            audio_b64, audio_fmt, _provider, _detail = await self.synthesize_with_fallback(tail)
            duration_ms = estimate_tts_duration_ms(tail)
            yield TTSChunk(
                turn_id=turn_id,
                seq=seq,
                text=tail,
                audio_base64=audio_b64,
                audio_format=audio_fmt,
                duration_ms=duration_ms,
                lip_sync_levels=generate_lip_sync_levels(tail, duration_ms),
                char_start=start_offset,
                char_end=char_cursor,
                is_end=True,
            )
        else:
            seq += 1
            yield TTSChunk(
                turn_id=turn_id,
                seq=seq,
                text='',
                audio_base64='',
                audio_format='browser_tts',
                duration_ms=0,
                lip_sync_levels=[],
                char_start=char_cursor,
                char_end=char_cursor,
                is_end=True,
            )
