"""回声过滤、分级语义打断与播报完成状态同步单元测试。"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import module_ai.session_manager as sm_mod  # noqa: E402
from module_ai.echo_guard import (  # noqa: E402
    compute_echo_similarity,
    evaluate_speaking_transcript,
    is_echo_transcript,
    is_interrupt_command,
)
from module_ai.providers.base import AIConfigBundle, BaseTTSProvider, TranscriptChunk, TTSChunk  # noqa: E402
from module_ai.session_manager import MeetingSession, MeetingSessionManager  # noqa: E402

_EXACT_ECHO_MIN_SCORE = 0.99
_NOISY_ECHO_MIN_SCORE = 0.65
_HUMAN_SPEECH_MAX_SCORE = 0.25


class _DummyTTSProvider(BaseTTSProvider):
    """快速产出单句音频切片，用于验证播报状态同步不抢跑。"""

    def __init__(self, duration_ms: int = 3000) -> None:
        self.duration_ms = duration_ms

    async def synthesize_stream(self, text_stream: AsyncIterator[str], turn_id: str) -> AsyncIterator[TTSChunk]:
        chunks = [piece async for piece in text_stream if piece]
        full = ''.join(chunks).strip()
        yield TTSChunk(
            turn_id=turn_id,
            seq=1,
            text=full,
            audio_base64='UklGRg==',
            audio_format='mp3',
            duration_ms=self.duration_ms,
            lip_sync_levels=[0.3, 0.7, 0.4],
            char_start=0,
            char_end=len(full),
            is_end=True,
        )


def test_echo_similarity_filters_full_partial_and_noisy_playback_echo() -> None:
    spoken = ['不好意思打断一下，刚才提到的15万预算已经超过预设的10万元红线，建议再确认一下。']

    # 1. 播报前半截回声
    is_echo, score = is_echo_transcript('不好意思打断一下，刚才提到的', spoken)
    assert is_echo is True and score >= _EXACT_ECHO_MIN_SCORE

    # 2. 播报尾音回声（带中文数字转换与轻度 ASR 错字）
    is_echo, score = is_echo_transcript('超过预设的十万元红线建议再确定一下', spoken)
    assert is_echo is True and score >= _NOISY_ECHO_MIN_SCORE

    # 3. 真实人类的新发言不应被误判为回声
    is_echo, score = is_echo_transcript('我们先看下周三上线的排期安排和负责人吧', spoken)
    assert is_echo is False and score < _HUMAN_SPEECH_MAX_SCORE


def test_interrupt_command_recognition() -> None:
    assert is_interrupt_command('小美停一下') is True
    assert is_interrupt_command('闭嘴') is True
    assert is_interrupt_command('别说了，先这样') is True
    assert is_interrupt_command('知道了') is True
    # 慢脑常用开场白不应误判为打断口令
    assert is_interrupt_command('不好意思打断一下') is False
    # 正常业务长句不应误判为打断口令
    assert is_interrupt_command('我们今天先讨论一下研发预算和上线排期风险') is False


def test_graded_semantic_barge_in_proactive_vs_fast_qa() -> None:
    proactive_script = ['提醒大家一下，刚才报的15万预算已经超过10万红线，建议核对一下。']

    # 慢脑提醒期间：自身回声 -> echo 拦截
    dec_echo = evaluate_speaking_transcript(
        '刚才报的十五万预算已经超过十万红线',
        is_final=True,
        is_proactive=True,
        wake_word='小美同学',
        spoken_texts=proactive_script,
    )
    assert dec_echo.action == 'echo'

    # 慢脑提醒期间：房间里普通会议讨论 -> 不打断慢脑，放行转写
    dec_discuss = evaluate_speaking_transcript(
        '等会儿我们还要跟运维确认服务器扩容方案',
        is_final=True,
        is_proactive=True,
        wake_word='小美同学',
        spoken_texts=proactive_script,
    )
    assert dec_discuss.action == 'pass_through'

    # 慢脑提醒期间：明确停播口令 -> command_stop 立即打断
    dec_cmd = evaluate_speaking_transcript(
        '小美停一下',
        is_final=False,
        is_proactive=True,
        wake_word='小美同学',
        spoken_texts=proactive_script,
    )
    assert dec_cmd.action == 'command_stop'

    # 小美快脑长回答期间：明显非回声连续新人声 -> human_barge_in 礼貌停播
    qa_script = ['根据刚才的会议讨论，目前一共有三项核心待办需要在本周五前完成。']
    dec_human = evaluate_speaking_transcript(
        '等等，我们先把合同付款节点定下来',
        is_final=True,
        is_proactive=False,
        wake_word='小美同学',
        spoken_texts=qa_script,
    )
    assert dec_human.action == 'human_barge_in'

    # 小美快脑回答期间：喊唤醒词提新问题 -> wake_new_query
    dec_wake = evaluate_speaking_transcript(
        '小美同学，帮我查下刚才谁负责压测',
        is_final=True,
        is_proactive=False,
        wake_word='小美同学',
        spoken_texts=qa_script,
    )
    assert dec_wake.action == 'wake_new_query'
    assert '压测' in dec_wake.extracted_question
    assert compute_echo_similarity('完全不相关的句子', qa_script) < _HUMAN_SPEECH_MAX_SCORE


@pytest.mark.asyncio
async def test_proactive_playback_waits_for_ended_ack_and_filters_echo(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证慢脑播报期间不抢跑切 FOLLOWUP，并持续过滤播报期与余音期回声。"""
    monkeypatch.setattr(sm_mod, '_PLAYBACK_TAIL_GUARD_SECONDS', 0.08)
    monkeypatch.setattr(sm_mod, '_ECHO_AFTERGLOW_SECONDS', 1.5)

    manager = MeetingSessionManager()
    session = MeetingSession(meeting_id=101, state='LISTENING')
    session.meeting_meta = {
        'meeting_id': 101,
        'title': '预算评审会',
        'wake_word': '小美同学',
        'interject_mode': '2',
    }
    session.ai_config = AIConfigBundle(followup_window=10)
    session.config_expires_at = time.perf_counter() + 300

    broadcasts: list[tuple[str, dict[str, Any]]] = []
    launched_queries: list[str] = []

    async def fake_broadcast(_s: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        broadcasts.append((msg_type, payload))

    async def fake_persist_transcript(*_args: Any, **_kwargs: Any) -> int:
        return 1

    async def fake_push_recent(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def fake_launch_fast(_s: MeetingSession, *, question: str, **_kwargs: Any) -> None:
        launched_queries.append(question)

    async def fake_mark_voice_confirmed(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(manager, '_broadcast', fake_broadcast)
    monkeypatch.setattr(manager, '_persist_transcript', fake_persist_transcript)
    monkeypatch.setattr(manager, '_push_recent_turn_redis', fake_push_recent)
    monkeypatch.setattr(manager, '_launch_fast_brain_query', fake_launch_fast)
    monkeypatch.setattr(sm_mod.SlowBrain, 'mark_voice_confirmed', fake_mark_voice_confirmed)
    monkeypatch.setattr(sm_mod.AIProviderFactory, 'get_tts', lambda _cfg: _DummyTTSProvider(duration_ms=4000))

    script = '不好意思打断一下，15万预算超过10万元红线了，建议再核对一下。'
    started = await manager._launch_proactive_voice(
        session,
        {'insightId': 9, 'title': '预算超红线', 'spokenScript': script, 'cooldownSeconds': 60},
    )
    assert started is True
    assert session.active_fast_task is not None
    await session.active_fast_task

    # 1. 推完 TTS 后仍必须保持 SPEAKING，不能抢跑成 FOLLOWUP
    assert session.state == 'SPEAKING'
    assert session.playback_is_proactive is True
    assert session.playback_turn_id.startswith('t_ins_')
    turn_id = session.playback_turn_id

    # 2. 播报期间录回小美自己的声音 -> 直接丢弃，不广播转写，不打断，不刷 last_speech_ts_ms
    prev_speech_ts = session.last_speech_ts_ms
    await manager._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 1',
            content='不好意思打断一下，十五万预算超过十万元红线了',
            start_ms=1000,
            end_ms=3000,
            is_final=True,
            source_type='realtime',
        ),
    )
    assert session.state == 'SPEAKING'
    assert session.last_speech_ts_ms == prev_speech_ts
    assert not any(t == 'TRANSCRIPT_UPDATE' for t, _ in broadcasts)
    assert launched_queries == []

    # 3. 播报期间参会人正常讨论 -> 保留会议转写，但不打断慢脑提醒
    await manager._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 2',
            content='我们下午还要同步一下后端发布窗口',
            start_ms=3100,
            end_ms=4500,
            is_final=True,
            source_type='realtime',
        ),
    )
    assert session.state == 'SPEAKING'
    assert any(t == 'TRANSCRIPT_UPDATE' and '后端发布窗口' in p['content'] for t, p in broadcasts)

    # 4. 前端上报播完 -> 经 0.08s 余音保护期后切入 FOLLOWUP
    await manager._handle_control(session, {'action': 'tts_playback_ended', 'turnId': turn_id})
    assert session.state == 'SPEAKING'  # 余音保护期内尚未切入 FOLLOWUP
    await asyncio.sleep(0.15)
    assert session.state == 'FOLLOWUP'

    # 5. 刚切入 FOLLOWUP 后 1.5s 内若收到延迟尾音回声 -> 依然过滤，不触发自言自语追问
    await manager._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 1',
            content='建议再核对一下',
            start_ms=4600,
            end_ms=5200,
            is_final=True,
            source_type='realtime',
        ),
    )
    assert launched_queries == []

    await manager._cancel_session_tasks(session)


@pytest.mark.asyncio
async def test_semantic_barge_in_stops_fast_qa_and_returns_to_listening(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证快脑播报中收到非回声新人声时，服务端下发 TTS_STOP 并退回安静旁听 LISTENING，不误追问。"""
    manager = MeetingSessionManager()
    session = MeetingSession(meeting_id=102, state='SPEAKING')
    session.meeting_meta = {'meeting_id': 102, 'wake_word': '小美同学'}
    session.playback_turn_id = 't_fast_001'
    session.playback_is_proactive = False
    session.playback_script = '目前有三个待办事项需要优先跟进，第一项是完成压测报告。'
    session.playback_started_at = time.perf_counter() - 1.2

    broadcasts: list[tuple[str, dict[str, Any]]] = []
    launched_queries: list[str] = []

    async def fake_broadcast(_s: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        broadcasts.append((msg_type, payload))

    async def fake_persist_transcript(*_args: Any, **_kwargs: Any) -> int:
        return 2

    async def fake_push_recent(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def fake_launch_fast(_s: MeetingSession, *, question: str, **_kwargs: Any) -> None:
        launched_queries.append(question)

    monkeypatch.setattr(manager, '_broadcast', fake_broadcast)
    monkeypatch.setattr(manager, '_persist_transcript', fake_persist_transcript)
    monkeypatch.setattr(manager, '_push_recent_turn_redis', fake_push_recent)
    monkeypatch.setattr(manager, '_launch_fast_brain_query', fake_launch_fast)

    await manager._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='张三',
            content='等一下我们先把客户合同的交付日期确认好',
            start_ms=5000,
            end_ms=7000,
            is_final=True,
            source_type='realtime',
        ),
    )

    assert session.state == 'LISTENING'
    assert any(t == 'TTS_STOP' and p.get('turnId') == 't_fast_001' for t, p in broadcasts)
    assert any(t == 'TRANSCRIPT_UPDATE' and '客户合同' in p['content'] for t, p in broadcasts)
    assert launched_queries == []

    await manager._cancel_session_tasks(session)
