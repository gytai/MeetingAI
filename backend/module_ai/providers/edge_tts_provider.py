"""
微软 Edge 神经语音（edge-tts）流式语音合成适配器。

无需云端 API Key，直接复用 edge-tts 免费神经语音合成高质量 mp3 音频；
同时提供文本清洗、智能口播切句、时长估算与口型振幅等共用辅助函数，
供 CosyVoice / Edge 等 TTS 供应商复用，彻底告别浏览器机械音。
"""

import asyncio
import base64
import math
import re
from collections.abc import AsyncIterator

from module_ai.providers.base import BaseTTSProvider, TTSChunk
from utils.log_util import logger

try:  # pragma: no cover - 依赖缺失时在调用处优雅降级
    import edge_tts
except ImportError:  # pragma: no cover
    edge_tts = None  # type: ignore[assignment]

DEFAULT_EDGE_VOICE = 'zh-CN-XiaoxiaoNeural'

# 常用中文神经音色（含大陆、粤语与台湾地区口音）
EDGE_TTS_VOICES: tuple[str, ...] = (
    'zh-CN-XiaoxiaoNeural',
    'zh-CN-XiaoyiNeural',
    'zh-CN-YunxiNeural',
    'zh-CN-YunjianNeural',
    'zh-CN-YunyangNeural',
    'zh-CN-YunxiaNeural',
    'zh-CN-liaoning-XiaobeiNeural',
    'zh-CN-shaanxi-XiaoniNeural',
    'zh-HK-HiuMaanNeural',
    'zh-HK-WanLungNeural',
    'zh-TW-HsiaoChenNeural',
    'zh-TW-HsiaoYuNeural',
    'zh-TW-YunJheNeural',
)

# 强句末标点：命中且当前句去空白 >= 8 字时立即切句
_STRONG_SENTENCE_ENDINGS = frozenset('。！？!?\n')
# 弱停顿标点：句长 >= 35 字时可提前切句，平衡首字延迟与语音连贯度
_SOFT_SENTENCE_BREAKS = frozenset('，、；,;')
# 紧跟在句末标点后的闭合引号/括号，切句时一并带上
_TRAILING_CLOSERS = frozenset('”’」』）)】》"\'')
_MIN_STRONG_SENTENCE_LEN = 8
_SOFT_SPLIT_MIN_LEN = 35


def clean_tts_text(text: str) -> str:
    """
    清洗待朗读文本：去除残余 Markdown 符号与多余空白，避免 TTS 朗读符号。

    :param text: 原始文本
    :return: 适合直接送入 TTS 的纯净文本
    """
    raw = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    if not raw.strip():
        return ''

    # 代码块围栏与行内反引号
    raw = re.sub(r'```[a-zA-Z0-9_+-]*', '', raw)
    raw = raw.replace('`', '')
    # 行首标题标记（# / ## / ### ...）
    raw = re.sub(r'(?m)^[ \t]{0,3}#{1,6}[ \t]*', '', raw)
    # 行首列表前缀（- / * / + / • / 有序列表）与引用前缀 >
    raw = re.sub(r'(?m)^[ \t]*(?:[-*+•]|\d+[.)])[ \t]+', '', raw)
    raw = re.sub(r'(?m)^[ \t]*>[ \t]?', '', raw)
    # 强调/删除线/剩余 Markdown 符号
    raw = raw.replace('**', '').replace('__', '').replace('~~', '')
    raw = raw.replace('*', '').replace('#', '')
    # 合并多余空白（换行、制表符、连续空格）
    raw = re.sub(r'\s+', ' ', raw)
    # 去掉中文汉字之间被换行引入的多余空格，避免不自然停顿
    raw = re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])', '', raw)
    return raw.strip()


def _find_sentence_cut(buffer: str) -> int | None:
    """在缓冲区中寻找下一个可切句位置（返回切分下标，未命中返回 None）。"""
    total = len(buffer)
    for idx, ch in enumerate(buffer):
        if ch in _STRONG_SENTENCE_ENDINGS:
            if len(buffer[: idx + 1].strip()) >= _MIN_STRONG_SENTENCE_LEN:
                cut = idx + 1
                while cut < total and buffer[cut] in _TRAILING_CLOSERS:
                    cut += 1
                return cut
        elif ch in _SOFT_SENTENCE_BREAKS and len(buffer[: idx + 1].strip()) >= _SOFT_SPLIT_MIN_LEN:
            return idx + 1
    return None


def split_tts_sentences(buffer: str) -> tuple[list[str], str]:
    r"""
    智能口播切句：从文本缓冲区切出可立即合成朗读的完整句子。

    - 遇到强句末标点（。！？!?\\n）且当前句去空白 >= 8 字时切出；
    - 若句长 >= 35 字且遇到逗号/分号（，、；,;）也可提前切出，
      避免 3~4 字碎句反复停顿，同时控制首字延迟。

    :param buffer: 尚未切分的文本缓冲区
    :return: (已切出的句子列表, 剩余未切分缓冲区)
    """
    sentences: list[str] = []
    remaining = buffer or ''
    while remaining:
        cut = _find_sentence_cut(remaining)
        if cut is None:
            break
        piece = remaining[:cut].strip()
        remaining = remaining[cut:]
        if piece:
            sentences.append(piece)
    return sentences, remaining


def estimate_tts_duration_ms(text: str) -> int:
    """估算单句语音播报时长（毫秒），供音频切片与口型节奏使用。"""
    clean_len = max(1, len((text or '').strip()))
    return max(600, int(clean_len * 220))


def generate_lip_sync_levels(text: str, duration_ms: int) -> list[float]:
    """按文本与时长生成平滑的数字人口型振幅包络。"""
    steps = max(4, min(36, max(0, duration_ms) // 140))
    levels: list[float] = []
    seed = sum(ord(ch) for ch in (text or '')[:16]) % 7
    for idx in range(steps):
        if idx == steps - 1:
            levels.append(0.1)
            continue
        wave = 0.52 + 0.36 * math.sin((idx + seed) * 1.15) * math.cos(idx * 0.45)
        levels.append(round(max(0.12, min(0.95, wave)), 2))
    return levels


# 兼容旧模块私有命名（避免历史调用方与测试引用失效）
_estimate_duration_ms = estimate_tts_duration_ms
_generate_lip_sync_levels = generate_lip_sync_levels


def _resolve_voice(voice: str | None) -> str:
    """规范化 Edge 音色名：空串或误传 CosyVoice 冒号格式时回退默认中文神经音色。"""
    candidate = (voice or '').strip()
    if not candidate or ':' in candidate:
        return DEFAULT_EDGE_VOICE
    return candidate


def _locate_sentences(consumed_text: str, sentences: list[str]) -> list[tuple[int, int]]:
    """在已消费文本中依次定位切出句子的相对区间（用于精确字符偏移）。"""
    spans: list[tuple[int, int]] = []
    search_pos = 0
    for sentence in sentences:
        rel = consumed_text.find(sentence, search_pos)
        if rel < 0:
            rel = search_pos
        end_rel = min(len(consumed_text), rel + len(sentence))
        spans.append((rel, end_rel))
        search_pos = end_rel
    return spans


class EdgeNeuralTTSProvider(BaseTTSProvider):
    """微软 Edge 神经语音流式合成实现（免费高质量中文 mp3）。"""

    def __init__(
        self,
        voice: str = DEFAULT_EDGE_VOICE,
        rate: str = '+2%',
        pitch: str = '+0Hz',
        timeout_sec: float = 12.0,
    ) -> None:
        """初始化 Edge 神经语音合成参数。"""
        self.voice = _resolve_voice(voice)
        self.rate = (rate or '+2%').strip()
        self.pitch = (pitch or '+0Hz').strip()
        self.timeout_sec = float(timeout_sec) if timeout_sec and timeout_sec > 0 else 12.0

    async def synthesize_text(self, text: str) -> tuple[str, str]:
        """
        合成单段文本为 mp3 音频。

        :param text: 待朗读文本
        :return: (audio_base64, audio_format)；失败时返回 ('', 'browser_tts')
        """
        clean = clean_tts_text(text)
        if not clean:
            return '', 'browser_tts'
        if edge_tts is None:
            logger.warning('未安装 edge-tts，Edge 神经语音降级为 browser_tts')
            return '', 'browser_tts'

        async def _collect_audio() -> bytes:
            audio = bytearray()
            communicate = edge_tts.Communicate(
                clean,
                voice=self.voice,
                rate=self.rate,
                pitch=self.pitch,
            )
            async for chunk in communicate.stream():
                if not isinstance(chunk, dict):
                    continue
                if chunk.get('type') == 'audio':
                    data = chunk.get('data')
                    if isinstance(data, (bytes, bytearray)) and data:
                        audio.extend(data)
            return bytes(audio)

        try:
            audio_bytes = await asyncio.wait_for(_collect_audio(), timeout=self.timeout_sec)
            if audio_bytes:
                return base64.b64encode(audio_bytes).decode('ascii'), 'mp3'
            logger.warning('Edge 神经语音返回空音频，降级为 browser_tts')
        except Exception as exc:
            logger.warning(f'Edge 神经语音合成失败，降级为 browser_tts: {type(exc).__name__}: {exc}')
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
            before_len = len(buffer)
            sentences, remaining = split_tts_sentences(buffer)
            consumed_len = before_len - len(remaining)
            if sentences:
                consumed_text = buffer[:consumed_len]
                spans = _locate_sentences(consumed_text, sentences)
                for sentence, (rel_start, rel_end) in zip(sentences, spans, strict=False):
                    clean = clean_tts_text(sentence)
                    if not clean:
                        continue
                    audio_b64, audio_fmt = await self.synthesize_text(clean)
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
                        char_start=char_cursor + rel_start,
                        char_end=char_cursor + rel_end,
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
            audio_b64, audio_fmt = await self.synthesize_text(tail)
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
