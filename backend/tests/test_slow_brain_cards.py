"""挑错卡先行，语音等待期间的反馈和快问答优先。"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import MetaData, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base, DataSourceRegistry
from module_ai import session_manager as sm
from module_ai.providers.base import AIConfigBundle, BaseLLMProvider
from module_ai.session_manager import ActiveTurn, MeetingSession, MeetingSessionManager
from module_ai.slow_brain import SlowBrain
from module_meeting.entity.do.meeting_do import MtInsight, MtMeeting

if TYPE_CHECKING:
    from fastapi import WebSocket

pytestmark = pytest.mark.asyncio
_MEETING_ID = 21


@pytest_asyncio.fixture
async def card_db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtInsight):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def test_session(*, log_sql: bool) -> AsyncSession:
        return sessions()

    monkeypatch.setattr(DataSourceRegistry, 'session', test_session)
    async with sessions() as db:
        db.add(MtMeeting(meeting_id=_MEETING_ID, title='提醒确认'))
        await db.commit()
    try:
        yield sessions
    finally:
        await engine.dispose()


def _inspection(*severities: int, mode: str = '2', cooldown: bool = False) -> dict[str, Any]:
    redis = AsyncMock()
    redis.get.return_value = None
    redis.lrange.return_value = ['{"content":"本周评审"}']
    redis.exists.return_value = cooldown
    llm = AsyncMock(spec=BaseLLMProvider)
    llm.chat_json.return_value = {
        'insights': [{'title': f'问题 {level} 分', 'severity': level, 'content': '请核对'} for level in severities]
    }
    return {
        'meeting_id': _MEETING_ID,
        'meeting_meta': {'interject_mode': mode},
        'cfg': AIConfigBundle(),
        'llm_provider': llm,
        'redis': redis,
        'emit': AsyncMock(),
        'get_state': lambda: 'LISTENING',
        'get_last_speech_ts_ms': lambda: 0,
    }


async def _notify_types(sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessions() as db:
        return list(await db.scalars(select(MtInsight.notify_type).order_by(MtInsight.insight_id)))


async def test_all_cards_arrive_before_one_voice_wait(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = _inspection(5, 8, 8, 10)
    emit = args['emit']

    async def check_cards(**kwargs: object) -> bool:
        assert await _notify_types(card_db) == ['1', '1']
        assert [event.args[0] for event in emit.await_args_list] == ['PROACTIVE_INSIGHT', 'PROACTIVE_INSIGHT']
        assert (kwargs['min_gap_ms'], kwargs['max_wait_sec']) == (1500, 4.0)
        return True

    gap = AsyncMock(side_effect=check_cards)
    monkeypatch.setattr(SlowBrain, '_wait_for_breathing_gap', gap)
    outcome = await SlowBrain.inspect(**args)

    gap.assert_awaited_once()
    assert await _notify_types(card_db) == ['1', '2']
    # 新建卡片必须拿到真实主键，语音升级与前端采纳都依赖它
    assert all(item['insightId'] > 0 for item in outcome['insights'])
    assert outcome['voice_interject'] == outcome['insights'][1]
    assert [event.args[1]['notifyType'] for event in emit.await_args_list] == ['1', '1', '2']
    assert emit.await_args.args == (
        'INSIGHT_VOICE_CONFIRMED',
        {'insightId': outcome['voice_interject']['insightId'], 'notifyType': '2'},
    )
    args['redis'].set.assert_awaited_once_with(f'meeting:{_MEETING_ID}:cooldown', '1', ex=180)


@pytest.mark.parametrize(
    ('mode', 'severity', 'cooldown', 'expected'),
    [('0', 10, False, '0'), ('1', 10, False, '1'), ('2', 7, False, '1'), ('2', 9, True, '1'), ('2', 10, True, '2')],
)
async def test_voice_threshold_and_cooldown(
    card_db: async_sessionmaker[AsyncSession], mode: str, severity: int, cooldown: bool, expected: str
) -> None:
    args = _inspection(severity, mode=mode, cooldown=cooldown)
    outcome = await SlowBrain.inspect(**args)
    assert await _notify_types(card_db) == [expected]
    assert (outcome['voice_interject'] is not None) == (expected == '2')


@pytest.mark.parametrize('change', ['ignore', 'accept', 'timeout', 'mode', 'question'])
async def test_no_voice_when_gap_expires_or_card_no_longer_needs_voice(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    args = _inspection(9)

    async def change_while_waiting(**_kwargs: object) -> bool:
        if change in {'ignore', 'accept'}:
            async with card_db() as db:
                await db.execute(update(MtInsight).values(user_feedback='2' if change == 'ignore' else '1'))
                await db.commit()
        elif change == 'mode':
            args['meeting_meta']['interject_mode'] = '1'
        elif change == 'question':
            state['value'] = 'THINKING'
        return change != 'timeout'

    state = {'value': 'LISTENING'}
    args['get_state'] = lambda: state['value']
    monkeypatch.setattr(SlowBrain, '_wait_for_breathing_gap', change_while_waiting)
    outcome = await SlowBrain.inspect(**args)
    assert outcome['voice_interject'] is None
    assert await _notify_types(card_db) == ['1']
    args['emit'].assert_awaited_once()
    args['redis'].set.assert_not_awaited()


async def test_gap_rechecks_local_speech_after_redis_read() -> None:
    speech = {'last_ms': 0}
    redis = AsyncMock()

    async def on_read(_key: str) -> None:
        speech['last_ms'] = int(time.time() * 1000)

    redis.get.side_effect = on_read
    assert not await SlowBrain._wait_for_breathing_gap(
        meeting_id=_MEETING_ID,
        meeting_meta={'interject_mode': '2'},
        redis=redis,
        get_state=lambda: 'LISTENING',
        get_last_speech_ts_ms=lambda: speech['last_ms'],
        max_wait_sec=0.0,
    )


# ----------------------------------------------------------------------
# 延迟语音确认的真实调度回归：巡检不被语音等待占用、占用与结束不误标
# ----------------------------------------------------------------------

# 第二次手动巡检的模型调用次数、取代旧候选的高危分数
_SECOND_RUN_CALLS = 2
_HIGH_SEVERITY = 10


async def _wait_until(cond: Callable[[], bool], *, max_wait: float = 2.0, interval: float = 0.01) -> bool:
    """轮询等待条件成立，避免依赖固定 sleeps 造成抖动。"""
    deadline = time.perf_counter() + max_wait
    while time.perf_counter() < deadline:
        if cond():
            return True
        await asyncio.sleep(interval)
    return cond()


def _live_session() -> MeetingSession:
    session = MeetingSession(meeting_id=_MEETING_ID)
    session.websockets.add(cast('WebSocket', object()))  # 巡检循环只判断集合非空
    session.redis = _FakeRedis()  # 提供最近逐字稿读取，避免巡检因无上下文提前返回
    return session


class _FakeRedis:
    """最小异步 Redis 替身：只覆盖巡检与待播语音用到的读写字段。"""

    async def lrange(self, _key: str, _start: int, _end: int) -> list[str]:
        return ['{"content":"本周评审"}']

    async def get(self, _key: str) -> None:
        return None

    async def exists(self, _key: str) -> bool:
        return False

    async def set(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _patch_deferred_voice_env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    severities: list[int],
    gate: asyncio.Event | None,
) -> dict[str, Any]:
    """装配延迟语音调度环境：短巡检窗口、mock 配置、按序出分的慢脑与可阻塞的喘气间隙。"""
    monkeypatch.setattr(sm, '_SLOW_QUIET_SECONDS', 0.05)
    monkeypatch.setattr(sm, '_SLOW_MAX_WAIT_SECONDS', 0.4)

    async def fake_load_config(db: AsyncSession) -> AIConfigBundle:
        return AIConfigBundle()

    monkeypatch.setattr(sm.AIProviderFactory, 'load_config', staticmethod(fake_load_config))

    calls = {'n': 0}

    class _CountingLLM(BaseLLMProvider):
        async def chat_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> dict[str, Any]:
            level = severities[min(calls['n'], len(severities) - 1)]
            calls['n'] += 1
            return {'insights': [{'title': f'高危问题 {calls["n"]}', 'severity': level, 'content': '请核对'}]}

        async def chat_stream(self, system_prompt: str, user_prompt: str, temperature: float = 0.4) -> Any:
            yield '好的'

    monkeypatch.setattr(
        sm.AIProviderFactory, 'get_llm', staticmethod(lambda cfg, role='fast', *, realtime=False: _CountingLLM())
    )

    async def gated_gap(**_kwargs: Any) -> bool:
        if gate is not None:
            await gate.wait()
        return True

    monkeypatch.setattr(SlowBrain, '_wait_for_breathing_gap', gated_gap)
    return calls


async def _record_broadcasts(monkeypatch: pytest.MonkeyPatch, mgr: MeetingSessionManager) -> list[tuple[str, dict[str, Any]]]:
    broadcasts: list[tuple[str, dict[str, Any]]] = []

    async def fake_broadcast(session_arg: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        broadcasts.append((msg_type, payload))

    monkeypatch.setattr(mgr, '_broadcast', fake_broadcast)
    return broadcasts


async def test_second_manual_inspection_runs_while_voice_wait_blocked(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """语音等待被阻塞时，第二次手动巡检仍能运行；放行后仅最高分候选确认插话。"""
    gate = asyncio.Event()
    # 第二轮给 5 分（<6 丢弃），只验证巡检能跑，不产生第二张卡干扰断言
    calls = _patch_deferred_voice_env(monkeypatch, severities=[9, 5], gate=gate)
    mgr = sm.MeetingSessionManager()
    session = _live_session()
    broadcasts = await _record_broadcasts(monkeypatch, mgr)
    loop_task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(lambda: any(t == 'PROACTIVE_INSIGHT' for t, _ in broadcasts)), '首轮卡片应先下发'
        assert session.pending_voice_task is not None and not session.pending_voice_task.done()

        # 关键回归：上一轮语音还在等喘气间隙，手动巡检必须能立即开始
        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(lambda: calls['n'] == _SECOND_RUN_CALLS), '语音阻塞时第二次手动巡检仍应运行'
        assert session.pending_voice_task is not None and not session.pending_voice_task.done()

        gate.set()
        assert await _wait_until(lambda: any(t == 'INSIGHT_VOICE_CONFIRMED' for t, _ in broadcasts)), '放行后应确认插话'
        assert await _notify_types(card_db) == ['2']
    finally:
        loop_task.cancel()
        await asyncio.gather(loop_task, return_exceptions=True)
        if session.pending_voice_task is not None:
            session.pending_voice_task.cancel()
            await asyncio.gather(session.pending_voice_task, return_exceptions=True)
        if session.active_fast_task is not None:
            session.active_fast_task.cancel()
            await asyncio.gather(session.active_fast_task, return_exceptions=True)
        await mgr._cancel_followup_timer(session)


async def test_fast_query_occupancy_skips_voice_without_mislabel(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """快问答占用时待播语音让路：不播报、不广播确认、卡片不误标为语音态。"""
    _patch_deferred_voice_env(monkeypatch, severities=[9], gate=None)
    mgr = sm.MeetingSessionManager()
    session = _live_session()
    broadcasts = await _record_broadcasts(monkeypatch, mgr)

    async def _busy() -> None:
        await asyncio.sleep(5)

    session.active_fast_task = asyncio.create_task(_busy())
    loop_task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(lambda: any(t == 'PROACTIVE_INSIGHT' for t, _ in broadcasts)), '卡片应先下发'
        assert await _wait_until(lambda: session.pending_voice_task is None), '待播任务应已结束'
        assert not any(t == 'INSIGHT_VOICE_CONFIRMED' for t, _ in broadcasts), '占用时不得广播语音确认'
        assert not any(t == 'TTS_AUDIO' for t, _ in broadcasts), '占用时不得播报语音'
        assert await _notify_types(card_db) == ['1'], '占用时卡片不得误标为语音态'
    finally:
        loop_task.cancel()
        await asyncio.gather(loop_task, return_exceptions=True)
        session.active_fast_task.cancel()
        await asyncio.gather(session.active_fast_task, return_exceptions=True)
        await mgr._cancel_followup_timer(session)


async def test_session_end_cancels_pending_voice_without_play(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """会话结束：待播语音任务被取消，不播报、不广播确认、卡片不误标。"""
    gate = asyncio.Event()
    _patch_deferred_voice_env(monkeypatch, severities=[9], gate=gate)
    mgr = sm.MeetingSessionManager()
    session = _live_session()
    broadcasts = await _record_broadcasts(monkeypatch, mgr)
    loop_task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(lambda: any(t == 'PROACTIVE_INSIGHT' for t, _ in broadcasts)), '卡片应先下发'
        assert session.pending_voice_task is not None and not session.pending_voice_task.done()

        mgr._sessions[session.meeting_id] = session
        await mgr.stop_meeting(session.meeting_id, redis=None)
        assert session.pending_voice_task is None, '会话清理应复位待播任务'
        assert not any(t == 'INSIGHT_VOICE_CONFIRMED' for t, _ in broadcasts), '结束后不得广播语音确认'
        assert not any(t == 'TTS_AUDIO' for t, _ in broadcasts), '结束后不得播报语音'
        assert await _notify_types(card_db) == ['1'], '结束后卡片不得误标为语音态'
    finally:
        if not loop_task.done():
            loop_task.cancel()
        await asyncio.gather(loop_task, return_exceptions=True)
        await mgr._cancel_followup_timer(session)


async def test_higher_risk_candidate_replaces_pending_voice(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """较新高危候选取代旧待播候选：旧任务取消，只有最高分升级为语音态。"""
    gate = asyncio.Event()
    _patch_deferred_voice_env(monkeypatch, severities=[8, 10], gate=gate)
    mgr = sm.MeetingSessionManager()
    session = _live_session()
    broadcasts = await _record_broadcasts(monkeypatch, mgr)
    loop_task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(lambda: any(t == 'PROACTIVE_INSIGHT' for t, _ in broadcasts)), '首轮卡片应先下发'
        old_task = session.pending_voice_task
        assert old_task is not None

        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(old_task.done), '较新高危应取消旧待播任务'
        assert old_task.cancelled()
        assert session.pending_voice_severity == _HIGH_SEVERITY
        assert session.pending_voice_task is not old_task

        gate.set()
        assert await _wait_until(lambda: any(t == 'INSIGHT_VOICE_CONFIRMED' for t, _ in broadcasts)), '放行后应确认插话'
        # 旧候选保持弹窗态，只有最高分新候选升级为语音态
        assert await _notify_types(card_db) == ['1', '2']
    finally:
        loop_task.cancel()
        await asyncio.gather(loop_task, return_exceptions=True)
        if session.pending_voice_task is not None:
            session.pending_voice_task.cancel()
            await asyncio.gather(session.pending_voice_task, return_exceptions=True)
        await mgr._cancel_followup_timer(session)


async def test_fast_query_during_mark_rolls_back_voice(
    card_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """落库升级期间新到快问答：不覆盖用户轮次、不播报、不写冷却、不广播确认，卡片降回弹窗态。"""
    _patch_deferred_voice_env(monkeypatch, severities=[9], gate=None)
    mgr = sm.MeetingSessionManager()
    session = _live_session()
    broadcasts = await _record_broadcasts(monkeypatch, mgr)
    redis = session.redis
    assert isinstance(redis, _FakeRedis)
    cooldown_writes: list[tuple[Any, ...]] = []

    async def record_set(*args: Any, **kwargs: Any) -> None:
        cooldown_writes.append(args)
        await redis.set(*args, **kwargs)

    monkeypatch.setattr(redis, 'set', record_set)

    async with card_db() as db:
        card = MtInsight(
            meeting_id=_MEETING_ID,
            category='logic_conflict',
            severity=9,
            title='排期冲突',
            content='请核对',
            spoken_script='提醒大家核对排期',
            trigger_quote='原话',
            notify_type='1',
            user_feedback='0',
        )
        db.add(card)
        await db.commit()
        insight_id = card.insight_id
    assert insight_id > 0

    fast_turn = ActiveTurn(turn_id='t_fast', question='本周排期', asker='张三', input_type='voice', start_ts=0.0)

    async def _busy() -> None:
        await asyncio.sleep(5)

    real_mark = SlowBrain.mark_voice_confirmed

    async def mark_with_fast_query(meeting_id: int, card_id: int) -> bool:
        # 真实 SQLite 落库进行中：快问答抢先进场，会话转入 THINKING 并占用快对话任务
        session.state = 'THINKING'
        session.active_turn = fast_turn
        session.last_turn = fast_turn
        session.active_fast_task = asyncio.create_task(_busy())
        return await real_mark(meeting_id, card_id)

    monkeypatch.setattr(SlowBrain, 'mark_voice_confirmed', mark_with_fast_query)
    insight = {'insightId': insight_id, 'title': '排期冲突', 'spokenScript': '提醒大家核对排期', 'cooldownSeconds': 180}
    try:
        assert not await mgr._launch_proactive_voice(session, insight), '落库期间被抢时应让路'
        assert session.active_turn is fast_turn, '不得覆盖用户快问答轮次'
        assert session.last_turn is fast_turn, '不得改写用户最近轮次'
        assert not any(t == 'INSIGHT_VOICE_CONFIRMED' for t, _ in broadcasts), '让路时不得广播语音确认'
        assert not any(t == 'TTS_AUDIO' for t, _ in broadcasts), '让路时不得播报语音'
        assert cooldown_writes == [], '让路时不得写冷却锁'
        assert await _notify_types(card_db) == ['1'], '让路后本卡片应降回弹窗态'
    finally:
        if session.active_fast_task is not None:
            session.active_fast_task.cancel()
            await asyncio.gather(session.active_fast_task, return_exceptions=True)
        await mgr._cancel_followup_timer(session)
