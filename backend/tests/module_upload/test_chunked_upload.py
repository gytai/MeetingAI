"""
v0.2 桌面客户端分片上传协议（M1）单元测试。

覆盖：init 幂等（X-Idempotency-Key 与文件身份）、跨会议/跨 payload 幂等键冲突、
并发同键 init 唯一约束、会议归属越权、分片重复/乱序/哈希/片长、最后一片长度上限、
413 不留磁盘残留、会话过期 410、complete 合并与转写唯一触发（重复 complete 不重复触发）、
合并前逐片摘要复核、整文件 SHA-256 必填、abort meetingId 校验与清理、
X-Meeting-Id 交叉校验、越权访问拒绝、五接口路由注册。
"""

import hashlib
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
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
_MAX_BYTES = 500 * 1024 * 1024


def _fill(n: int) -> bytes:
    return (_PATTERN * (n // len(_PATTERN) + 1))[:n]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def _make_meeting(
    db: AsyncSession,
    title: str = '分片上传测试会议',
    *,
    create_by: str = 'alice',
    host_user_id: int | None = None,
) -> int:
    meeting = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': title,
            'del_flag': '0',
            'create_by': create_by,
            'update_by': create_by,
            'host_user_id': host_user_id,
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
    # 幂等键按账号隔离：bob 在自己的会议上用同键不会命中 alice 的会话
    bob_meeting = await _make_meeting(data_session, 'bob 的会议', create_by='bob')
    bob = await ChunkedUploadService.init_upload_services(
        data_session, bob_meeting, payload, operator_name='bob', idempotency_key='local_mtg_001'
    )
    assert bob['uploadId'] != first['uploadId']
    assert bob['meetingId'] == bob_meeting


@pytest.mark.asyncio
async def test_init_idempotency_key_conflicts(data_session: AsyncSession, upload_root: Path) -> None:
    """同键跨会议或 payload 不一致必须显式冲突，不能静默返回旧会话。"""
    meeting_a = await _make_meeting(data_session, '会议A')
    meeting_b = await _make_meeting(data_session, '会议B')
    first = await ChunkedUploadService.init_upload_services(
        data_session, meeting_a, _init_payload(CHUNK + 100), operator_name='alice', idempotency_key='same-key'
    )

    # 同键跨会议
    with pytest.raises(ServiceException) as cross_exc:
        await ChunkedUploadService.init_upload_services(
            data_session, meeting_b, _init_payload(CHUNK + 100), operator_name='alice', idempotency_key='same-key'
        )
    assert 'IDEMPOTENCY_KEY_CONFLICT' in str(cross_exc.value.message)
    assert '不能用于会议' in str(cross_exc.value.message)

    # 同键同会议但 fileSize 不同
    with pytest.raises(ServiceException) as size_exc:
        await ChunkedUploadService.init_upload_services(
            data_session, meeting_a, _init_payload(CHUNK * 5), operator_name='alice', idempotency_key='same-key'
        )
    assert 'IDEMPOTENCY_KEY_CONFLICT' in str(size_exc.value.message)

    # 同键同会议但 localRecordingId 不同
    with pytest.raises(ServiceException) as local_exc:
        await ChunkedUploadService.init_upload_services(
            data_session,
            meeting_a,
            _init_payload(CHUNK + 100, local_id='rec_local_999'),
            operator_name='alice',
            idempotency_key='same-key',
        )
    assert 'IDEMPOTENCY_KEY_CONFLICT' in str(local_exc.value.message)

    # 冲突不得产生新会话
    rows = await data_session.execute(select(func.count()).select_from(MtUploadSession))
    assert rows.scalar_one() == 1
    assert first['meetingId'] == meeting_a


@pytest.mark.asyncio
async def test_init_concurrent_same_key_creates_single_session(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """并发同键 init：唯一约束拦截后回读已提交会话，不产生第二个 uploadId。"""
    meeting_id = await _make_meeting(data_session)
    payload = _init_payload(CHUNK + 100)

    first = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, payload, operator_name='alice', idempotency_key='concurrent-key'
    )
    # 模拟并发：绕过前置查询直接插入同键会话，必须被唯一约束拦截
    duplicate = MtUploadSession(
        upload_id='upl_duplicate',
        meeting_id=meeting_id,
        local_recording_id=payload.local_recording_id,
        file_name=payload.file_name,
        content_type='audio/wav',
        file_size=payload.file_size,
        chunk_size=CHUNK,
        total_chunks=2,
        received_bytes=0,
        status='uploading',
        idempotency_key='concurrent-key',
        expires_at=TimezoneUtil.utc_now() + upload_service.UPLOAD_SESSION_TTL,
        create_by='alice',
        update_by='alice',
    )
    data_session.add(duplicate)
    with pytest.raises(IntegrityError):
        await data_session.commit()
    await data_session.rollback()

    # 回读已提交会话，仍然只有一个 uploadId
    again = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, payload, operator_name='alice', idempotency_key='concurrent-key'
    )
    assert again['uploadId'] == first['uploadId']
    rows = await data_session.execute(select(func.count()).select_from(MtUploadSession))
    assert rows.scalar_one() == 1


@pytest.mark.asyncio
async def test_init_rejects_writing_to_other_users_meeting(data_session: AsyncSession, upload_root: Path) -> None:
    """越权 0：非创建者且非主持人不得向他人会议 init，init 拒绝后分片与完成自然无法落在该会议。"""
    alice_meeting = await _make_meeting(data_session, 'alice 的会议')
    host_meeting = await _make_meeting(data_session, '主持人会议', create_by='alice', host_user_id=42)

    with pytest.raises(ServiceException) as denied:
        await ChunkedUploadService.init_upload_services(
            data_session, alice_meeting, _init_payload(CHUNK + 100), operator_name='bob'
        )
    assert 'MEETING_ACCESS_DENIED' in str(denied.value.message)

    # 主持人可写
    allowed = await ChunkedUploadService.init_upload_services(
        data_session, host_meeting, _init_payload(CHUNK + 100), operator_name='bob', operator_user_id=42
    )
    assert allowed['meetingId'] == host_meeting

    rows = await data_session.execute(select(func.count()).select_from(MtUploadSession))
    assert rows.scalar_one() == 1, '越权 init 不得创建会话'


@pytest.mark.asyncio
async def test_expired_session_rejected_everywhere(data_session: AsyncSession, upload_root: Path) -> None:
    """过期会话在分片/查询/完成/中止全部返回 410 UPLOAD_EXPIRED，不得复用旧 uploadId。"""
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK), operator_name='alice'
    )
    upload_id = init['uploadId']
    session = await data_session.get(MtUploadSession, upload_id)
    session.expires_at = TimezoneUtil.utc_now() - timedelta(days=1)
    await data_session.commit()

    with pytest.raises(HTTPException) as chunk_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, _fill(CHUNK), chunk_sha256=_sha(_fill(CHUNK)), operator_name='alice'
        )
    assert chunk_exc.value.status_code == 410  # noqa: PLR2004
    assert 'UPLOAD_EXPIRED' in str(chunk_exc.value.detail)

    with pytest.raises(HTTPException) as query_exc:
        await ChunkedUploadService.query_chunks_services(data_session, upload_id, operator_name='alice')
    assert query_exc.value.status_code == 410  # noqa: PLR2004

    with pytest.raises(HTTPException) as complete_exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=_sha(_fill(CHUNK)), total_chunks=1, total_bytes=CHUNK
            ),
            operator_name='alice',
        )
    assert complete_exc.value.status_code == 410  # noqa: PLR2004

    with pytest.raises(HTTPException) as abort_exc:
        await ChunkedUploadService.abort_upload_services(
            data_session, upload_id, AbortUploadRequestModel(meeting_id=meeting_id), operator_name='alice'
        )
    assert abort_exc.value.status_code == 410  # noqa: PLR2004


@pytest.mark.asyncio
async def test_expired_session_can_be_rebuilt_and_old_upload_id_stays_410(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """过期后保留原件并新建 uploadId：同键重建、不带键、同 localRecordingId+fileSha256 三种方式都要成功。"""
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK)
    sha = _sha(full)

    # 方式一：同键重建
    first = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK, sha=sha), operator_name='alice', idempotency_key='rebuild-key'
    )
    old_upload_id = first['uploadId']
    session = await data_session.get(MtUploadSession, old_upload_id)
    session.expires_at = TimezoneUtil.utc_now() - timedelta(days=1)
    await data_session.commit()

    rebuilt = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK, sha=sha), operator_name='alice', idempotency_key='rebuild-key'
    )
    assert rebuilt['uploadId'] != old_upload_id, '过期后必须拿到新的 uploadId'

    # 旧 uploadId 仍然 410，不能复用
    with pytest.raises(HTTPException) as old_exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, old_upload_id, 0, full, chunk_sha256=sha, operator_name='alice'
        )
    assert old_exc.value.status_code == 410  # noqa: PLR2004
    old_session = await data_session.get(MtUploadSession, old_upload_id)
    await data_session.refresh(old_session)
    assert old_session.status == 'expired'
    assert old_session.idempotency_key is None, '过期会话必须释放幂等键占用'

    # 新会话可以完整走完上传
    await ChunkedUploadService.upload_chunk_services(
        data_session, rebuilt['uploadId'], 0, full, chunk_sha256=sha, operator_name='alice'
    )
    done = await ChunkedUploadService.complete_upload_services(
        data_session,
        rebuilt['uploadId'],
        CompleteUploadRequestModel(meeting_id=meeting_id, file_sha256=sha, total_chunks=1, total_bytes=CHUNK),
        operator_name='alice',
    )
    assert done['status'] == 'completed'

    # 方式二：不带键，同文件身份重建
    second = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK, sha=sha), operator_name='alice'
    )
    second_session = await data_session.get(MtUploadSession, second['uploadId'])
    second_session.expires_at = TimezoneUtil.utc_now() - timedelta(days=1)
    await data_session.commit()
    rebuilt_no_key = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK, sha=sha), operator_name='alice'
    )
    assert rebuilt_no_key['uploadId'] != second['uploadId']

    # 方式三：换新键但同 localRecordingId + fileSha256
    third = await ChunkedUploadService.init_upload_services(
        data_session,
        meeting_id,
        _init_payload(CHUNK, sha=sha, local_id='rec_local_777'),
        operator_name='alice',
        idempotency_key='third-key',
    )
    third_session = await data_session.get(MtUploadSession, third['uploadId'])
    third_session.expires_at = TimezoneUtil.utc_now() - timedelta(days=1)
    await data_session.commit()
    rebuilt_new_key = await ChunkedUploadService.init_upload_services(
        data_session,
        meeting_id,
        _init_payload(CHUNK, sha=sha, local_id='rec_local_777'),
        operator_name='alice',
        idempotency_key='fourth-key',
    )
    assert rebuilt_new_key['uploadId'] != third['uploadId']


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


@pytest.mark.asyncio
async def test_last_chunk_size_capped_by_declared_file_size(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """最后一片不得超过 fileSize - seq*chunkSize，声明小文件不能落盘大请求。"""
    meeting_id = await _make_meeting(data_session)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(1024), operator_name='alice'
    )
    upload_id = init['uploadId']
    oversized = _fill(64 * 1024 * 1024)

    with pytest.raises(ServiceException) as exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, oversized, chunk_sha256=_sha(oversized), operator_name='alice'
        )
    assert 'CHUNK_SIZE_MISMATCH' in str(exc.value.message)
    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 0, '超长最后一片不得落盘'
    session = await data_session.get(MtUploadSession, upload_id)
    await data_session.refresh(session)
    assert session.received_bytes == 0


@pytest.mark.asyncio
async def test_chunk_quota_exceeded_leaves_no_disk_residue(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """413 必须先判配额再落盘，磁盘不留残留、数据库不记分片行。"""
    meeting_id = await _make_meeting(data_session)
    # 声明 500MB（125 片），逐片上传后累计超限的那一片必须被拒绝且不落盘
    file_size = 500 * 1024 * 1024
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(file_size), operator_name='alice'
    )
    upload_id = init['uploadId']
    data = _fill(CHUNK)

    # 直接把会话累计字节调到接近上限，再传一片即超限
    session = await data_session.get(MtUploadSession, upload_id)
    session.received_bytes = _MAX_BYTES
    await data_session.commit()

    with pytest.raises(HTTPException) as exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session, upload_id, 0, data, chunk_sha256=_sha(data), operator_name='alice'
        )
    assert exc.value.status_code == 413  # noqa: PLR2004
    assert 'FILE_TOO_LARGE' in str(exc.value.detail)

    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 0, '413 不得写入分片行'
    chunk_dir = upload_root / str(meeting_id) / 'uploads' / upload_id
    assert not chunk_dir.exists() or not list(chunk_dir.glob('*.chunk')), '413 不得留下分片文件'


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


@pytest.mark.asyncio
async def test_complete_requires_whole_file_sha256(data_session: AsyncSession, upload_root: Path) -> None:
    """整文件 SHA-256 必填：init 与 complete 都不提供时不允许跳过整文件校验。"""
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, full, chunk_sha256=_sha(full), operator_name='alice'
    )

    with pytest.raises(ServiceException) as exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=None, total_chunks=1, total_bytes=len(full)
            ),
            operator_name='alice',
        )
    assert 'FILE_HASH_REQUIRED' in str(exc.value.message)
    session = await data_session.get(MtUploadSession, upload_id)
    await data_session.refresh(session)
    assert session.status == 'uploading', '缺整文件摘要不得完成会话'
    recs = await MeetingDao.get_recordings_by_meeting(data_session, meeting_id)
    assert len(recs) == 0, '缺整文件摘要不得写入录音段'


@pytest.mark.asyncio
async def test_complete_reverifies_chunk_digest_and_missing_file(
    data_session: AsyncSession, upload_root: Path
) -> None:
    """合并前逐片重算摘要：磁盘分片被篡改或缺失必须拒绝，不能静默合并。"""
    meeting_id = await _make_meeting(data_session)
    full = _fill(CHUNK)
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(len(full), sha=_sha(full)), operator_name='alice'
    )
    upload_id = init['uploadId']
    await ChunkedUploadService.upload_chunk_services(
        data_session, upload_id, 0, full, chunk_sha256=_sha(full), operator_name='alice'
    )
    row = (
        await data_session.execute(select(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id))
    ).scalars().first()
    chunk_file = resolve_recording_path(row.storage_path)

    # 篡改磁盘上的分片字节
    tampered = bytearray(full)
    tampered[0] = (tampered[0] + 1) % 256
    chunk_file.write_bytes(bytes(tampered))
    with pytest.raises(ServiceException) as tamper_exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=_sha(full), total_chunks=1, total_bytes=len(full)
            ),
            operator_name='alice',
        )
    assert 'CHUNK_HASH_MISMATCH' in str(tamper_exc.value.message)

    # 恢复正确内容后删除分片文件
    chunk_file.write_bytes(full)
    chunk_file.unlink()
    with pytest.raises(ServiceException) as missing_exc:
        await ChunkedUploadService.complete_upload_services(
            data_session,
            upload_id,
            CompleteUploadRequestModel(
                meeting_id=meeting_id, file_sha256=_sha(full), total_chunks=1, total_bytes=len(full)
            ),
            operator_name='alice',
        )
    assert 'UPLOAD_INCOMPLETE' in str(missing_exc.value.message)
    session = await data_session.get(MtUploadSession, upload_id)
    await data_session.refresh(session)
    assert session.status == 'uploading'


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
        data_session, meeting_id, _init_payload(CHUNK, sha=_sha(_fill(CHUNK))), operator_name='alice'
    )
    await ChunkedUploadService.upload_chunk_services(
        data_session, init2['uploadId'], 0, _fill(CHUNK), chunk_sha256=_sha(_fill(CHUNK)), operator_name='alice'
    )
    await ChunkedUploadService.complete_upload_services(
        data_session,
        init2['uploadId'],
        CompleteUploadRequestModel(
            meeting_id=meeting_id, file_sha256=_sha(_fill(CHUNK)), total_chunks=1, total_bytes=CHUNK
        ),
        operator_name='alice',
    )
    with pytest.raises(ServiceException) as done_exc:
        await ChunkedUploadService.abort_upload_services(
            data_session, init2['uploadId'], AbortUploadRequestModel(meeting_id=meeting_id), operator_name='alice'
        )
    assert 'UPLOAD_ALREADY_COMPLETED' in str(done_exc.value.message)


@pytest.mark.asyncio
async def test_abort_rejects_mismatched_meeting_id(data_session: AsyncSession, upload_root: Path) -> None:
    """Abort 必须校验 meetingId 与会话归属一致。"""
    meeting_id = await _make_meeting(data_session)
    other_meeting = await _make_meeting(data_session, '另一个会议')
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100), operator_name='alice'
    )

    with pytest.raises(ServiceException) as exc:
        await ChunkedUploadService.abort_upload_services(
            data_session, init['uploadId'], AbortUploadRequestModel(meeting_id=other_meeting), operator_name='alice'
        )
    assert 'MEETING_ID_MISMATCH' in str(exc.value.message)
    session = await data_session.get(MtUploadSession, init['uploadId'])
    await data_session.refresh(session)
    assert session.status == 'uploading', '错会议 abort 不得改变会话状态'


@pytest.mark.asyncio
async def test_chunk_rejects_mismatched_meeting_id_header(data_session: AsyncSession, upload_root: Path) -> None:
    """UploadChunk 读取 X-Meeting-Id 并与会话归属交叉校验。"""
    meeting_id = await _make_meeting(data_session)
    other_meeting = await _make_meeting(data_session, '另一个会议')
    init = await ChunkedUploadService.init_upload_services(
        data_session, meeting_id, _init_payload(CHUNK + 100), operator_name='alice'
    )
    data = _fill(CHUNK)

    with pytest.raises(ServiceException) as exc:
        await ChunkedUploadService.upload_chunk_services(
            data_session,
            init['uploadId'],
            0,
            data,
            chunk_sha256=_sha(data),
            operator_name='alice',
            meeting_id_header=other_meeting,
        )
    assert 'MEETING_ID_MISMATCH' in str(exc.value.message)
    rows = await data_session.execute(select(func.count()).select_from(MtUploadChunk))
    assert rows.scalar_one() == 0, '错会议头不得落盘分片'

    # 一致的 X-Meeting-Id 正常通过
    ok = await ChunkedUploadService.upload_chunk_services(
        data_session,
        init['uploadId'],
        0,
        data,
        chunk_sha256=_sha(data),
        operator_name='alice',
        meeting_id_header=meeting_id,
    )
    assert ok['chunk']['seq'] == 0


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
