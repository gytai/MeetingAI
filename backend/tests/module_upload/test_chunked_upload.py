"""
v0.2 桌面客户端分片上传协议（M1）单元测试。

覆盖：init 幂等（X-Idempotency-Key 与文件身份）、分片重复/乱序/哈希/片长、
complete 合并与转写唯一触发（重复 complete 不重复触发）、abort 清理、
500MB 超限 413、越权访问拒绝、五接口路由注册。
"""

import hashlib
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from exceptions.exception import ServiceException
from module_ai.offline_transcriber import resolve_recording_path
from module_meeting.controller.upload_controller import upload_controller
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtUploadChunk, MtUploadSession
from module_meeting.entity.vo.meeting_vo import (
    AbortUploadRequestModel,
    CompleteUploadRequestModel,
    InitUploadRequestModel,
)
from module_meeting.service import recording_service, upload_service
from module_meeting.service.upload_service import UPLOAD_CHUNK_SIZE, ChunkedUploadService
from utils.time_util import TimezoneUtil

CHUNK = UPLOAD_CHUNK_SIZE
_PATTERN = bytes(range(251))


def _fill(n: int) -> bytes:
    return (_PATTERN * (n // len(_PATTERN) + 1))[:n]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def _make_meeting(db: AsyncSession, title: str = '分片上传测试会议') -> int:
    meeting = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': title,
            'del_flag': '0',
            'create_by': 'alice',
            'update_by': 'alice',
        },
    )
    await db.commit()
    await db.refresh(meeting)
    return meeting.meeting_id


def _init_payload(
    size: int, *, sha: str | None = None, name: str = '周会.wav', local_id: str = 'rec_local_001'
) -> InitUploadRequestModel:
    return InitUploadRequestModel(
        local_recording_id=local_id,
        file_name=name,
        content_type=None,
        file_size=size,
        file_sha256=sha,
    )


# ========================== 路由注册 ==========================


def test_chunked_upload_routes_registered() -> None:
    app = FastAPI()
    app.include_router(upload_controller)
    paths = app.openapi()['paths']
    expected = {
        '/meeting/{meeting_id}/uploads/init': 'post',
        '/meeting/uploads/{upload_id}/chunks/{seq}': 'put',
        '/meeting/uploads/{upload_id}/chunks': 'get',
        '/meeting/uploads/{upload_id}/complete': 'post',
        '/meeting/uploads/{upload_id}/abort': 'post',
    }
    for path, method in expected.items():
        assert path in paths, f'缺少接口路由: {path}'
        assert method in paths[path], f'{path} 缺少 {method.upper()} 方法'


def test_max_file_constant_shared_with_whole_file_upload() -> None:
    """分片累计与整文件上传共用同一 500MB 常量。"""
    assert upload_service._MAX_AUDIO_FILE_BYTES == recording_service._MAX_AUDIO_FILE_BYTES == 500 * 1024 * 1024


# ========================== initUpload ==========================


@pytest.mark.asyncio
async def test_init_creates_session(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    size = CHUNK + 100
    result = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(size), operator_name='alice'
    )
    assert result['uploadId'].startswith('upl_')
    assert result['meetingId'] == meeting_id
    assert result['chunkSize'] == CHUNK
    assert result['totalChunks'] == 2  # noqa: PLR2004
    assert result['status'] == 'uploading'
    assert result['receivedChunks'] == []
    assert result['contentType'] == 'audio/wav'
    assert result['expiresAt']


@pytest.mark.asyncio
async def test_init_idempotency_key_reuses_session(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    payload = _init_payload(CHUNK + 100)
    first = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, payload, operator_name='alice', idempotency_key='local_mtg_001'
    )
    second = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, payload, operator_name='alice', idempotency_key='local_mtg_001'
    )
    assert second['uploadId'] == first['uploadId']
    assert second['meetingId'] == first['meetingId']
    # 不同键且不同文件身份 → 新会话
    other = await ChunkedUploadService.init_upload_services(
        data_session,
        meeting_id,
        _init_payload(CHUNK + 100, local_id='rec_local_002'),
        operator_name='alice',
        idempotency_key='local_mtg_002',
    )
    assert other['uploadId'] != first['uploadId']
    # 幂等键按账号隔离：bob 用同键不会命中 alice 的会话
    bob = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, payload, operator_name='bob', idempotency_key='local_mtg_001'
    )
    assert bob['uploadId'] != first['uploadId']


@pytest.mark.asyncio
async def test_init_reuses_active_session_by_file_identity(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    sha = _sha(b'full-file')
    first = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100, sha=sha), operator_name='alice'
    )
    second = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100, sha=sha), operator_name='alice'
    )
    assert second['uploadId'] == first['uploadId']
    # 不同文件身份 → 新会话
    third = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100, sha=_sha(b'other')), operator_name='alice'
    )
    assert third['uploadId'] != first['uploadId']


@pytest.mark.asyncio
async def test_init_validation_errors(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)

    with pytest.raises(ServiceException) as empty_exc:
        await ChunkedUploadService.init_upload_services(
            data_session, meeting_id, _init_payload(0), operator_name='alice'
        )
    assert 'EMPTY_FILE' in str(empty_exc.value.message)

    with pytest.raises(HTTPException) as large_exc:
        await ChunkedUploadService.init_upload_services(
            data_session, meeting_id, _init_payload(500 * 1024 * 1024 + 1), operator_name='alice'
        )
    assert large_exc.value.status_code == 413  # noqa: PLR2004
    assert 'FILE_TOO_LARGE' in str(large_exc.value.detail)

    with pytest.raises(ServiceException) as ext_exc:
        await ChunkedUploadService.init_upload_services(
            data_session, meeting_id, _init_payload(1024, name='录音.txt'), operator_name='alice'
        )
    assert 'UNSUPPORTED_MEDIA_TYPE' in str(ext_exc.value.message)

    with pytest.raises(ServiceException) as mime_exc:
        await ChunkedUploadService.init_upload_services(
            data_session,
            meeting_id,
            InitUploadRequestModel(
                local_recording_id='rec_local_001',
                file_name='周会.wav',
                content_type='audio/mpeg',
                file_size=1024,
                file_sha256=None,
            ),
            operator_name='alice',
        )
    assert 'UNSUPPORTED_MEDIA_TYPE' in str(mime_exc.value.message)

    with pytest.raises(ServiceException) as not_found:
        await ChunkedUploadService.init_upload_services(
            data_session, 999999, _init_payload(1024), operator_name='alice'
        )
    assert 'MEETING_NOT_FOUND' in str(not_found.value.message)


# ========================== uploadChunk / queryChunks ==========================


@pytest.mark.asyncio
async def test_chunk_put_query_and_out_of_order(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK + 100)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full), sha=_sha(full)), operator_name='alice'
    )
    upload_id = init['uploadId']

    c0, c1 = full[:CHUNK], full[CHUNK:]
    # 乱序：先传 seq 1 再传 seq 0
    r1 = await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 1, c1, chunk_sha256=_sha(c1), operator_name='alice'
    )
    assert r1['chunk']['seq'] == 1 and r1['chunk']['overwrote'] is False
    r0 = await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, c0, chunk_sha256=_sha(c0), operator_name='alice'
    )
    assert r0['chunk']['seq'] == 0

    query = await ChunkedUploadService.query_chunks_services(data_session, upload_id, operator_name='alice')
    seqs = [c['seq'] for c in query['receivedChunks']]
    assert seqs == [0, 1], 'queryChunks 必须按 seq 升序返回'
    assert query['receivedChunks'][0]['sha256'] == _sha(c0)
    assert query['receivedChunks'][1]['size'] == 100  # noqa: PLR2004
    assert query['status'] == 'uploading'


@pytest.mark.asyncio
async def test_chunk_duplicate_same_sha_is_idempotent(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK), operator_name='alice'
    )
    upload_id = init['uploadId']
    data = _fill(CHUNK)
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, data, chunk_sha256=_sha(data), operator_name='alice'
    )
    retry = await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, data, chunk_sha256=_sha(data), operator_name='alice'
    )
    assert retry['chunk']['overwrote'] is False
    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 1
    session = await data_session.get(MtUploadSession, upload_id)
    assert session.received_bytes == CHUNK


@pytest.mark.asyncio
async def test_chunk_retry_different_sha_overwrites(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK), operator_name='alice'
    )
    upload_id = init['uploadId']
    old = _fill(CHUNK)
    new = bytes([(i + 5) % 251 for i in range(CHUNK)])
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, old, chunk_sha256=_sha(old), operator_name='alice'
    )
    retry = await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, new, chunk_sha256=_sha(new), operator_name='alice'
    )
    assert retry['chunk']['overwrote'] is True
    assert retry['chunk']['sha256'] == _sha(new)
    row = (
        await data_session.execute(select(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id))
    ).scalars().first()
    assert row.sha256 == _sha(new)
    session = await data_session.get(MtUploadSession, upload_id)
    assert session.received_bytes == CHUNK, '覆盖不得改变累计字节'


@pytest.mark.asyncio
async def test_chunk_hash_mismatch_and_seq_and_size_errors(
    data_session: AsyncSession, upload_root: Path
) -> None:
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100), operator_name='alice'
    )
    upload_id = init['uploadId']
    data = _fill(CHUNK)

    with pytest.raises(ServiceException) as hash_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, data, chunk_sha256=_sha(b'wrong'), operator_name='alice'
        )
    assert 'CHUNK_HASH_MISMATCH' in str(hash_exc.value.message)

    with pytest.raises(ServiceException) as seq_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 2, data, chunk_sha256=_sha(data), operator_name='alice'
        )
    assert 'CHUNK_SEQ_OUT_OF_RANGE' in str(seq_exc.value.message)

    with pytest.raises(ServiceException) as size_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, b'abc', chunk_sha256=_sha(b'abc'), operator_name='alice'
        )
    assert 'CHUNK_SIZE_MISMATCH' in str(size_exc.value.message)


# ========================== completeUpload ==========================


@pytest.mark.asyncio
async def test_complete_merges_file_and_triggers_transcription_once(
    data_session: AsyncSession, upload_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK + 100)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full), sha=_sha(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    c0, c1 = full[:CHUNK], full[CHUNK:]
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, c0, chunk_sha256=_sha(c0), operator_name='alice'
    )
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 1, c1, chunk_sha256=_sha(c1), operator_name='alice'
    )

    # 记录真实触发次数：complete 必须真正按 reprocess 口径触发一次转写
    triggered_calls: list[tuple[int, list[int]]] = []

    async def _fake_reprocess(
        _db: AsyncSession,
        meeting_id_arg: int,
        request_model: object,
        *,
        operator_name: str = '',
    ) -> dict[str, object]:
        triggered_calls.append((meeting_id_arg, list(request_model.recording_ids or [])))
        return {'meetingId': meeting_id_arg, 'running': True}

    monkeypatch.setattr(
        recording_service.RecordingService,
        'reprocess_recordings_services',
        staticmethod(_fake_reprocess),
    )

    result = await ChunkedUploadService.complete_upload_services(
        data_session,
        upload_id,
        CompleteUploadRequestModel(
            meeting_id=meeting_id, file_sha256=_sha(full), total_chunks=2, total_bytes=len(full)
        ),
        operator_name='alice',
    )
    assert result['status'] == 'completed'
    assert result['transcriptionTriggered'] is True
    assert result['transcriptionJobId'].startswith('trn_')
    assert len(triggered_calls) == 1, '首次 complete 必须真正触发一次转写'
    assert triggered_calls[0] == (meeting_id, [result['recordingId']])

    # 合并文件与整文件上传同口径落为录音段
    rec = await MeetingDao.get_recording_by_id(data_session, result['recordingId'])
    assert rec is not None
    assert rec.meeting_id == meeting_id
    assert rec.transcribe_status == 'pending'
    assert rec.source_type == 'offline_import'
    assert rec.file_size == len(full)
    merged = resolve_recording_path(rec.file_path).read_bytes()
    assert merged == full

    # 分片记录已消费删除
    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 0

    # 重复 complete：同一 transcriptionJobId，不重复触发、不新增录音段
    again = await ChunkedUploadService.complete_upload_services(
        data_session,
        upload_id,
        CompleteUploadRequestModel(
            meeting_id=meeting_id, file_sha256=_sha(full), total_chunks=2, total_bytes=len(full)
        ),
        operator_name='alice',
    )
    assert again['transcriptionJobId'] == result['transcriptionJobId']
    assert again['transcriptionTriggered'] is False
    assert len(triggered_calls) == 1, '重复 complete 不得再次触发转写'
    recs = await MeetingDao.get_recordings_by_meeting(data_session, meeting_id)
    assert len(recs) == 1


@pytest.mark.asyncio
async def test_complete_concurrent_claim_allows_only_one_merge(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """并发 complete：只有抢到 completing 的一方才合并，另一方被拒绝且不产生第二条录音。"""
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK + 100)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full), sha=_sha(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, full[:CHUNK], chunk_sha256=_sha(full[:CHUNK]), operator_name='alice'
    )
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 1, full[CHUNK:], chunk_sha256=_sha(full[CHUNK:]), operator_name='alice'
    )

    # 模拟另一请求已抢到合并权且仍在进行（未超过崩溃残留阈值）
    session = await data_session.get(MtUploadSession, upload_id)
    session.status = 'completing'
    session.update_time = TimezoneUtil.utc_now()
    await data_session.commit()

    with pytest.raises(ServiceException) as exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=_sha(full), total_chunks=2, total_bytes=len(full)
            ),
            operator_name='alice',
        )
    assert 'UPLOAD_IN_PROGRESS' in str(exc.value.message)
    recs = await MeetingDao.get_recordings_by_meeting(data_session, meeting_id)
    assert len(recs) == 0, '未抢到合并权不得写入录音段'

    # 合并进行中的会话同样拒绝继续传分片与中止，避免破坏正在合并的文件
    with pytest.raises(ServiceException) as chunk_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, full[:CHUNK], chunk_sha256=_sha(full[:CHUNK]), operator_name='alice'
        )
    assert 'UPLOAD_IN_PROGRESS' in str(chunk_exc.value.message)
    with pytest.raises(ServiceException) as abort_exc:
        await ChunkedUploadService.abort_upload_services(
            data_session, upload_id, AbortUploadRequestModel(meeting_id=meeting_id), operator_name='alice'
        )
    assert 'UPLOAD_IN_PROGRESS' in str(abort_exc.value.message)


@pytest.mark.asyncio
async def test_complete_failure_releases_claim_and_keeps_chunks(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """合并失败必须把会话放回 uploading 并保留分片，客户端可 query 后重试。"""
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK + 100)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, full[:CHUNK], chunk_sha256=_sha(full[:CHUNK]), operator_name='alice'
    )
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 1, full[CHUNK:], chunk_sha256=_sha(full[CHUNK:]), operator_name='alice'
    )

    with pytest.raises(ServiceException):
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=_sha(b'wrong'), total_chunks=2, total_bytes=len(full)
            ),
            operator_name='alice',
        )

    session = await data_session.get(MtUploadSession, upload_id)
    await data_session.refresh(session)
    assert session.status == 'uploading', '合并失败必须释放合并权'
    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 2, '失败不得删除分片记录'  # noqa: PLR2004
    query = await ChunkedUploadService.query_chunks_services(data_session, upload_id, operator_name='alice')
    assert [c['seq'] for c in query['receivedChunks']] == [0, 1]


@pytest.mark.asyncio
async def test_complete_transcription_failure_does_not_rollback_merge(
    data_session: AsyncSession, upload_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """转写触发失败（如语音服务不可达）不得回滚已完成的合并，录音保持 pending。"""
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full), sha=_sha(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, full, chunk_sha256=_sha(full), operator_name='alice'
    )

    async def _failing_reprocess(
        _db: AsyncSession,
        _meeting_id: int,
        _request_model: object,
        *,
        operator_name: str = '',
    ) -> dict[str, object]:
        raise ServiceException(message='语音识别服务当前不可达')

    monkeypatch.setattr(
        recording_service.RecordingService,
        'reprocess_recordings_services',
        staticmethod(_failing_reprocess),
    )

    result = await ChunkedUploadService.complete_upload_services(
        data_session,
        upload_id,
        CompleteUploadRequestModel(
            meeting_id=meeting_id, file_sha256=_sha(full), total_chunks=1, total_bytes=len(full)
        ),
        operator_name='alice',
    )
    assert result['status'] == 'completed'
    assert result['transcriptionTriggered'] is False
    assert '不可达' in result['transcriptionMessage']
    session = await data_session.get(MtUploadSession, upload_id)
    await data_session.refresh(session)
    assert session.status == 'completed'
    rec = await MeetingDao.get_recording_by_id(data_session, result['recordingId'])
    assert rec is not None
    assert rec.transcribe_status == 'pending'


@pytest.mark.asyncio
async def test_complete_errors_missing_chunk_and_hash_mismatch(
    data_session: AsyncSession, upload_root: Path
) -> None:
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK + 100)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, full[:CHUNK], chunk_sha256=_sha(full[:CHUNK]), operator_name='alice'
    )

    with pytest.raises(ServiceException) as inc_exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=None, total_chunks=2, total_bytes=len(full)
            ),
            operator_name='alice',
        )
    assert 'UPLOAD_INCOMPLETE' in str(inc_exc.value.message)

    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 1, full[CHUNK:], chunk_sha256=_sha(full[CHUNK:]), operator_name='alice'
    )
    with pytest.raises(ServiceException) as hash_exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=_sha(b'different'), total_chunks=2, total_bytes=len(full)
            ),
            operator_name='alice',
        )
    assert 'FILE_HASH_MISMATCH' in str(hash_exc.value.message)
    session = await data_session.get(MtUploadSession, upload_id)
    assert session.status == 'uploading', '哈希失败不得把会话标为完成'


# ========================== abortUpload ==========================


@pytest.mark.asyncio
async def test_abort_cleans_chunks_and_is_idempotent(data_session: AsyncSession, upload_root: Path) -> None:
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100), operator_name='alice'
    )
    upload_id = init['uploadId']
    data = _fill(CHUNK)
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, data, chunk_sha256=_sha(data), operator_name='alice'
    )
    chunk_path = (
        await data_session.execute(select(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id))
    ).scalars().first().storage_path
    assert resolve_recording_path(chunk_path).is_file()

    result = await ChunkedUploadService.abort_upload_services(
        data_session, upload_id, AbortUploadRequestModel(meeting_id=meeting_id, reason='user_cancelled'),
        operator_name='alice',
    )
    assert result['status'] == 'aborted'
    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 0
    assert not resolve_recording_path(chunk_path).exists()

    # 重复 abort 幂等成功
    again = await ChunkedUploadService.abort_upload_services(
        data_session, upload_id, AbortUploadRequestModel(meeting_id=meeting_id), operator_name='alice'
    )
    assert again['status'] == 'aborted'

    # 已完成会话 abort 拒绝
    init2 = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK), operator_name='alice'
    )
    await ChunkedUploadService.upload_chunk_services(
        data_session, init2['uploadId'], 0, _fill(CHUNK), chunk_sha256=_sha(_fill(CHUNK)), operator_name='alice'
    )
    await ChunkedUploadService.complete_upload_services(
        data_session,
        init2['uploadId'],
        CompleteUploadRequestModel(meeting_id=meeting_id, file_sha256=None, total_chunks=1, total_bytes=CHUNK),
        operator_name='alice',
    )
    with pytest.raises(ServiceException) as done_exc:
        await ChunkedUploadService.abort_upload_services(
            data_session, init2['uploadId'], AbortUploadRequestModel(meeting_id=meeting_id), operator_name='alice'
        )
    assert 'UPLOAD_ALREADY_COMPLETED' in str(done_exc.value.message)


# ========================== 越权 ==========================


@pytest.mark.asyncio
async def test_cross_user_access_denied(data_session: AsyncSession, upload_root: Path) -> None:
    """越权 0：非创建者对同一 uploadId 的分片/查询/完成/中止全部拒绝。"""
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100), operator_name='alice'
    )
    upload_id = init['uploadId']

    with pytest.raises(ServiceException) as chunk_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, _fill(CHUNK), chunk_sha256=_sha(_fill(CHUNK)), operator_name='bob'
        )
    assert '无权操作该上传会话' in str(chunk_exc.value.message)

    with pytest.raises(ServiceException) as query_exc:
        await ChunkedUploadService.query_chunks_services(data_session, upload_id, operator_name='bob')
    assert '无权操作该上传会话' in str(query_exc.value.message)

    with pytest.raises(ServiceException) as complete_exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(meeting_id=meeting_id, file_sha256=None, total_chunks=2, total_bytes=CHUNK + 100),
            operator_name='bob',
        )
    assert '无权操作该上传会话' in str(complete_exc.value.message)

    with pytest.raises(ServiceException) as abort_exc:
        await ChunkedUploadService.abort_upload_services(
            data_session, upload_id, AbortUploadRequestModel(meeting_id=meeting_id), operator_name='bob'
        )
    assert '无权操作该上传会话' in str(abort_exc.value.message)
