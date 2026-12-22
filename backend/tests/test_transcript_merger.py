"""逐字稿碎句平滑合并与 VAD 参数配置测试。"""

import asyncio
import base64
import json
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config.database import Base, DataSourceRegistry
from module_ai.providers.aliyun import paraformer_asr
from module_ai.providers.aliyun.paraformer_asr import (
    _OFFLINE_SILENCE_TAIL_SEC,
    _OFFLINE_VAD_PREFIX_PADDING_MS,
    _OFFLINE_VAD_SILENCE_MS,
    _OFFLINE_VAD_THRESHOLD,
    _REALTIME_VAD_PREFIX_PADDING_MS,
    _REALTIME_VAD_SILENCE_MS,
    _REALTIME_VAD_THRESHOLD,
    AliyunParaformerASRProvider,
)
from module_ai.providers.base import TranscriptChunk
from module_ai.session_manager import MeetingSession, MeetingSessionManager
from module_ai.speaker_diarizer import RealtimeSpeakerDiarizer
from module_ai.transcript_merger import (
    TranscriptMergeConfig,
    join_transcript_text,
    merge_transcript_chunks,
    should_merge_transcript,
)
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtMeeting, MtTranscript
from module_meeting.service.recording_service import RecordingService


def test_vad_constants_and_defaults() -> None:
    assert _REALTIME_VAD_THRESHOLD == 0.20
    assert _REALTIME_VAD_PREFIX_PADDING_MS == 300
    assert _REALTIME_VAD_SILENCE_MS == 950
    assert _OFFLINE_VAD_THRESHOLD == 0.20
    assert _OFFLINE_VAD_PREFIX_PADDING_MS == 300
    assert _OFFLINE_VAD_SILENCE_MS == 1200
    assert _OFFLINE_SILENCE_TAIL_SEC == 1.5

    cfg = TranscriptMergeConfig()
    assert cfg.max_gap_ms == 2500
    assert cfg.short_sentence_gap_ms == 1800
    assert cfg.tight_gap_ms == 1200
    assert cfg.short_utterance_chars == 12
    assert cfg.max_merged_chars == 160
    assert cfg.max_merged_duration_ms == 35000


def _find_session_update(sent: list[str]) -> dict:
    for raw in sent:
        ev = json.loads(raw)
        if ev.get('type') == 'session.update':
            return ev['session']
    raise AssertionError('未发送 session.update')


@pytest.mark.asyncio
async def test_realtime_stream_session_update_vad_payload() -> None:
    events = [json.dumps({'type': 'session.updated'})]

    class _FakeWs:
        def __init__(self) -> None:
            self._idx = 0
            self.sent: list[str] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def recv(self) -> str:
            return json.dumps({'type': 'session.created'})

        async def send(self, data: str) -> None:
            self.sent.append(data)

        def __aiter__(self):
            return self

        async def __anext__(self) -> str:
            if self._idx >= len(events):
                raise StopAsyncIteration
            val = events[self._idx]
            self._idx += 1
            return val

    fake_ws = _FakeWs()
    provider = AliyunParaformerASRProvider(api_key='sk-test')
    audio_q: asyncio.Queue[bytes | None] = asyncio.Queue()
    await audio_q.put(b'\x00\x01' * 1600)
    await audio_q.put(None)

    with patch.object(paraformer_asr.websockets, 'connect', return_value=fake_ws):
        async for _ in provider.stream_transcribe(audio_q, sample_rate=16000):
            pass

    td = _find_session_update(fake_ws.sent)['turn_detection']
    assert td['type'] == 'server_vad'
    assert td['threshold'] == 0.20
    assert td['prefix_padding_ms'] == 300
    assert td['silence_duration_ms'] == 950


@pytest.mark.asyncio
async def test_offline_transcribe_session_update_vad_and_silence_tail() -> None:
    class _FakeOfflineWs:
        def __init__(self) -> None:
            self.sent: list[str] = []
            self._recv_calls = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def send(self, data: str) -> None:
            self.sent.append(data)

        async def recv(self) -> str:
            self._recv_calls += 1
            if self._recv_calls == 1:
                return json.dumps({'type': 'session.created'})
            await asyncio.sleep(0.01)
            raise TimeoutError

    fake_ws = _FakeOfflineWs()
    provider = AliyunParaformerASRProvider(api_key='sk-test')
    diarizer = RealtimeSpeakerDiarizer(sample_rate=16000, use_neural=False)

    with patch.object(paraformer_asr.websockets, 'connect', return_value=fake_ws):
        chunks = await provider.transcribe_pcm_bytes(
            b'\x00\x00' * 1600,
            sample_rate=16000,
            diarizer=diarizer,
            frame_interval_sec=0,
        )

    assert chunks == []
    td = _find_session_update(fake_ws.sent)['turn_detection']
    assert td['type'] == 'server_vad'
    assert td['threshold'] == 0.20
    assert td['prefix_padding_ms'] == 300
    assert td['silence_duration_ms'] == 1200

    append_lengths = []
    for raw in fake_ws.sent:
        ev = json.loads(raw)
        if ev.get('type') == 'input_audio_buffer.append':
            append_lengths.append(len(base64.b64decode(ev['audio'])))
    assert append_lengths
    assert max(append_lengths) == int(16000 * 2 * _OFFLINE_SILENCE_TAIL_SEC)


def _merge_kwargs(prev_content: str, next_content: str, **overrides):
    prev_start = overrides.pop('prev_start_ms', 1000)
    prev_end = overrides.pop('prev_end_ms', 2000)
    next_start = overrides.pop('next_start_ms', 2300)
    next_end = overrides.pop('next_end_ms', 3000)
    base = {
        'prev_speaker': '说话人 1',
        'prev_content': prev_content,
        'prev_start_ms': prev_start,
        'prev_end_ms': prev_end,
        'prev_source_type': 'realtime',
        'next_speaker': '说话人 1',
        'next_content': next_content,
        'next_start_ms': next_start,
        'next_end_ms': next_end,
        'next_source_type': 'realtime',
    }
    base.update(overrides)
    return base


def test_should_merge_transcript_rules() -> None:
    # 无标点碎句直接合并
    assert should_merge_transcript(**_merge_kwargs('我觉得', '这个方案可以')) is True

    # 短句句号 + 紧邻停顿 -> 合并
    assert should_merge_transcript(**_merge_kwargs('嗯。', '我们开始吧')) is True

    # 超过紧邻阈值但在短句阈值内，且其中一句足够短 -> 合并
    assert (
        should_merge_transcript(
            **_merge_kwargs('好的。', '我们先过一下预算', next_start_ms=3300, next_end_ms=4000)
        )
        is True
    )

    # 超过短句阈值且无承接词 -> 不合并
    assert (
        should_merge_transcript(
            **_merge_kwargs(
                '这是一个比较长的结论性陈述。',
                '另一个同样比较长的话题说明',
                next_start_ms=4000,
                next_end_ms=5000,
            )
        )
        is False
    )

    # 短句阈值内，next 以承接词开头 -> 即使两句都较长也合并
    assert (
        should_merge_transcript(
            **_merge_kwargs(
                '这是一个比较长的结论性陈述。',
                '但是这里还有一个需要确认的前提',
                next_start_ms=3500,
                next_end_ms=4500,
            )
        )
        is True
    )

    # 问号/叹号句尾不合并
    assert should_merge_transcript(**_merge_kwargs('这样可以吗？', '可以')) is False
    assert should_merge_transcript(**_merge_kwargs('太好了!', '那就定了')) is False

    # 硬阻断：说话人不同 / 来源不同 / 空文本
    assert should_merge_transcript(**_merge_kwargs('我觉得', '可以', next_speaker='说话人 2')) is False
    assert (
        should_merge_transcript(
            **_merge_kwargs('我觉得', '可以', prev_source_type='realtime', next_source_type='offline')
        )
        is False
    )
    assert should_merge_transcript(**_merge_kwargs(' ', '可以')) is False

    # 硬阻断：间隔超时
    assert (
        should_merge_transcript(
            **_merge_kwargs('我觉得', '可以', next_start_ms=2000 + 2501, next_end_ms=6000)
        )
        is False
    )

    # 硬阻断：唤醒词 / 追问态 / 超长 / 超总时长
    assert (
        should_merge_transcript(
            **_merge_kwargs('我们接着看', '小美同学帮我查一下预算', wake_word='小美同学')
        )
        is False
    )
    assert should_merge_transcript(**_merge_kwargs('我觉得', '可以', is_followup=True)) is False
    assert should_merge_transcript(**_merge_kwargs('长' * 100, '文' * 61)) is False
    assert (
        should_merge_transcript(
            **_merge_kwargs('长' * 20, '文' * 20, prev_start_ms=0, next_end_ms=36000)
        )
        is False
    )


def test_join_transcript_text_rules() -> None:
    assert join_transcript_text('嗯。', '然后呢') == '嗯，然后呢'
    assert join_transcript_text('然后。', '，我们开始') == '然后，我们开始'
    assert join_transcript_text('这是一个很长的完整句子。', '下一句') == '这是一个很长的完整句子。下一句'
    assert join_transcript_text('API', 'v2') == 'API v2'
    assert join_transcript_text('版本v2', '123') == '版本v2 123'
    assert join_transcript_text('我们讨论', '一下预算') == '我们讨论一下预算'
    assert join_transcript_text('', '只有下一句') == '只有下一句'


def test_merge_transcript_chunks_batch() -> None:
    chunks = [
        TranscriptChunk(speaker_label='说话人 1', content='我觉得', start_ms=1000, end_ms=2000, source_type='offline'),
        TranscriptChunk(
            speaker_label='说话人 1', content='这个方案可以', start_ms=2100, end_ms=3000, source_type='offline'
        ),
        TranscriptChunk(
            speaker_label='说话人 1', content='不过要再确认', start_ms=4000, end_ms=5000, source_type='offline'
        ),
        TranscriptChunk(
            speaker_label='说话人 2', content='好的没问题', start_ms=5100, end_ms=6000, source_type='offline'
        ),
    ]
    merged = merge_transcript_chunks(chunks)
    assert len(merged) == 2
    assert merged[0].content == '我觉得这个方案可以不过要再确认'
    assert merged[0].start_ms == 1000
    assert merged[0].end_ms == 5000
    assert merged[1].speaker_label == '说话人 2'
    assert merged[1].content == '好的没问题'


@pytest_asyncio.fixture
async def manager_db(monkeypatch: pytest.MonkeyPatch):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtTranscript):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def detached_session(*, log_sql: bool = False):
        return sessions()

    monkeypatch.setattr(DataSourceRegistry, 'session', detached_session)
    async with sessions() as db:
        meeting = await MeetingDao.add_meeting_dao(db, {'title': '合并测试会议', 'status': '1', 'wake_word': '小美同学'})
        await db.commit()
        await db.refresh(meeting)
        meeting_id = meeting.meeting_id
    try:
        yield meeting_id, sessions
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_realtime_ingest_merges_in_place_and_keeps_wake_word_separate(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    meeting_id, sessions = manager_db
    mgr = MeetingSessionManager()
    broadcasts: list[tuple[str, dict]] = []

    async def _fake_broadcast(session: MeetingSession, msg_type: str, payload: dict) -> None:
        broadcasts.append((msg_type, payload))

    monkeypatch.setattr(mgr, '_broadcast', _fake_broadcast)
    launch_mock = AsyncMock()
    monkeypatch.setattr(mgr, '_launch_fast_brain_query', launch_mock)

    session = MeetingSession(meeting_id=meeting_id, meeting_meta={'wake_word': '小美同学'})

    first = TranscriptChunk(
        speaker_label='说话人 1',
        content='我觉得',
        start_ms=1000,
        end_ms=2000,
        is_final=True,
        source_type='realtime',
    )
    await mgr._ingest_transcript_chunk(session, first)
    first_update = broadcasts[-1][1]
    first_transcript_id = first_update['transcriptId']
    assert first_transcript_id > 0
    assert first_update['seqNo'] == 1
    assert session.seq_no == 1
    assert session.new_final_turns_since_slow == 1

    second = TranscriptChunk(
        speaker_label='说话人 1',
        content='这个方案可以',
        start_ms=2100,
        end_ms=3000,
        is_final=True,
        source_type='realtime',
    )
    await mgr._ingest_transcript_chunk(session, second)

    # 复用相同 transcriptId / seqNo 广播更新，且 seq_no 不递增
    merged_update = broadcasts[-1][1]
    assert broadcasts[-1][0] == 'TRANSCRIPT_UPDATE'
    assert merged_update['transcriptId'] == first_transcript_id
    assert merged_update['seqNo'] == 1
    assert merged_update['content'] == '我觉得这个方案可以'
    assert merged_update['startMs'] == 1000
    assert merged_update['endMs'] == 3000
    assert session.seq_no == 1
    # 新片段去空白后 >= 6 字，慢脑计数继续递增避免饿死
    assert session.new_final_turns_since_slow == 2
    assert session.last_final_transcript is not None
    assert session.last_final_transcript['end_ms'] == 3000

    async with sessions() as db:
        rows = (
            await db.execute(
                text(
                    'SELECT transcript_id, seq_no, content, start_ms, end_ms, source_type '
                    'FROM mt_transcript WHERE meeting_id = :meeting_id ORDER BY transcript_id'
                ),
                {'meeting_id': meeting_id},
            )
        ).mappings().all()
    # 原地 UPDATE：数据库中仍只有 1 条，而不是 INSERT 出第 2 条
    assert len(rows) == 1
    assert rows[0]['transcript_id'] == first_transcript_id
    assert rows[0]['seq_no'] == 1
    assert rows[0]['content'] == '我觉得这个方案可以'
    assert rows[0]['end_ms'] == 3000

    # 含唤醒词的片段绝不被吞入上一条，独立成条
    wake_chunk = TranscriptChunk(
        speaker_label='说话人 1',
        content='小美同学帮我查一下预算',
        start_ms=3100,
        end_ms=4200,
        is_final=True,
        source_type='realtime',
    )
    await mgr._ingest_transcript_chunk(session, wake_chunk)
    wake_update = broadcasts[-1][1]
    assert wake_update['transcriptId'] != first_transcript_id
    assert wake_update['seqNo'] == 2
    assert wake_update['content'] == '小美同学帮我查一下预算'
    assert session.seq_no == 2
    assert launch_mock.await_count == 1

    async with sessions() as db:
        rows = (
            await db.execute(
                text(
                    'SELECT transcript_id, seq_no, content FROM mt_transcript '
                    'WHERE meeting_id = :meeting_id ORDER BY transcript_id'
                ),
                {'meeting_id': meeting_id},
            )
        ).mappings().all()
    assert len(rows) == 2
    assert rows[1]['content'] == '小美同学帮我查一下预算'


@pytest.mark.asyncio
async def test_split_wake_word_triggers_after_merge_and_export_merges_fragments(
    manager_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    meeting_id, sessions = manager_db
    mgr = MeetingSessionManager()
    monkeypatch.setattr(mgr, '_broadcast', AsyncMock())
    launch_mock = AsyncMock()
    monkeypatch.setattr(mgr, '_launch_fast_brain_query', launch_mock)

    session = MeetingSession(meeting_id=meeting_id, meeting_meta={'wake_word': '星河助手'})
    await mgr._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 1',
            content='星河',
            start_ms=1000,
            end_ms=1500,
            is_final=True,
            source_type='realtime',
        ),
    )
    assert launch_mock.await_count == 0

    await mgr._ingest_transcript_chunk(
        session,
        TranscriptChunk(
            speaker_label='说话人 1',
            content='助手帮我总结一下',
            start_ms=1800,
            end_ms=2600,
            is_final=True,
            source_type='realtime',
        ),
    )
    assert launch_mock.await_count == 1
    assert launch_mock.await_args is not None
    assert '总结一下' in launch_mock.await_args.kwargs['question']

    # 验证历史碎句导出 .txt 时自动平滑合并
    async with sessions() as db:
        await MeetingDao.add_transcripts_batch_dao(
            db,
            [
                {
                    'meeting_id': meeting_id,
                    'seq_no': 10,
                    'speaker_label': '说话人 2',
                    'content': '嗯。',
                    'start_ms': 10000,
                    'end_ms': 10500,
                    'is_final': True,
                    'source_type': 'offline',
                },
                {
                    'meeting_id': meeting_id,
                    'seq_no': 11,
                    'speaker_label': '说话人 2',
                    'content': '我觉得这个预算没问题',
                    'start_ms': 11000,
                    'end_ms': 12500,
                    'is_final': True,
                    'source_type': 'offline',
                },
            ],
        )
        await db.commit()
        filename, content_bytes = await RecordingService.export_transcripts_text_services(db, meeting_id)

    text_out = content_bytes.decode('utf-8')
    assert filename.endswith('_对话原文.txt')
    assert '说话人 2：嗯，我觉得这个预算没问题' in text_out
