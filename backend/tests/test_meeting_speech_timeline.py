"""会议发言时间轴测试：会议真实开始时刻基准、独立定稿持久化/广播、重连与碎片兼容。"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.websockets import WebSocketDisconnect, WebSocketState

from config.database import Base, DataSourceRegistry
from module_ai.providers.aliyun import paraformer_asr
from module_ai.providers.aliyun.paraformer_asr import AliyunParaformerASRProvider
from module_ai.providers.base import TranscriptChunk
from module_ai.session_manager import MeetingSession, MeetingSessionManager
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtMeeting, MtTranscript
from utils.time_util import TimezoneUtil


def _fake_ws(events: list[str]) -> Any:
    """构造仅回放固定事件序列的假 Realtime WebSocket。"""

    class _Ws:
        def __init__(self) -> None:
            self._idx = 0
            self.sent: list[str] = []

        async def __aenter__(self) -> '_Ws':
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
            return False

        async def recv(self) -> str:
            return json.dumps({'type': 'session.created'})

        async def send(self, data: str) -> None:
            self.sent.append(data)

        def __aiter__(self) -> '_Ws':
            return self

        async def __anext__(self) -> str:
            if self._idx >= len(events):
                raise StopAsyncIteration
            val = events[self._idx]
            self._idx += 1
            return val

    return _Ws()


async def _run_realtime_stream(events: list[str], origin_wall_ms: int | None) -> list[TranscriptChunk]:
    """以固定事件序列驱动实时 ASR 流，返回产出的全部片段。"""
    provider = AliyunParaformerASRProvider(api_key='sk-test')
    audio_q: asyncio.Queue[bytes | None] = asyncio.Queue()
    await audio_q.put(b'\x00\x01' * 1600)
    await audio_q.put(None)
    chunks: list[TranscriptChunk] = []
    with patch.object(paraformer_asr.websockets, 'connect', return_value=_fake_ws(events)):
        async for chunk in provider.stream_transcribe(audio_q, sample_rate=16000, origin_wall_ms=origin_wall_ms):
            chunks.append(chunk)
    return chunks


@pytest.mark.asyncio
async def test_realtime_origin_offsets_to_meeting_start() -> None:
    """晚开麦：相对时间以会议开始为基准，临时字幕与定稿都落在会议时间轴上。"""
    origin = int((TimezoneUtil.utc_now() - timedelta(seconds=5)).timestamp() * 1000)
    events = [
        json.dumps({'type': 'input_audio_buffer.speech_started', 'item_id': 'i1'}),
        json.dumps({'type': 'conversation.item.input_audio_transcription.delta', 'text': '预算是'}),
        json.dumps(
            {'type': 'conversation.item.input_audio_transcription.completed', 'item_id': 'i1', 'transcript': '预算是十五万'}
        ),
    ]
    chunks = await _run_realtime_stream(events, origin)
    assert len(chunks) == 2
    transient, final = chunks
    assert transient.is_final is False
    assert final.is_final is True
    # 会议已开始 5 秒：相对时间应约为 5000ms 而非建流时刻的 0
    assert 4000 <= transient.start_ms <= 7000
    assert 4000 <= final.start_ms <= 7000
    assert final.end_ms >= final.start_ms
    assert final.has_speech_start is True


@pytest.mark.asyncio
async def test_realtime_origin_zero_start_is_legal() -> None:
    """基准等于或晚于当前时刻时起点钳制为 0，0 是合法发言起点。"""
    origin = int(TimezoneUtil.utc_now().timestamp() * 1000) + 2000
    events = [
        json.dumps({'type': 'input_audio_buffer.speech_started', 'item_id': 'i1'}),
        json.dumps(
            {'type': 'conversation.item.input_audio_transcription.completed', 'item_id': 'i1', 'transcript': '开始发言'}
        ),
    ]
    chunks = await _run_realtime_stream(events, origin)
    assert chunks[0].start_ms == 0
    assert chunks[0].end_ms == 0


@pytest.mark.asyncio
async def test_realtime_without_origin_falls_back_to_stream_start() -> None:
    """未传基准（如会议未开始）时回退建流时刻，行为与旧版一致。"""
    events = [
        json.dumps({'type': 'input_audio_buffer.speech_started', 'item_id': 'i1'}),
        json.dumps(
            {'type': 'conversation.item.input_audio_transcription.completed', 'item_id': 'i1', 'transcript': '测试'}
        ),
    ]
    chunks = await _run_realtime_stream(events, None)
    assert chunks[0].start_ms < 1500


@pytest.mark.asyncio
async def test_reconnect_keeps_same_meeting_origin() -> None:
    """重连复用同一会议基准：后一段发言的相对时间连续且不回零。"""
    origin = int((TimezoneUtil.utc_now() - timedelta(seconds=4)).timestamp() * 1000)
    events = [
        json.dumps({'type': 'input_audio_buffer.speech_started', 'item_id': 'i1'}),
        json.dumps(
            {'type': 'conversation.item.input_audio_transcription.completed', 'item_id': 'i1', 'transcript': '第一句'}
        ),
    ]
    first = await _run_realtime_stream(events, origin)
    await asyncio.sleep(0.25)
    second = await _run_realtime_stream(events, origin)
    assert second[0].start_ms >= first[0].start_ms
    assert second[0].start_ms >= 4000


@pytest_asyncio.fixture
async def manager_db(monkeypatch: pytest.MonkeyPatch) -> Any:
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtTranscript):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def detached_session(*, log_sql: bool = False) -> Any:
        return sessions()

    monkeypatch.setattr(DataSourceRegistry, 'session', detached_session)
    async with sessions() as db:
        meeting = await MeetingDao.add_meeting_dao(db, {'title': '时间轴测试会议', 'status': '1', 'wake_word': '小美同学'})
        await db.commit()
        await db.refresh(meeting)
        meeting_id = meeting.meeting_id
    try:
        yield meeting_id, sessions
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_load_meeting_meta_types_start_time_as_aware_utc(manager_db) -> None:
    """start_time 经 DbUtcDateTime 显式类型化：SQLite 原始字符串还原为 aware UTC。"""
    meeting_id, sessions = manager_db
    start_utc = datetime(2026, 2, 10, 3, 4, 5, 123000, tzinfo=UTC)
    async with sessions() as db:
        await MeetingDao.update_meeting_status_dao(db, meeting_id, '1', start_time=start_utc)
        await db.commit()

    mgr = MeetingSessionManager()
    session = MeetingSession(meeting_id=meeting_id)
    meta = await mgr._load_meeting_meta(session)
    assert isinstance(meta['start_time'], datetime)
    assert session.meeting_start_utc == start_utc
    assert session.meeting_start_epoch_ms == int(start_utc.timestamp() * 1000)


@pytest.mark.asyncio
async def test_auto_start_writes_start_time_and_ready_carries_it(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """自动开会刚写入 start_time 时，SESSION_READY.startTime 与内存基准立即可用。"""
    meeting_id, sessions = manager_db
    async with sessions() as db:
        await db.execute(text("UPDATE mt_meeting SET status = '0', start_time = NULL WHERE meeting_id = :mid"), {'mid': meeting_id})
        await db.commit()

    class _Ws:
        client_state = WebSocketState.CONNECTING
        sent: list[str] = []

        async def accept(self) -> None:
            pass

        async def send_text(self, data: str) -> None:
            self.sent.append(data)

        async def receive(self) -> dict[str, Any]:
            raise WebSocketDisconnect

    ws = _Ws()
    mgr = MeetingSessionManager()
    monkeypatch.setattr(mgr, '_probe_and_broadcast_service_status', AsyncMock())
    await mgr.handle_websocket(meeting_id, ws, {'user_name': '张三'}, None)

    ready = next(json.loads(raw) for raw in ws.sent if json.loads(raw)['type'] == 'SESSION_READY')
    start_time = ready['payload']['startTime']
    assert isinstance(start_time, str) and start_time.endswith('Z')
    parsed = TimezoneUtil.parse_rfc3339(start_time)
    assert abs((TimezoneUtil.utc_now() - parsed).total_seconds()) < 10

    async with sessions() as db:
        row = (
            await db.execute(text('SELECT status, start_time FROM mt_meeting WHERE meeting_id = :mid'), {'mid': meeting_id})
        ).mappings().first()
    assert row['status'] == '1'
    assert row['start_time'] is not None
    session = mgr._sessions[meeting_id]
    assert session.meeting_start_utc is not None


@pytest.mark.asyncio
async def test_session_ready_start_time_null_when_not_started(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """会议未开始（start_time 为空）时 SESSION_READY.startTime 为 null。"""
    meeting_id, sessions = manager_db
    async with sessions() as db:
        await db.execute(text('UPDATE mt_meeting SET start_time = NULL WHERE meeting_id = :mid'), {'mid': meeting_id})
        await db.commit()

    class _Ws:
        client_state = WebSocketState.CONNECTING

        def __init__(self) -> None:
            self.sent: list[str] = []

        async def accept(self) -> None:
            pass

        async def send_text(self, data: str) -> None:
            self.sent.append(data)

        async def receive(self) -> dict[str, Any]:
            raise WebSocketDisconnect

    ws = _Ws()
    mgr = MeetingSessionManager()
    monkeypatch.setattr(mgr, '_probe_and_broadcast_service_status', AsyncMock())
    await mgr.handle_websocket(meeting_id, ws, {'user_name': '张三'}, None)
    ready = next(json.loads(raw) for raw in ws.sent if json.loads(raw)['type'] == 'SESSION_READY')
    assert ready['payload']['startTime'] is None


@pytest.mark.asyncio
async def test_same_person_consecutive_finals_persist_and_broadcast_independently(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同人紧邻两句各有独立语音起点：分别落库、独立 ID 广播；句号后无标记碎片仍可拼接。"""
    meeting_id, sessions = manager_db
    mgr = MeetingSessionManager()
    broadcasts: list[tuple[str, dict]] = []

    async def _fake_broadcast(session: MeetingSession, msg_type: str, payload: dict) -> None:
        broadcasts.append((msg_type, payload))

    monkeypatch.setattr(mgr, '_broadcast', _fake_broadcast)
    monkeypatch.setattr(mgr, '_launch_fast_brain_query', AsyncMock())

    session = MeetingSession(meeting_id=meeting_id, meeting_meta={'wake_word': '小美同学'})

    first = TranscriptChunk(
        speaker_label='说话人 1',
        content='今天讨论预算。',
        start_ms=1000,
        end_ms=2500,
        is_final=True,
        source_type='realtime',
        has_speech_start=True,
    )
    await mgr._ingest_transcript_chunk(session, first)
    first_id = broadcasts[-1][1]['transcriptId']

    second = TranscriptChunk(
        speaker_label='说话人 1',
        content='然后确认排期。',
        start_ms=2800,
        end_ms=4000,
        is_final=True,
        source_type='realtime',
        has_speech_start=True,
    )
    await mgr._ingest_transcript_chunk(session, second)
    second_update = broadcasts[-1][1]
    # 独立语音起点的完整句不得被合并：独立 ID、独立 seqNo、各自起始时间
    assert second_update['transcriptId'] != first_id
    assert second_update['seqNo'] == 2
    assert second_update['startMs'] == 2800
    assert second_update['endMs'] == 4000

    # 句号结尾 + 无独立语音起点的碎片：仍按原规则拼接进上一条
    third = TranscriptChunk(
        speaker_label='说话人 1',
        content='好的。',
        start_ms=4200,
        end_ms=4600,
        is_final=True,
        source_type='realtime',
        has_speech_start=True,
    )
    await mgr._ingest_transcript_chunk(session, third)
    third_id = broadcasts[-1][1]['transcriptId']
    assert third_id != second_update['transcriptId']

    fourth = TranscriptChunk(
        speaker_label='说话人 1',
        content='我们先过一下预算',
        start_ms=4800,
        end_ms=5600,
        is_final=True,
        source_type='realtime',
        has_speech_start=False,
    )
    await mgr._ingest_transcript_chunk(session, fourth)
    fourth_update = broadcasts[-1][1]
    assert fourth_update['transcriptId'] == third_id
    assert fourth_update['content'] == '好的，我们先过一下预算'
    assert fourth_update['endMs'] == 5600

    async with sessions() as db:
        rows = (
            await db.execute(
                text(
                    'SELECT transcript_id, seq_no, content, start_ms, end_ms FROM mt_transcript '
                    'WHERE meeting_id = :mid ORDER BY transcript_id'
                ),
                {'mid': meeting_id},
            )
        ).mappings().all()
    assert len(rows) == 3
    assert [r['start_ms'] for r in rows] == [1000, 2800, 4200]
    assert rows[2]['content'] == '好的，我们先过一下预算'
    assert rows[2]['end_ms'] == 5600


@pytest.mark.asyncio
async def test_fragment_without_marker_still_merges(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """无独立语音边界的碎片拼接语义保持不变。"""
    meeting_id, _sessions = manager_db
    mgr = MeetingSessionManager()
    monkeypatch.setattr(mgr, '_broadcast', AsyncMock())
    monkeypatch.setattr(mgr, '_launch_fast_brain_query', AsyncMock())
    session = MeetingSession(meeting_id=meeting_id, meeting_meta={'wake_word': '小美同学'})

    await mgr._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 1', content='我觉得', start_ms=1000, end_ms=2000, is_final=True, source_type='realtime'
        ),
    )
    await mgr._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 1',
            content='这个方案可以',
            start_ms=2100,
            end_ms=3000,
            is_final=True,
            source_type='realtime',
        ),
    )
    async with _sessions() as db:
        rows = (
            await db.execute(text('SELECT content FROM mt_transcript WHERE meeting_id = :mid'), {'mid': meeting_id})
        ).mappings().all()
    assert len(rows) == 1
    assert rows[0]['content'] == '我觉得这个方案可以'


@pytest.mark.asyncio
async def test_simulate_speech_uses_meeting_start_origin(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模拟发言以会议开始为基准；未开始时回退会话创建时刻。"""
    meeting_id, sessions = manager_db
    mgr = MeetingSessionManager()
    broadcasts: list[tuple[str, dict]] = []

    async def _fake_broadcast(session: MeetingSession, msg_type: str, payload: dict) -> None:
        broadcasts.append((msg_type, payload))

    monkeypatch.setattr(mgr, '_broadcast', _fake_broadcast)

    session = MeetingSession(meeting_id=meeting_id, meeting_meta={})
    session.meeting_start_utc = TimezoneUtil.utc_now() - timedelta(seconds=3)
    await mgr._handle_simulate_speech(session, {'speaker': '张三', 'text': '测试发言'})
    payload = broadcasts[-1][1]
    # 会议已开始 3 秒：结束时间约 3000ms，起点约 1200ms，不再是会话创建后的 0
    assert payload['endMs'] >= 2800
    assert payload['startMs'] >= 1000

    async with sessions() as db:
        row = (
            await db.execute(
                text('SELECT start_ms, end_ms FROM mt_transcript WHERE meeting_id = :mid'), {'mid': meeting_id}
            )
        ).mappings().first()
    assert row['start_ms'] == payload['startMs']
    assert row['end_ms'] == payload['endMs']

    # 未开始会议：回退会话创建时刻，行为与旧版一致
    session2 = MeetingSession(meeting_id=meeting_id, meeting_meta={})
    session2.started_epoch_ms = int(TimezoneUtil.utc_now().timestamp() * 1000)
    broadcasts.clear()
    await mgr._handle_simulate_speech(session2, {'speaker': '张三', 'text': '第二条'})
    assert broadcasts[-1][1]['startMs'] < 300
