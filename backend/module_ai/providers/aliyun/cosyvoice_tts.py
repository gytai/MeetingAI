"""
阿里云百炼 CosyVoice 流式语音合成（TTS）适配器。

按中文句末标点边接收 LLM 文本边合成音频切片；若未安装 `dashscope` SDK、无有效 Key 或云端合成异常，
自动优雅降级为 `audio_format="browser_tts"` 切片（保留完整口型振幅和字符偏移，前端无缝回退 Web Speech 播报）。
"""

import asyncio
import base64
import math
import re
from collections.abc import AsyncIterator

from module_ai.providers.base import BaseTTSProvider, TTSChunk
from utils.log_util import logger

_SENTENCE_SPLIT_RE = re.compile(r'([。！？；\n!?])')


def _estimate_duration_ms(text: str) -> int:
    clean_len = max(1, len(text.strip()))
    return max(600, int(clean_len * 220))


def _generate_lip_sync_levels(text: str, duration_ms: int) -> list[float]:
    steps = max(4, min(36, duration_ms // 140))
    levels: list[float] = []
    seed = sum(ord(ch) for ch in text[:16]) % 7
    for idx in range(steps):
        if idx == steps - 1:
            levels.append(0.1)
            continue
        wave = 0.52 + 0.36 * math.sin((idx + seed) * 1.15) * math.cos(idx * 0.45)
        levels.append(round(max(0.12, min(0.95, wave)), 2))
    return levels


class AliyunCosyVoiceTTSProvider(BaseTTSProvider):
    """阿里云百炼 CosyVoice 流式语音合成实现（带 `browser_tts` 优雅降级）。"""

    def __init__(self, *, api_key: str, voice_spec: str = 'cosyvoice-v3-flash:longxiaochun') -> None:
        self.api_key = (api_key or '').strip()
        spec = (voice_spec or 'cosyvoice-v3-flash:longxiaochun').strip()
        if ':' in spec:
            model_name, voice_name = spec.split(':', 1)
        else:
            model_name, voice_name = 'cosyvoice-v3-flash', spec
        self.model = model_name.strip() or 'cosyvoice-v3-flash'
        self.voice = voice_name.strip() or 'longxiaochun'

    def _synthesize_sentence_sync(self, sentence: str) -> tuple[str, str]:
        """
        尝试同步调用 DashScope CosyVoice 合成单句音频。

        :return: (audio_base64, audio_format)
        """
        if not self.api_key:
            return '', 'browser_tts'
        try:
            import dashscope  # type: ignore[import-not-found]
            from dashscope.audio.tts_v2 import SpeechSynthesizer  # type: ignore[import-not-found]

            dashscope.api_key = self.api_key
            synthesizer = SpeechSynthesizer(model=self.model, voice=self.voice)
            audio_bytes = synthesizer.call(sentence)
            if isinstance(audio_bytes, (bytes, bytearray)) and len(audio_bytes) > 0:
                return base64.b64encode(bytes(audio_bytes)).decode('ascii'), 'mp3'
        except ImportError:
            logger.debug('未安装 dashscope SDK，CosyVoice 自动降级为 browser_tts')
        except Exception as exc:
            logger.warning(f'CosyVoice 云端合成失败，单句降级为 browser_tts: {type(exc).__name__}: {exc}')
        return '', 'browser_tts'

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
            while True:
                match = _SENTENCE_SPLIT_RE.search(buffer)
                if not match:
                    break
                end_pos = match.end()
                sentence = buffer[:end_pos]
                buffer = buffer[end_pos:]
                start_offset = char_cursor
                char_cursor += len(sentence)
                clean = sentence.strip()
                if not clean:
                    continue
                seq += 1
                audio_b64, audio_fmt = await asyncio.to_thread(self._synthesize_sentence_sync, clean)
                duration_ms = _estimate_duration_ms(clean)
                yield TTSChunk(
                    turn_id=turn_id,
                    seq=seq,
                    text=clean,
                    audio_base64=audio_b64,
                    audio_format=audio_fmt,
                    duration_ms=duration_ms,
                    lip_sync_levels=_generate_lip_sync_levels(clean, duration_ms),
                    char_start=start_offset,
                    char_end=char_cursor,
                    is_end=False,
                )

        # 冲刷尾句
        tail = buffer.strip()
        if tail:
            start_offset = char_cursor
            char_cursor += len(buffer)
            seq += 1
            audio_b64, audio_fmt = await asyncio.to_thread(self._synthesize_sentence_sync, tail)
            duration_ms = _estimate_duration_ms(tail)
            yield TTSChunk(
                turn_id=turn_id,
                seq=seq,
                text=tail,
                audio_base64=audio_b64,
                audio_format=audio_fmt,
                duration_ms=duration_ms,
                lip_sync_levels=_generate_lip_sync_levels(tail, duration_ms),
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
