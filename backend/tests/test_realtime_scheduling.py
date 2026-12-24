"""
实时巡检调度与快问答聚焦测试。

真实运行 `MeetingSession` 调度函数与 `MeetingSessionManager` 协程，
用短等待时间验证 2 秒合并、8 秒上限、强制巡检、取消清理、QA_STARTED
时序、配置缓存与 QA 落库；全部走内存库与显式 mock，不访问公网、
不依赖真实数据库、Redis 或环境配置。
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING, Any, cast

import pytest
import pytest_asyncio
from sqlalchemy import MetaData, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base, DataSourceRegistry
from module_ai import fast_brain as fb
from module_ai import session_manager as sm
from module_ai.fast_brain import ActiveTurn, FastBrain
from module_ai.providers.base import AIConfigBundle, BaseLLMProvider, BaseTTSProvider, TranscriptChunk, TTSChunk
from module_ai.session_manager import MeetingSession, MeetingSessionManager
from module_meeting.entity.do.meeting_do import MtMeeting, MtQaLog, MtTranscript

if TYPE_CHECKING:
    from fastapi import WebSocket

pytestmark = pytest.mark.asyncio

# 测试会议 ID，与内存库预置记录一致
_MEETING_ID = 77
# 期望的触发/加载次数，避免断言里出现魔法数
_TWO_RUNS = 2
# 三路上下文读取条数
_THREE_WAYS = 3
# 并发会合测试中三路上下文各自的读取耗时（秒）
_CONTEXT_READ_SECONDS = 0.06
# 并发会合测试的预处理起点提前量（毫秒），首字计时下限
_PREPROCESS_MS = 300


@pytest_asyncio.fixture
async def sched_db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """仅建会议、逐字稿与问答记录三张表的内存库，供真实落库路径使用。"""
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtTranscript, MtQaLog):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def detached_session(*, log_sql: bool = False) -> AsyncSession:
        return sessions()

    monkeypatch.setattr(DataSourceRegistry, 'session', detached_session)
    async with sessions() as db:
        db.add(MtMeeting(meeting_id=_MEETING_ID, title='调度测试会议', wake_word='小美同学', status='1'))
        await db.commit()
    try:
        yield sessions
    finally:
        await engine.dispose()


async def _wait_until(cond: Callable[[], bool], *, max_wait: float = 2.0, interval: float = 0.01) -> bool:
    """轮询等待条件成立，避免依赖固定 sleeps 造成抖动。"""
    deadline = time.perf_counter() + max_wait
    while time.perf_counter() < deadline:
        if cond():
            return True
        await asyncio.sleep(interval)
    return cond()


def _session(meeting_id: int = 77) -> MeetingSession:
    session = MeetingSession(meeting_id=meeting_id)
    session.websockets.add(cast('WebSocket', object()))  # 巡检循环只判断集合非空
    return session


# ----------------------------------------------------------------------
# 一、巡检等待窗口纯计算：2 秒合并、8 秒上限、手动立即
# ----------------------------------------------------------------------


async def test_single_final_waits_two_second_quiet_window() -> None:
    """单句定稿后等 2 秒合并发言，静默满 2 秒即到期。"""
    session = _session()
    session.queue_inspection(final_at=100.0)
    assert session.inspection_delay(100.0) == pytest.approx(sm._SLOW_QUIET_SECONDS)
    assert session.inspection_delay(100.0 + sm._SLOW_QUIET_SECONDS - 0.05) > 0
    assert session.inspection_delay(100.0 + sm._SLOW_QUIET_SECONDS) == 0.0


async def test_continuous_speech_is_capped_at_eight_seconds() -> None:
    """持续发言时首句起最迟 8 秒触发，临时字幕延后也被上限兜住。"""
    session = _session()
    session.queue_inspection(final_at=100.0)
    # 连续定稿不断推后静默窗口，但总等待不得超过 8 秒上限
    session.slow_last_speech_at = 106.0
    session.queue_inspection(final_at=106.5)
    assert session.inspection_delay(107.0) == pytest.approx(sm._SLOW_MAX_WAIT_SECONDS - 7.0)
    # 临时字幕再延后也不突破 8 秒上限
    session.slow_last_speech_at = 107.9
    assert session.inspection_delay(107.95) == pytest.approx(0.05)
    assert session.inspection_delay(100.0 + sm._SLOW_MAX_WAIT_SECONDS) == 0.0


async def test_config_interval_between_five_and_eight_tightens_cap() -> None:
    """配置 5~8 秒仍可用：巡检上限取配置值且不超过 8 秒。"""
    session = _session()
    session.ai_config = AIConfigBundle(slow_brain_interval=5)
    session.queue_inspection(final_at=100.0)
    assert session.inspection_delay(100.0) == pytest.approx(2.0)
    session.slow_last_speech_at = 104.0
    assert session.inspection_delay(104.5) == pytest.approx(0.5)  # 100+5 上限
    session2 = _session()
    session2.ai_config = AIConfigBundle(slow_brain_interval=8)
    session2.queue_inspection(final_at=0.0)
    session2.slow_last_speech_at = 7.5
    assert session2.inspection_delay(7.9) > 0  # 8 秒上限前仍有等待
    assert session2.inspection_delay(8.0) == 0.0


async def test_forced_inspection_is_immediate() -> None:
    """手动立即巡检：强制标记后等待时间为 0。"""
    session = _session()
    session.queue_inspection(force=True, final_at=50.0)
    assert session.slow_forced is True
    assert session.inspection_delay(50.0) == 0.0
    session.reset_inspection()
    assert session.slow_first_pending_at is None
    assert session.new_final_turns_since_slow == 0
    assert session.slow_forced is False


# ----------------------------------------------------------------------
# 二、真实巡检循环：短窗口驱动 _slow_brain_loop
# ----------------------------------------------------------------------


def _patch_short_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sm, '_SLOW_QUIET_SECONDS', 0.05)
    monkeypatch.setattr(sm, '_SLOW_MAX_WAIT_SECONDS', 0.4)


async def test_loop_fires_after_quiet_and_never_runs_concurrently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """巡检协程真实运行：静默后触发，推理期间新发言排队且不并发。"""
    _patch_short_windows(monkeypatch)
    mgr = MeetingSessionManager()
    session = _session()
    runs: list[float] = []
    concurrent = {'now': 0, 'max': 0}
    gate = asyncio.Event()

    async def fake_run(session_arg: MeetingSession, *, queued_at: float) -> None:
        runs.append(time.perf_counter())
        concurrent['now'] += 1
        concurrent['max'] = max(concurrent['max'], concurrent['now'])
        try:
            await gate.wait()
        finally:
            concurrent['now'] -= 1

    monkeypatch.setattr(mgr, '_run_slow_brain_once', fake_run)
    task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        session.queue_inspection(final_at=time.perf_counter())
        assert await _wait_until(lambda: len(runs) == 1), '静默窗口后应触发一次巡检'
        # 推理期间的新发言不丢失，排队为下一批
        session.queue_inspection(final_at=time.perf_counter())
        gate.set()
        assert await _wait_until(lambda: len(runs) == _TWO_RUNS), '推理期间的发言应在本轮结束后触发下一批'
        assert concurrent['max'] == 1, '同场巡检不得并发'
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_loop_waits_for_speech_and_transient_subtitles_extend(
    sched_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """无发言不巡检；临时字幕只延长等待，不能单独启动模型。"""
    _patch_short_windows(monkeypatch)
    mgr = MeetingSessionManager()
    session = _session()
    broadcasts: list[tuple[str, dict[str, Any]]] = []

    async def fake_broadcast(session_arg: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        broadcasts.append((msg_type, payload))

    monkeypatch.setattr(mgr, '_broadcast', fake_broadcast)
    runs: list[float] = []

    async def fake_run(session_arg: MeetingSession, *, queued_at: float) -> None:
        runs.append(time.perf_counter())

    monkeypatch.setattr(mgr, '_run_slow_brain_once', fake_run)
    task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        await asyncio.sleep(0.15)
        assert runs == [], '无发言时不得触发巡检'

        # 临时字幕（isFinal=False）不启动巡检，只延长当前批次
        partial = TranscriptChunk(
            speaker_label='说话人 1', content='那个', start_ms=0, end_ms=300, is_final=False, source_type='realtime'
        )
        await mgr._ingest_transcript_chunk(session, partial)
        assert runs == [], '临时字幕不得单独启动巡检'

        final = TranscriptChunk(
            speaker_label='说话人 1', content='预算是十五万', start_ms=300, end_ms=1500, is_final=True, source_type='realtime'
        )
        await mgr._ingest_transcript_chunk(session, final)
        assert session.new_final_turns_since_slow == 1
        assert await _wait_until(lambda: len(runs) == 1), '定稿静默后应触发巡检'
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_forced_control_wakes_loop_without_waiting_quiet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """手动 trigger_slow_brain 走队列强制巡检，不必等静默窗口。"""
    monkeypatch.setattr(sm, '_SLOW_QUIET_SECONDS', 5.0)  # 静默窗口远大于断言时间
    mgr = MeetingSessionManager()
    session = _session()
    runs: list[float] = []

    async def fake_run(session_arg: MeetingSession, *, queued_at: float) -> None:
        runs.append(time.perf_counter())

    monkeypatch.setattr(mgr, '_run_slow_brain_once', fake_run)
    task = asyncio.create_task(mgr._slow_brain_loop(session))
    try:
        await mgr._handle_control(session, {'action': 'trigger_slow_brain'})
        assert await _wait_until(lambda: len(runs) == 1, max_wait=0.5), '强制巡检应立即执行'
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_stop_meeting_cancels_loop_and_resets_fields() -> None:
    """结束会议：取消巡检协程、重置会话字段并关闭模型池。"""
    mgr = MeetingSessionManager()
    session = _session()
    loop_task = asyncio.create_task(mgr._slow_brain_loop(session))
    session.slow_loop_task = loop_task
    session.queue_inspection(final_at=time.perf_counter())
    await asyncio.sleep(0.02)
    mgr._sessions[session.meeting_id] = session
    await mgr.stop_meeting(session.meeting_id, redis=None)
    assert loop_task.done()
    assert session.slow_loop_task is None
    assert session.slow_first_pending_at is None
    assert session.new_final_turns_since_slow == 0
    assert session.ai_config is None
    assert session.llm_clients._clients == {}


# ----------------------------------------------------------------------
# 三、快问答：QA_STARTED 先行、计时起点、手动提问可用、真实落库
# ----------------------------------------------------------------------


async def test_text_query_emits_qa_started_before_first_delta(
    sched_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """手动文字提问真实走完整快问答：QA_STARTED 先行，且 mt_qa_log 落库非零 ID。"""
    # 显式 mock 配置加载，不读真实 SysConfig，也不依赖环境凭证
    async def fake_load_config(db: AsyncSession) -> AIConfigBundle:
        return AIConfigBundle()

    monkeypatch.setattr(sm.AIProviderFactory, 'load_config', staticmethod(fake_load_config))
    mgr = MeetingSessionManager()
    session = _session()
    broadcasts: list[tuple[str, dict[str, Any]]] = []

    async def fake_broadcast(session_arg: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        broadcasts.append((msg_type, payload))

    monkeypatch.setattr(mgr, '_broadcast', fake_broadcast)
    try:
        await mgr._handle_text_query(session, {'question': '预算是多少？'}, default_asker='张三')
        assert session.active_fast_task is not None
        await asyncio.wait_for(session.active_fast_task, timeout=5)
        types = [t for t, _ in broadcasts]
        assert 'QA_STARTED' in types, '快问答必须先下发 QA_STARTED'
        assert types.index('QA_STARTED') < types.index('QA_DELTA')
        started = next(p for t, p in broadcasts if t == 'QA_STARTED')
        assert started['turnId'] and started['inputType'] == 'text'
        # 落库验证：内存 mt_qa_log 表里应有一条非零 ID 的记录
        assert session.last_qa_id is not None and session.last_qa_id > 0, '快问答应落库并返回非零 qa_id'
        async with sched_db() as db:
            rows = (await db.execute(select(MtQaLog))).scalars().all()
        assert len(rows) == 1
        assert rows[0].qa_id and rows[0].qa_id > 0
        assert rows[0].meeting_id == _MEETING_ID and rows[0].input_type == 'text'
    finally:
        # 清理后台协程：追问窗口定时器不得残留
        await mgr._cancel_followup_timer(session)


async def test_voice_wake_word_passes_received_at_as_timing_origin(
    sched_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """语音定稿触发快问答时，计时起点为收到定稿的时刻（含预处理）。"""
    mgr = MeetingSessionManager()
    session = _session()
    captured: dict[str, object] = {}

    async def fake_broadcast(session_arg: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        return None

    async def fake_launch(
        session_arg: MeetingSession,
        *,
        question: str,
        asker: str,
        input_type: str,
        received_at: float | None = None,
    ) -> None:
        captured['question'] = question
        captured['received_at'] = received_at

    monkeypatch.setattr(mgr, '_broadcast', fake_broadcast)
    monkeypatch.setattr(mgr, '_launch_fast_brain_query', fake_launch)
    before = time.perf_counter()
    chunk = TranscriptChunk(
        speaker_label='说话人 1',
        content='小美同学，预算是多少',
        start_ms=0,
        end_ms=1200,
        is_final=True,
        source_type='realtime',
    )
    await mgr._ingest_transcript_chunk(session, chunk)
    assert captured['question'] == '预算是多少'
    received_at = captured['received_at']
    assert isinstance(received_at, float)
    assert before <= received_at <= time.perf_counter()


async def test_fast_turn_start_ts_uses_received_at() -> None:
    """ActiveTurn.start_ts 采用外部传入的接收时刻，首字计时包含预处理。"""
    mgr = MeetingSessionManager()
    session = _session()
    past = time.perf_counter() - 0.5
    await mgr._launch_fast_brain_query(session, question='测试', asker='张三', input_type='text', received_at=past)
    assert session.active_turn is not None
    assert session.active_turn.start_ts == past
    if session.active_fast_task is not None:
        session.active_fast_task.cancel()
        await asyncio.gather(session.active_fast_task, return_exceptions=True)


class _FakeLLMProvider(BaseLLMProvider):
    """单次流式输出的假 LLM，供三路上下文会合测试驱动首字计时。"""

    async def chat_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> dict[str, Any]:
        return {}

    async def chat_stream(self, system_prompt: str, user_prompt: str, temperature: float = 0.4) -> AsyncIterator[str]:
        yield '预算是十五万'


class _FakeTTSProvider(BaseTTSProvider):
    """透传文本块的假 TTS，仅驱动 _tts_consumer 走完。"""

    async def synthesize_stream(self, text_stream: AsyncIterator[str], turn_id: str) -> AsyncIterator[TTSChunk]:
        async for piece in text_stream:
            yield TTSChunk(turn_id=turn_id, seq=0, text=piece)


async def test_three_way_context_reads_run_concurrently_and_first_token_covers_preprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """三路上下文并发读会合：真实同时展开，且首字毫秒数包含预处理耗时。"""
    spans: list[tuple[float, float]] = []

    async def record(label: str) -> str:
        start = time.perf_counter()
        await asyncio.sleep(_CONTEXT_READ_SECONDS)
        spans.append((start, time.perf_counter()))
        return f'{label}上下文'

    async def fake_rolling(redis: Any, meeting_id: int, fallback: str = '') -> str:
        return await record('滚动摘要')

    async def fake_transcripts(redis: Any, meeting_id: int) -> str:
        return await record('逐字稿')

    async def fake_qa_history(redis: Any, meeting_id: int) -> str:
        return await record('历史问答')

    monkeypatch.setattr(fb, '_load_rolling_summary', fake_rolling)
    monkeypatch.setattr(fb, '_load_recent_transcripts_text', fake_transcripts)
    monkeypatch.setattr(fb, 'load_recent_qa_history', fake_qa_history)

    async def fake_emit(msg_type: str, payload: dict[str, Any]) -> None:
        return None

    async def fake_set_state(state: str, **kwargs: Any) -> None:
        return None

    async def fake_persist(turn: ActiveTurn, spoken: str, interrupted: bool, cidx: Any, ams: Any) -> int:
        return 1

    # start_ts 提前 0.3 秒，模拟“收到提问后还有预处理”的真实计时起点
    turn = ActiveTurn(
        turn_id='t_concurrent',
        question='预算是多少？',
        asker='张三',
        input_type='text',
        start_ts=time.perf_counter() - _PREPROCESS_MS / 1000,
    )
    await FastBrain.answer_query(
        meeting_id=_MEETING_ID,
        meeting_meta={},
        active_turn=turn,
        cfg=AIConfigBundle(),
        llm_provider=_FakeLLMProvider(),
        tts_provider=_FakeTTSProvider(),
        redis=None,
        emit=fake_emit,
        set_state=fake_set_state,
        persist_qa=fake_persist,
    )

    assert len(spans) == _THREE_WAYS, '三路上下文都应被读取'
    # 并发证明：三路读取区间必须互相重叠（最晚开始早于最早结束）
    starts = [s for s, _ in spans]
    ends = [e for _, e in spans]
    assert max(starts) < min(ends), '三路上下文应并发读取而非串行'
    # 首字计时证明：首字毫秒数从 start_ts 起算，必然覆盖 0.3 秒预处理 + 并发读取耗时
    assert turn.first_token_ms is not None
    assert turn.first_token_ms >= _PREPROCESS_MS, '首字毫秒数应包含预处理与上下文读取耗时'


# ----------------------------------------------------------------------
# 四、配置缓存：并发只读一次、失效后重读、过期重读
# ----------------------------------------------------------------------


async def test_config_cache_serializes_concurrent_reads_and_invalidates(
    sched_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """并发读取只落库一次；invalidate_ai_config 后下一次读取重新加载。"""
    loads = {'count': 0}

    async def fake_load_config(db: AsyncSession) -> AIConfigBundle:
        loads['count'] += 1
        await asyncio.sleep(0.02)  # 放大并发窗口，验证锁与缓存
        return AIConfigBundle()

    monkeypatch.setattr(sm.AIProviderFactory, 'load_config', staticmethod(fake_load_config))
    mgr = MeetingSessionManager()
    session = _session()
    mgr._sessions[session.meeting_id] = session

    cfg_a, cfg_b, cfg_c = await asyncio.gather(
        mgr._load_ai_config(session), mgr._load_ai_config(session), mgr._load_ai_config(session)
    )
    assert loads['count'] == 1, '并发读取应只落库一次'
    assert cfg_a is cfg_b is cfg_c

    mgr.invalidate_ai_config()
    await mgr._load_ai_config(session)
    assert loads['count'] == _TWO_RUNS, '配置失效后应重新加载'


async def test_config_cache_expires_after_ttl(
    sched_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """缓存超过 TTL 后重新读取，避免旧配置长期生效。"""
    loads = {'count': 0}

    async def fake_load_config(db: AsyncSession) -> AIConfigBundle:
        loads['count'] += 1
        return AIConfigBundle()

    monkeypatch.setattr(sm.AIProviderFactory, 'load_config', staticmethod(fake_load_config))
    monkeypatch.setattr(sm, '_AI_CONFIG_TTL_SECONDS', 0.02)
    mgr = MeetingSessionManager()
    session = _session()
    await mgr._load_ai_config(session)
    await mgr._load_ai_config(session)
    assert loads['count'] == 1
    await asyncio.sleep(0.03)
    await mgr._load_ai_config(session)
    assert loads['count'] == _TWO_RUNS

