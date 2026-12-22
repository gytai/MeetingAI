import io
import math
import struct
import wave
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from fastapi import FastAPI, UploadFile
from sqlalchemy import MetaData, Text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base, DataSourceRegistry
from config.env import UploadConfig
from exceptions.exception import ServiceException
from module_ai.providers.base import AIConfigBundle
from module_ai.providers.factory import AIProviderFactory
from module_ai.providers.mock_providers import MockLLMProvider
from module_ai.session_manager import MeetingSession, MeetingSessionManager
from module_meeting.controller.config_controller import config_controller
from module_meeting.controller.meeting_controller import meeting_controller
from module_meeting.controller.recording_controller import recording_controller
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import (
    MtActionItem,
    MtInsight,
    MtMeeting,
    MtMeetingRecording,
    MtMinutes,
    MtQaLog,
    MtTranscript,
)
from module_meeting.entity.vo.meeting_vo import (
    MeetingEndRequestModel,
    RenameTranscriptSpeakerRequestModel,
    ReprocessRecordingsRequestModel,
)
from module_meeting.service.meeting_service import MeetingService
from module_meeting.service.recording_service import RecordingService


def _make_wav_bytes(duration_sec: float = 0.6, sample_rate: int = 16000) -> bytes:
    """生成一段合法的 16kHz 16-bit mono WAV 正弦波音频字节。"""
    n_samples = int(duration_sec * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(12000 * math.sin(2 * math.pi * 440.0 * i / sample_rate))
            frames.extend(struct.pack('<h', val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _make_upload(filename: str, content: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content))


@pytest_asyncio.fixture
async def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    monkeypatch.setattr(UploadConfig, 'PRIVATE_UPLOAD_PATH', str(tmp_path))

    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtMeetingRecording, MtMinutes, MtTranscript, MtInsight, MtQaLog, MtActionItem):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    tables.tables['mt_minutes'].c.summary_md.type = Text()
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def detached_session(*, log_sql: bool = False) -> AsyncSession:
        return sessions()

    monkeypatch.setattr(DataSourceRegistry, 'session', detached_session)
    mock_cfg = AIConfigBundle(mode='mock', effective_mode='mock')
    monkeypatch.setattr(AIProviderFactory, 'load_config', AsyncMock(return_value=mock_cfg))
    monkeypatch.setattr(AIProviderFactory, 'get_llm', Mock(return_value=MockLLMProvider()))
    try:
        async with sessions() as session:
            yield session
    finally:
        await engine.dispose()


def test_recording_and_health_openapi_routes() -> None:
    app = FastAPI()
    app.include_router(config_controller)
    app.include_router(recording_controller)
    app.include_router(meeting_controller)
    paths = app.openapi()['paths']
    for required in (
        '/meeting/config/ai/health',
        '/meeting/recordings/import',
        '/meeting/recordings/{recording_id}/stream',
        '/meeting/recordings/{recording_id}',
        '/meeting/{meeting_id}/recordings',
        '/meeting/{meeting_id}/recordings/upload',
        '/meeting/{meeting_id}/recordings/reprocess',
        '/meeting/{meeting_id}/recordings/reprocess-status',
        '/meeting/{meeting_id}/transcripts/export',
        '/meeting/{meeting_id}/transcripts/speaker',
    ):
        assert required in paths, f'缺少接口路由: {required}'


@pytest.mark.asyncio
async def test_offline_import_multiple_recordings_and_reprocess(db: AsyncSession) -> None:
    wav1 = _make_wav_bytes(0.6)
    wav2 = _make_wav_bytes(0.8)

    imported = await RecordingService.import_recordings_as_meeting_services(
        db,
        files=[_make_upload('需求评审_上半场.wav', wav1), _make_upload('需求评审_下半场.wav', wav2)],
        title='Q3 需求评审离线录音',
        description='离线导入两段会议音频',
        operator_name='admin',
        host_user_id=1,
        host_user_name='管理员',
    )
    meeting_id = imported['meeting']['meetingId']
    assert imported['meeting']['title'] == 'Q3 需求评审离线录音'
    assert len(imported['recordings']) == 2
    assert all(r['transcribeStatus'] == 'pending' for r in imported['recordings'])
    assert imported['recordings'][0]['durationMs'] >= 500

    # 追加第三段录音
    extra = await RecordingService.upload_recordings_services(
        db,
        meeting_id,
        [_make_upload('需求评审_补充.wav', _make_wav_bytes(0.5))],
        operator_name='admin',
    )
    assert len(extra) == 1

    detail = await MeetingService.get_meeting_detail_services(db, meeting_id)
    assert detail.recording_count == 3
    assert detail.pending_recording_count == 3

    # 删除第三段录音并确认剩余 2 段
    await RecordingService.delete_recording_services(db, extra[0]['recordingId'], operator_name='admin')
    recs_after_del = await RecordingService.list_recordings_services(db, meeting_id)
    assert len(recs_after_del) == 2

    # 手动触发重新转写并汇总（同步等待完成）
    status = await RecordingService.reprocess_recordings_services(
        db,
        meeting_id,
        ReprocessRecordingsRequestModel(retranscribe_all=False, regenerate_minutes=True, background=False),
        operator_name='admin',
    )
    assert status['stage'] == 'completed', status
    assert status['completedRecordings'] == 2
    assert status['failedRecordings'] == 0
    assert status['transcriptCountAdded'] >= 6
    assert status['minutesGenerated'] is True
    assert status['minutesVersion'] == 1

    # 验证原始对话原文导出 & 说话人重命名
    rename_res = await RecordingService.rename_transcript_speaker_services(
        db,
        meeting_id,
        RenameTranscriptSpeakerRequestModel(old_speaker='说话人 1', new_speaker='产品经理'),
    )
    assert rename_res['updatedCount'] >= 1

    filename, txt_bytes = await RecordingService.export_transcripts_text_services(db, meeting_id)
    txt = txt_bytes.decode('utf-8')
    assert filename.endswith('_对话原文.txt')
    assert '产品经理：' in txt
    assert 'Q3 需求评审离线录音' in txt


@pytest.mark.asyncio
async def test_reprocess_blocked_when_cloud_service_unreachable(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    imported = await RecordingService.import_recordings_as_meeting_services(
        db,
        files=[_make_upload('断网录音.wav', _make_wav_bytes(0.5))],
        title='断网测试会议',
        operator_name='admin',
    )
    meeting_id = imported['meeting']['meetingId']

    monkeypatch.setattr(
        AIProviderFactory,
        'check_service_health',
        AsyncMock(
            return_value={
                'effectiveMode': 'cloud',
                'asrOk': False,
                'asrMessage': '连接超时',
                'llmOk': False,
                'llmMessage': '连接超时',
                'allOk': False,
            }
        ),
    )

    with pytest.raises(ServiceException) as exc_info:
        await RecordingService.reprocess_recordings_services(
            db,
            meeting_id,
            ReprocessRecordingsRequestModel(regenerate_minutes=True, background=False),
            operator_name='admin',
        )
    assert '语音识别服务当前不可达' in exc_info.value.message

    # 若语音恢复但大模型仍不可达 -> 同样拦截汇总，不生成假纪要
    monkeypatch.setattr(
        AIProviderFactory,
        'check_service_health',
        AsyncMock(
            return_value={
                'effectiveMode': 'cloud',
                'asrOk': True,
                'asrMessage': '正常',
                'llmOk': False,
                'llmMessage': 'LLM 超时',
                'allOk': False,
            }
        ),
    )
    with pytest.raises(ServiceException) as exc_info_llm:
        await RecordingService.reprocess_recordings_services(
            db,
            meeting_id,
            ReprocessRecordingsRequestModel(regenerate_minutes=True, background=False),
            operator_name='admin',
        )
    assert '大模型服务当前不可达' in exc_info_llm.value.message


@pytest.mark.asyncio
async def test_online_dual_track_recording_saves_multiple_segments_when_asr_down(db: AsyncSession) -> None:
    meeting = await MeetingDao.add_meeting_dao(db, {'title': '断网在线多段录音测试', 'status': '1'})
    await db.commit()
    meeting_id = meeting.meeting_id

    mgr = MeetingSessionManager()
    session = MeetingSession(meeting_id=meeting_id, asr_available=False, llm_available=False, recording_operator='admin')

    # 生成约 0.5 秒的 16kHz PCM16 音频帧（16000 字节）
    pcm_chunk = b'\x10\x00' * 8000

    # 第 1 段录音
    await mgr._write_recording_pcm(session, pcm_chunk, sample_rate=16000)
    seg1 = await mgr._finalize_recording_segment(session, broadcast=False)
    assert seg1 is not None
    assert seg1['transcribeStatus'] == 'pending'
    assert seg1['durationMs'] == 500

    # 第 2 段录音
    await mgr._write_recording_pcm(session, pcm_chunk * 2, sample_rate=16000)
    seg2 = await mgr._finalize_recording_segment(session, broadcast=False)
    assert seg2 is not None
    assert seg2['transcribeStatus'] == 'pending'
    assert seg2['durationMs'] == 1000

    recs = await RecordingService.list_recordings_services(db, meeting_id)
    assert len(recs) == 2
    assert all(r['sourceType'] == 'online_recording' for r in recs)

    # 结束会议时仅有待转写录音无逐字稿 -> 不应报错，也不应写入假纪要
    msg, end_data = await MeetingService.end_meeting_services(
        db,
        meeting_id,
        MeetingEndRequestModel(auto_generate_minutes=True),
        redis=None,  # type: ignore[arg-type]
        operator_name='admin',
    )
    assert end_data['status'] == '2'
    assert end_data['minutesId'] is None
    assert end_data['pendingRecordingCount'] == 2
    assert '重新转写并汇总' in msg


@pytest.mark.asyncio
async def test_whole_file_upload_rejects_other_users_meeting(db: AsyncSession) -> None:
    """整文件上传与分片上传同口径：仅创建者或主持人可写，越权返回 MEETING_ACCESS_DENIED。"""
    meeting = await MeetingDao.add_meeting_dao(
        db,
        {'title': 'alice 的会议', 'del_flag': '0', 'create_by': 'alice', 'update_by': 'alice', 'host_user_id': 7},
    )
    await db.commit()
    await db.refresh(meeting)
    meeting_id = meeting.meeting_id

    with pytest.raises(ServiceException) as denied:
        await RecordingService.upload_recordings_services(
            db,
            meeting_id,
            [_make_upload('越权.wav', _make_wav_bytes(0.3))],
            operator_name='bob',
            operator_user_id=9,
        )
    assert 'MEETING_ACCESS_DENIED' in str(denied.value.message)
    recs = await RecordingService.list_recordings_services(db, meeting_id)
    assert len(recs) == 0, '越权上传不得写入录音段'

    # 主持人可写
    allowed = await RecordingService.upload_recordings_services(
        db,
        meeting_id,
        [_make_upload('主持人上传.wav', _make_wav_bytes(0.3))],
        operator_name='bob',
        operator_user_id=7,
    )
    assert len(allowed) == 1

    # 创建者可写
    owner = await RecordingService.upload_recordings_services(
        db,
        meeting_id,
        [_make_upload('创建者上传.wav', _make_wav_bytes(0.3))],
        operator_name='alice',
        operator_user_id=1,
    )
    assert len(owner) == 1
    recs_after = await RecordingService.list_recordings_services(db, meeting_id)
    assert len(recs_after) == 2  # noqa: PLR2004
