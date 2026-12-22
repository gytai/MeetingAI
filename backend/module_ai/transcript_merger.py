"""
会议逐字稿碎句平滑合并工具（实时/离线转写/历史导出共用）。

云端实时 ASR 的 Server VAD 在短暂停顿时常把一句完整的话切成多条相邻定稿片段，
本模块提供统一且可测试的合并判定与文本拼接规则，避免语义被生硬截断。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from module_ai.prompts import detect_wake_word
from module_ai.providers.base import TranscriptChunk

_STRONG_END_PUNCT = frozenset('。！？!?.')
_QUESTION_OR_EXCLAIM_END_PUNCT = frozenset('？?！!')
_PERIOD_END_PUNCT = frozenset('。.')

# next 以这些常见承接词开头时，说明上一句的“。”只是语音切分停顿，而非语义终句
_CONTINUATION_PREFIXES: tuple[str, ...] = (
    '然后',
    '但是',
    '不过',
    '而且',
    '所以',
    '因为',
    '另外',
    '还有',
    '并且',
    '或者',
    '其实',
    '就是',
    '以及',
    '同时',
    '比如',
    '例如',
    '也就是说',
    '换句话说',
    '那么',
    '那我们',
)

_JOIN_LEADING_PUNCT = frozenset('，。！？!?、；;：:,.…')
_PUNCT_STRIP_RE = re.compile(r'[\W_]+', flags=re.UNICODE)
_SHORT_PERIOD_TO_COMMA_CHARS = 6


@dataclass(slots=True)
class TranscriptMergeConfig:
    """碎句合并阈值配置（单位：毫秒 / 字符）。"""

    max_gap_ms: int = 2500
    short_sentence_gap_ms: int = 1800
    tight_gap_ms: int = 1200
    short_utterance_chars: int = 12
    max_merged_chars: int = 160
    max_merged_duration_ms: int = 35000


def _strip_punct_len(text: str) -> int:
    """去除空白与标点后计算有效正文字数。"""
    return len(_PUNCT_STRIP_RE.sub('', text or ''))


def join_transcript_text(prev_content: str, next_content: str) -> str:
    """将相邻两段转写文本平滑拼为一句，尽量不凭空插入错误标点。"""
    prev = (prev_content or '').strip()
    nxt = (next_content or '').strip()
    if not prev:
        return nxt
    if not nxt:
        return prev

    # 上一句只是“嗯。”/“然后。”之类极短口头碎句时，句号改逗号更符合自然语义
    if prev.endswith('。') and _strip_punct_len(prev[:-1]) <= _SHORT_PERIOD_TO_COMMA_CHARS:
        prev = prev[:-1] if nxt[0] in _JOIN_LEADING_PUNCT else f'{prev[:-1]}，'

    if prev and nxt and prev[-1].isascii() and prev[-1].isalnum() and nxt[0].isascii() and nxt[0].isalnum():
        return f'{prev} {nxt}'
    return f'{prev}{nxt}'


def _can_merge_after_period(
    prev: str,
    nxt: str,
    gap_ms: int,
    cfg: TranscriptMergeConfig,
) -> bool:
    """判断句号结尾的上一句是否因短停顿/短句/承接词仍应与下一句合并。"""
    if gap_ms <= cfg.tight_gap_ms:
        return True
    if gap_ms > cfg.short_sentence_gap_ms:
        return False
    return (
        _strip_punct_len(prev) <= cfg.short_utterance_chars
        or _strip_punct_len(nxt) <= cfg.short_utterance_chars
        or nxt.startswith(_CONTINUATION_PREFIXES)
    )


def should_merge_transcript(  # noqa: PLR0913
    prev_speaker: str,
    prev_content: str,
    prev_start_ms: int,
    prev_end_ms: int,
    prev_source_type: str,
    next_speaker: str,
    next_content: str,
    next_start_ms: int,
    next_end_ms: int,
    next_source_type: str,
    *,
    wake_word: str = '',
    is_followup: bool = False,
    config: TranscriptMergeConfig | None = None,
) -> bool:
    """判断相邻两条最终转写片段是否应合并为同一条时间线发言。"""
    cfg = config or TranscriptMergeConfig()
    prev = (prev_content or '').strip()
    nxt = (next_content or '').strip()

    # 硬阻断条件
    blocked = (
        not prev
        or not nxt
        or prev_speaker != next_speaker
        or prev_source_type != next_source_type
        or is_followup
        or (bool(wake_word) and detect_wake_word(nxt, wake_word)[0])
    )
    if blocked:
        return False

    gap_ms = max(0, next_start_ms - prev_end_ms)
    merged_text = join_transcript_text(prev, nxt)
    merged_duration_ms = max(prev_end_ms, next_end_ms) - prev_start_ms
    if (
        gap_ms > cfg.max_gap_ms
        or len(merged_text) > cfg.max_merged_chars
        or merged_duration_ms > cfg.max_merged_duration_ms
    ):
        return False

    # 触发条件
    if prev[-1] not in _STRONG_END_PUNCT:
        return True
    if prev[-1] in _QUESTION_OR_EXCLAIM_END_PUNCT:
        return False
    if prev[-1] in _PERIOD_END_PUNCT:
        return _can_merge_after_period(prev, nxt, gap_ms, cfg)
    return True


def merge_transcript_chunks(
    chunks: list[TranscriptChunk],
    *,
    wake_word: str = '',
    config: TranscriptMergeConfig | None = None,
) -> list[TranscriptChunk]:
    """对已定稿片段序列按 should_merge_transcript 规则做平滑合并。"""
    merged: list[TranscriptChunk] = []
    for chunk in chunks:
        if merged:
            last = merged[-1]
            if should_merge_transcript(
                last.speaker_label,
                last.content,
                last.start_ms,
                last.end_ms,
                last.source_type,
                chunk.speaker_label,
                chunk.content,
                chunk.start_ms,
                chunk.end_ms,
                chunk.source_type,
                wake_word=wake_word,
                config=config,
            ):
                merged[-1] = TranscriptChunk(
                    speaker_label=last.speaker_label,
                    content=join_transcript_text(last.content, chunk.content),
                    start_ms=last.start_ms,
                    end_ms=max(last.end_ms, chunk.end_ms),
                    is_final=last.is_final and chunk.is_final,
                    confidence=max(last.confidence, chunk.confidence),
                    source_type=last.source_type,
                )
                continue
        merged.append(
            TranscriptChunk(
                speaker_label=chunk.speaker_label,
                content=(chunk.content or '').strip(),
                start_ms=chunk.start_ms,
                end_ms=chunk.end_ms,
                is_final=chunk.is_final,
                confidence=chunk.confidence,
                source_type=chunk.source_type,
            )
        )
    return merged
