"""
语音播报回声过滤与分级语义打断守卫（Echo Guard & Semantic Barge-in）。

用于笔记本外放 + 自带麦等易回声场景，作为前端 WebRTC AEC 之后的第二道服务端防线：
1. 在小美 / 慢脑播报期间及播完后的短余音窗口内，过滤掉与播报台词高度重合的 ASR 回声，
   避免回声写入会议逐字稿、触发慢脑误检或触发 FOLLOWUP 自言自语；
2. 停用纯音量误触打断后，基于 ASR 语义做分级打断：
   - 慢脑主动提醒（短播报）：仅响应明确停顿口令或唤醒词新提问，不被普通会议讨论打断；
   - 小美快脑问答（长播报）：响应停顿口令、唤醒词新提问，以及明显非回声的连续新人声。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from module_ai.prompts import detect_wake_word

BargeInAction = Literal['echo', 'command_stop', 'wake_new_query', 'human_barge_in', 'pass_through']

_PUNCT_SPACE_RE = re.compile(r'[\s,，。！!？?、:：;；~～\-—·\.…\(\)（）\[\]【】"\'“”‘’]+')
_CHINESE_DIGIT_MAP = str.maketrans('零一二三四五六七八九', '0123456789')

# 明确打断/停止播报口令（故意避开慢脑开场白常用的“打断一下”“提醒大家”）
INTERRUPT_COMMAND_PHRASES: tuple[str, ...] = (
    '停一下',
    '先停一下',
    '停下',
    '暂停',
    '别说了',
    '先别说了',
    '不要说了',
    '不用说了',
    '闭嘴',
    '安静',
    '安静一下',
    '停止播报',
    '别播了',
    '退下吧',
    '退下',
    '没事了',
    '没问题了',
    '好了',
    '可以了',
    '先这样',
    '我知道了',
    '知道了',
    '不用了',
    '谢谢小美',
    '好的谢谢',
)

_SHORT_COMMAND_MAX_LEN = 14
_HUMAN_BARGE_IN_MIN_FINAL_CHARS = 5
_HUMAN_BARGE_IN_MIN_INTERIM_CHARS = 7
_HUMAN_BARGE_IN_MAX_ECHO_RATIO = 0.25
_MIN_SUBSTRING_ECHO_CHARS = 2
_MIN_REVERSE_SUBSTRING_CHARS = 4
_SHORT_ECHO_MAX_CHARS = 3
_MEDIUM_ECHO_MAX_CHARS = 6
_SHORT_ECHO_THRESHOLD = 0.72
_MEDIUM_ECHO_THRESHOLD = 0.60
_LONG_ECHO_THRESHOLD = 0.52


@dataclass(frozen=True, slots=True)
class SpeakingTranscriptDecision:
    """播报态（或播报余音窗）下对单条 ASR 文本的判定结果。"""

    action: BargeInAction
    echo_score: float = 0.0
    extracted_question: str = ''


def normalize_for_echo(text: str) -> str:
    """移除标点空白、小写化并统一中文数字，便于回声相似度比对。"""
    cleaned = _PUNCT_SPACE_RE.sub('', (text or '').strip()).lower()
    return cleaned.translate(_CHINESE_DIGIT_MAP)


def compute_echo_similarity(asr_text: str, spoken_texts: list[str] | tuple[str, ...]) -> float:
    """
    计算 ASR 文本与当前/近期小美播报台词的最高回声重合度（0.0 ~ 1.0）。

    针对外放回声的典型特征（片段截断、尾音残留、少量 ASR 同音错字）综合评估：
    - 精确子串命中返回 1.0；
    - 否则按 SequenceMatcher 保序匹配块总长除以 ASR 文本长度，衡量“ASR 这句话有多大比例来自小美台词”。
    """
    norm_asr = normalize_for_echo(asr_text)
    if not norm_asr:
        return 0.0

    asr_len = len(norm_asr)
    best_score = 0.0

    for raw_spoken in spoken_texts:
        norm_spoken = normalize_for_echo(raw_spoken)
        if not norm_spoken:
            continue

        # 1. ASR 结果是小美台词的连续子串（常见于播报中途片段或尾音）
        if asr_len >= _MIN_SUBSTRING_ECHO_CHARS and norm_asr in norm_spoken:
            return 1.0

        # 2. 小美整句台词被完整包在 ASR 结果里（常见于台词前后夹带了杂音或语气词）
        if len(norm_spoken) >= _MIN_REVERSE_SUBSTRING_CHARS and norm_spoken in norm_asr:
            coverage = len(norm_spoken) / asr_len
            best_score = max(best_score, coverage)
            continue

        # 3. 容忍少量 ASR 错别字/漏字的保序字符覆盖率
        matcher = SequenceMatcher(None, norm_asr, norm_spoken, autojunk=False)
        matched_chars = sum(block.size for block in matcher.get_matching_blocks())
        score = matched_chars / asr_len
        best_score = max(best_score, score)

    return min(1.0, best_score)


def is_echo_transcript(asr_text: str, spoken_texts: list[str] | tuple[str, ...]) -> tuple[bool, float]:
    """
    判断 ASR 文本是否为小美自身外放导致的回声。

    :return: (是否判定为回声, 最高重合度)
    """
    norm_asr = normalize_for_echo(asr_text)
    if not norm_asr:
        return False, 0.0

    score = compute_echo_similarity(norm_asr, spoken_texts)
    asr_len = len(norm_asr)

    if asr_len == 1:
        # 单字极易偶然命中任意汉字，仅在单字完全出现在台词且属于常见零碎尾音时才忽略，
        # 这里保守要求不以单字误杀，交给后续长文本规则，除非是极短停顿残字。
        return False, score
    if asr_len <= _SHORT_ECHO_MAX_CHARS:
        return score >= _SHORT_ECHO_THRESHOLD, score
    if asr_len <= _MEDIUM_ECHO_MAX_CHARS:
        return score >= _MEDIUM_ECHO_THRESHOLD, score
    return score >= _LONG_ECHO_THRESHOLD, score


def is_interrupt_command(text: str, wake_word: str = '小美同学') -> bool:
    """判断文本是否为明确的停止/闭嘴打断口令（如“小美停一下”“闭嘴”“别说了”“知道了”）。"""
    raw = (text or '').strip()
    if not raw:
        return False

    woke, extracted = detect_wake_word(raw, wake_word)
    target = extracted if woke and extracted else raw
    norm = normalize_for_echo(target)
    if not norm:
        return False

    if len(norm) > _SHORT_COMMAND_MAX_LEN:
        return False

    for phrase in INTERRUPT_COMMAND_PHRASES:
        norm_phrase = normalize_for_echo(phrase)
        if not norm_phrase:
            continue
        if norm == norm_phrase or norm_phrase in norm:
            return True
    return False


def evaluate_speaking_transcript(
    asr_text: str,
    *,
    is_final: bool,
    is_proactive: bool,
    wake_word: str,
    spoken_texts: list[str] | tuple[str, ...],
) -> SpeakingTranscriptDecision:
    """
    在 `SPEAKING` 播报态下评估单条实时 ASR 文本的动作。

    判定优先级：
    1. 回声检测（最先执行，防止小美台词自身触发误打断或污染字幕）；
    2. 明确停顿口令（慢脑提醒与小美问答均可立刻停播）；
    3. 唤醒词 + 新问题（定稿时立刻打断并切入新问答；仅喊唤醒词也先停播待命）；
    4. 小美快脑长回答期间的明显非回声新人声（礼貌停播退回 LISTENING，且保留会议转写）；
    5. 其他情况放行转写、不打断当前播报（保护慢脑提醒完整说完）。
    """
    is_echo, echo_score = is_echo_transcript(asr_text, spoken_texts)
    if is_echo:
        return SpeakingTranscriptDecision(action='echo', echo_score=echo_score)

    if is_interrupt_command(asr_text, wake_word=wake_word):
        return SpeakingTranscriptDecision(action='command_stop', echo_score=echo_score)

    woke, extracted_question = detect_wake_word(asr_text, wake_word)
    if woke:
        if is_final:
            if extracted_question and not is_interrupt_command(extracted_question, wake_word=wake_word):
                return SpeakingTranscriptDecision(
                    action='wake_new_query',
                    echo_score=echo_score,
                    extracted_question=extracted_question,
                )
            return SpeakingTranscriptDecision(action='command_stop', echo_score=echo_score)
        # 临时字幕里已出现唤醒词，先不打断以免半截问题不完整，等待定稿或口令
        return SpeakingTranscriptDecision(action='pass_through', echo_score=echo_score)

    # 慢脑主动提醒很短（<=55字），不因普通旁听讨论打断，但保留会议转写
    if is_proactive:
        return SpeakingTranscriptDecision(action='pass_through', echo_score=echo_score)

    # 小美快脑问答：出现明显非回声的连续新人声 -> 礼貌停播退回安静旁听
    norm_asr = normalize_for_echo(asr_text)
    min_chars = _HUMAN_BARGE_IN_MIN_FINAL_CHARS if is_final else _HUMAN_BARGE_IN_MIN_INTERIM_CHARS
    if len(norm_asr) >= min_chars and echo_score < _HUMAN_BARGE_IN_MAX_ECHO_RATIO:
        return SpeakingTranscriptDecision(action='human_barge_in', echo_score=echo_score)

    return SpeakingTranscriptDecision(action='pass_through', echo_score=echo_score)
