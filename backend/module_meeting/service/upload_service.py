"""
v0.2 桌面客户端分片上传协议服务层（M1）。

实现协议 docs/desktop-client-upload-protocol.md 第 5 节的五个接口：
initUpload / uploadChunk / queryChunks / completeUpload / abortUpload。

设计要点：
- 会话存 mt_upload_session，分片按 (uploadId, seq) 唯一存 mt_upload_chunk，分片字节落盘；
- 分片哈希（X-Chunk-SHA256）先校验后落盘；相同摘要重试幂等成功，摘要不同的重试覆盖旧片；
- initUpload 校验会议归属（创建者或主持人），越权直接 MEETING_ACCESS_DENIED，后续分片/完成自然无法落在他人会议；
- initUpload 幂等：X-Idempotency-Key（同账号唯一约束）或 meetingId+localRecordingId+fileSha256 命中活跃会话即复用；
  同键跨会议或 payload 不一致返回 IDEMPOTENCY_KEY_CONFLICT，不静默返回旧会话；
- 单文件 500MB 上限与整文件上传共用 recording_service 的同一常量，超限返回 HTTP 413；
  分片先判累计配额再落盘，413 不留磁盘残留；
- 会话过期（expires_at）后 init/chunk/query/complete/abort 一律返回 410 UPLOAD_EXPIRED，不得复用旧 uploadId；
- complete 按序合并分片为单文件（与整文件上传同口径写入 mt_meeting_recording，transcribe_status=pending），
  合并前逐片重算 SHA-256 复核，分片缺失返回 UPLOAD_INCOMPLETE；整文件 SHA-256 必填；
  会话本身即唯一转写触发记录（upload_id 主键 + transcription_job_id），重复 complete 返回同一
  transcriptionJobId，不重复触发转写；
- complete 先用条件 UPDATE 原子抢占（uploading -> completing），并发 complete 只有一方进入合并，
  另一方返回 UPLOAD_IN_PROGRESS 或已完成结果；合并失败时把会话放回 uploading，客户端可 query 后重试；
- 合并成功后按现有 reprocess 口径真正触发一次后台转写（同一会议已有转写任务时不重复触发）；
- abort 校验 meetingId 与会话一致；已完成会话 abort 返回 UPLOAD_ALREADY_COMPLETED；重复 abort 幂等成功。
"""

from __future__ import annotations

import hashlib
import math
import uuid
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.exc import IntegrityError

from exceptions.exception import ServiceException
from module_ai.offline_transcriber import (
    ALLOWED_AUDIO_EXTENSIONS,
    allocate_recording_path,
    get_recordings_root_dir,
    guess_audio_mime,
    probe_audio_duration_ms,
    resolve_recording_path,
)
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtUploadChunk, MtUploadSession
from module_meeting.service.meeting_access import assert_meeting_writable
from module_meeting.service.recording_service import _MAX_AUDIO_FILE_BYTES  # 与整文件上传共用同一 500MB 常量
from utils.log_util import logger
from utils.time_util import TimezoneUtil

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from module_meeting.entity.vo.meeting_vo import (
        AbortUploadRequestModel,
        CompleteUploadRequestModel,
        InitUploadRequestModel,
    )

UPLOAD_CHUNK_SIZE = 4 * 1024 * 1024  # 协议固定 4MB 分片，最后一片可以更小
UPLOAD_SESSION_TTL = timedelta(days=7)  # 会话过期时间（协议示例 7 天）
COMPLETING_CLAIM_TTL = timedelta(minutes=30)  # completing 抢占超过该时长视为崩溃残留，允许重新抢占
_HTTP_413 = 413
_HTTP_410 = 410


class ChunkedUploadService:
    """桌面客户端分片上传会话、分片、合并与转写唯一触发服务。"""

    # ========================== 内部工具 ==========================

    @staticmethod
    def _chunk_paths(meeting_id: int, upload_id: str, seq: int) -> tuple[str, Path]:
        """计算分片字节的相对存储路径与绝对路径（不落库文件名，仅按 seq 编号）。"""
        root = get_recordings_root_dir()
        rel_path = f'meeting_recordings/{meeting_id}/uploads/{upload_id}/{seq:08d}.chunk'
        return rel_path, root / str(meeting_id) / 'uploads' / upload_id / f'{seq:08d}.chunk'

    @staticmethod
    def _session_payload(session: MtUploadSession, received_chunks: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            'uploadId': session.upload_id,
            'meetingId': session.meeting_id,
            'localRecordingId': session.local_recording_id,
            'fileName': session.file_name,
            'contentType': session.content_type,
            'fileSize': session.file_size,
            'fileSha256': session.file_sha256,
            'chunkSize': session.chunk_size,
            'totalChunks': session.total_chunks,
            'receivedBytes': session.received_bytes,
            'status': session.status,
            'expiresAt': TimezoneUtil.format_rfc3339(session.expires_at) if session.expires_at else None,
            'receivedChunks': received_chunks,
        }

    @staticmethod
    def _chunk_row_payload(row: MtUploadChunk) -> dict[str, Any]:
        return {
            'seq': row.seq,
            'size': row.size,
            'sha256': row.sha256,
            'receivedAt': TimezoneUtil.format_rfc3339(row.create_time) if row.create_time else None,
        }

    @classmethod
    async def _get_owned_session(cls, query_db: AsyncSession, upload_id: str, operator_name: str) -> MtUploadSession:
        """按 uploadId 取会话并校验归属；不存在或越权都拒绝（不泄露他人会话）。"""
        session = await query_db.get(MtUploadSession, upload_id)
        if session is None:
            raise ServiceException(message='上传会话不存在或已被删除')
        if (session.create_by or '') != (operator_name or ''):
            raise ServiceException(message='无权操作该上传会话')
        return session

    @staticmethod
    def _is_expired(session: MtUploadSession) -> bool:
        """
        判断会话是否已过期（含已被显式标记为 expired 的旧会话）。

        :param session: 上传会话
        :return: 是否过期
        """
        if session.status == 'expired':
            return True
        return session.expires_at is not None and session.expires_at <= TimezoneUtil.utc_now()

    @staticmethod
    def _assert_not_expired(session: MtUploadSession) -> None:
        """
        会话过期后一律拒绝，客户端必须保留本地原件并新建 uploadId，不能复用旧会话。

        :param session: 上传会话
        :raises HTTPException: 会话已过期（410 UPLOAD_EXPIRED）
        """
        if ChunkedUploadService._is_expired(session):
            raise HTTPException(
                status_code=_HTTP_410,
                detail='UPLOAD_EXPIRED：上传会话已过期，请保留本地原件并新建上传会话，不能复用旧 uploadId',
            )

    @classmethod
    async def _expire_session(cls, query_db: AsyncSession, session: MtUploadSession, operator_name: str) -> None:
        """
        把已过期的旧会话标记为 expired 并释放幂等键占用，允许同键或同文件身份重建新会话。

        旧 uploadId 仍然保留（分片与元数据不删除），后续对其调用一律返回 410 UPLOAD_EXPIRED。

        :param query_db: 异步数据库会话
        :param session: 已过期的会话
        :param operator_name: 操作账号
        """
        session.status = 'expired'
        # 释放 (create_by, idempotency_key) 唯一约束占用，否则同键无法新建会话
        session.idempotency_key = None
        session.update_by = (operator_name or '')[:64]
        await query_db.commit()

    @classmethod
    async def _get_uploading_session(
        cls, query_db: AsyncSession, upload_id: str, operator_name: str
    ) -> MtUploadSession:
        """取处于 uploading 状态的会话（分片上传与查询用）。"""
        session = await cls._get_owned_session(query_db, upload_id, operator_name)
        cls._assert_not_expired(session)
        if session.status == 'completed':
            raise ServiceException(message='UPLOAD_ALREADY_COMPLETED：上传会话已完成，不能继续上传分片')
        if session.status == 'aborted':
            raise ServiceException(message='上传会话已中止，请新建会话后重新上传')
        if session.status == 'completing':
            raise ServiceException(message='UPLOAD_IN_PROGRESS：上传会话正在合并，暂不能上传分片')
        return session

    @classmethod
    async def _claim_completing(cls, query_db: AsyncSession, upload_id: str, operator_name: str) -> bool:
        """
        原子抢占合并权：只有把会话从 uploading 改成 completing 的那一次请求才允许合并。

        并发 complete 时数据库行锁保证只有一方 rowcount==1，另一方返回 False；
        抢占后崩溃留下的 completing 会在超过阈值后允许重新抢占，分片仍留在磁盘可重新合并。

        :param query_db: 异步数据库会话
        :param upload_id: 上传会话ID
        :param operator_name: 操作账号
        :return: 是否抢占成功
        """
        now = TimezoneUtil.utc_now()
        stale_before = now - COMPLETING_CLAIM_TTL
        result = await query_db.execute(
            update(MtUploadSession)
            .where(
                MtUploadSession.upload_id == upload_id,
                MtUploadSession.create_by == (operator_name or '')[:64],
                or_(
                    MtUploadSession.status == 'uploading',
                    and_(MtUploadSession.status == 'completing', MtUploadSession.update_time < stale_before),
                ),
            )
            .values(status='completing', update_by=(operator_name or '')[:64], update_time=now)
        )
        await query_db.commit()
        return bool(result.rowcount)

    @classmethod
    async def _release_completing(cls, query_db: AsyncSession, upload_id: str, operator_name: str) -> None:
        """合并失败时把会话放回 uploading，客户端可 queryChunks 后重试，不删除分片。"""
        await query_db.execute(
            update(MtUploadSession)
            .where(
                MtUploadSession.upload_id == upload_id,
                MtUploadSession.create_by == (operator_name or '')[:64],
                MtUploadSession.status == 'completing',
            )
            .values(status='uploading', update_by=(operator_name or '')[:64], update_time=TimezoneUtil.utc_now())
        )
        await query_db.commit()

    @staticmethod
    async def _trigger_transcription_once(
        query_db: AsyncSession, meeting_id: int, recording_id: int, operator_name: str
    ) -> tuple[bool, str]:
        """
        合并成功后按现有 reprocess 口径触发一次后台转写；失败不影响 complete 成功。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param recording_id: 本次合并生成的录音段ID
        :param operator_name: 操作账号
        :return: (是否真正触发, 未触发原因)
        """
        from module_meeting.entity.vo.meeting_vo import ReprocessRecordingsRequestModel  # noqa: PLC0415
        from module_meeting.service.recording_service import RecordingService  # noqa: PLC0415

        if RecordingService.is_reprocessing(meeting_id):
            return False, '该会议已有转写任务在运行，本次录音保持 pending，可稍后调用重新转写接口'
        try:
            await RecordingService.reprocess_recordings_services(
                query_db,
                meeting_id,
                ReprocessRecordingsRequestModel(
                    recording_ids=[recording_id],
                    regenerate_minutes=True,
                    background=True,
                ),
                operator_name=operator_name,
            )
        except Exception as exc:  # 转写触发失败不能回滚已完成的合并
            # ServiceException 的消息在 message 属性上，str() 可能为空
            reason = str(getattr(exc, 'message', None) or exc)[:200]
            logger.warning(f'分片上传完成但触发转写失败: meetingId={meeting_id}, recordingId={recording_id}: {reason}')
            return False, reason
        return True, ''

    @classmethod
    async def _list_chunk_rows(cls, query_db: AsyncSession, upload_id: str) -> list[MtUploadChunk]:
        result = await query_db.execute(
            select(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id).order_by(MtUploadChunk.seq.asc())
        )
        return list(result.scalars().all())

    # ========================== 5.1 initUpload ==========================

    @classmethod
    async def init_upload_services(  # noqa: PLR0912, PLR0915 - 校验/幂等/冲突/过期重建分支固定，拆分反而难读
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        payload: InitUploadRequestModel,
        *,
        operator_name: str,
        operator_user_id: int | None = None,
        is_admin: bool = False,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """初始化分片上传会话；幂等键或文件身份命中活跃会话时复用同一 uploadId。"""
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='MEETING_NOT_FOUND：会议不存在或已被删除')
        cls._assert_meeting_writable(
            meeting, operator_name=operator_name, operator_user_id=operator_user_id, is_admin=is_admin
        )

        file_name = Path(payload.file_name).name
        ext = Path(file_name).suffix.lower()
        if ext not in ALLOWED_AUDIO_EXTENSIONS:
            allowed_str = ' / '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))
            raise ServiceException(message=f'UNSUPPORTED_MEDIA_TYPE：不支持的音频格式（{ext or "无后缀"}），支持：{allowed_str}')

        expected_mime = guess_audio_mime(file_name)
        content_type = (payload.content_type or '').strip()
        if not content_type or content_type == 'application/octet-stream':
            content_type = expected_mime
        elif content_type.lower() != expected_mime:
            raise ServiceException(
                message=f'UNSUPPORTED_MEDIA_TYPE：contentType（{content_type}）与扩展名 {ext} 的规范 MIME（{expected_mime}）不一致'
            )

        if payload.file_size <= 0:
            raise ServiceException(message='EMPTY_FILE：上传的音频文件为空')
        if payload.file_size > _MAX_AUDIO_FILE_BYTES:
            raise HTTPException(status_code=_HTTP_413, detail='FILE_TOO_LARGE：单个录音文件不能超过 500MB')

        total_chunks = max(1, math.ceil(payload.file_size / UPLOAD_CHUNK_SIZE))
        file_sha256 = (payload.file_sha256 or '').strip().lower() or None

        # 幂等一：X-Idempotency-Key 与当前账号绑定；同键重试返回同一会话，
        # 但跨会议或 payload 不一致必须显式冲突，不能静默返回旧会话；
        # 命中已过期会话时先释放幂等键占用，再按本次请求新建会话（协议 §6.2/§7）
        key = (idempotency_key or '').strip() or None
        if key:
            existing = await query_db.execute(
                select(MtUploadSession).where(
                    MtUploadSession.create_by == operator_name,
                    MtUploadSession.idempotency_key == key,
                )
            )
            hit = existing.scalars().first()
            if hit is not None:
                if cls._is_expired(hit):
                    await cls._expire_session(query_db, hit, operator_name)
                else:
                    return await cls._reuse_idempotent_session(
                        query_db,
                        hit,
                        meeting_id=meeting_id,
                        local_recording_id=payload.local_recording_id[:128],
                        file_size=payload.file_size,
                        file_sha256=file_sha256,
                    )

        # 幂等二：相同账号下 meetingId + localRecordingId + fileSha256 的活跃会话复用，避免重启产生重复 uploadId
        identity_query = select(MtUploadSession).where(
            MtUploadSession.meeting_id == meeting_id,
            MtUploadSession.local_recording_id == payload.local_recording_id[:128],
            MtUploadSession.create_by == operator_name,
            MtUploadSession.status == 'uploading',
        )
        if file_sha256:
            identity_query = identity_query.where(MtUploadSession.file_sha256 == file_sha256)
        else:
            identity_query = identity_query.where(MtUploadSession.file_sha256.is_(None))
        existing = await query_db.execute(identity_query)
        hit = existing.scalars().first()
        if hit is not None:
            if cls._is_expired(hit):
                # 旧会话已过期：标记 expired 后按本次请求新建，不复用旧 uploadId
                await cls._expire_session(query_db, hit, operator_name)
            else:
                rows = await cls._list_chunk_rows(query_db, hit.upload_id)
                return cls._session_payload(hit, [cls._chunk_row_payload(r) for r in rows])

        # 并发同键 init 由唯一约束拦截；命中已过期会话时释放后重试插入，最多三次收敛
        for _attempt in range(3):
            session = MtUploadSession(
                upload_id=f'upl_{uuid.uuid4().hex}',
                meeting_id=meeting_id,
                local_recording_id=payload.local_recording_id[:128],
                file_name=file_name[:255],
                content_type=content_type[:64],
                file_size=payload.file_size,
                file_sha256=file_sha256,
                chunk_size=UPLOAD_CHUNK_SIZE,
                total_chunks=total_chunks,
                received_bytes=0,
                status='uploading',
                idempotency_key=key[:128] if key else None,
                expires_at=TimezoneUtil.utc_now() + UPLOAD_SESSION_TTL,
                create_by=operator_name[:64],
                update_by=operator_name[:64],
            )
            query_db.add(session)
            try:
                await query_db.commit()
            except IntegrityError:
                await query_db.rollback()
                if not key:
                    raise
                existing = await query_db.execute(
                    select(MtUploadSession).where(
                        MtUploadSession.create_by == operator_name,
                        MtUploadSession.idempotency_key == key,
                    )
                )
                hit = existing.scalars().first()
                if hit is None:
                    raise
                if cls._is_expired(hit):
                    await cls._expire_session(query_db, hit, operator_name)
                    continue
                return await cls._reuse_idempotent_session(
                    query_db,
                    hit,
                    meeting_id=meeting_id,
                    local_recording_id=payload.local_recording_id[:128],
                    file_size=payload.file_size,
                    file_sha256=file_sha256,
                )
            await query_db.refresh(session)
            return cls._session_payload(session, [])

        raise ServiceException(message='IDEMPOTENCY_KEY_CONFLICT：并发同键初始化未能收敛，请重试')

    @staticmethod
    def _assert_meeting_writable(
        meeting: Any, *, operator_name: str, operator_user_id: int | None, is_admin: bool = False
    ) -> None:
        """
        校验当前账号是否可向该会议写入录音：仅创建者、主持人或超级管理员可写。

        与整文件上传共用 meeting_access.assert_meeting_writable 同一口径；
        init 拒绝越权后，后续 uploadChunk / completeUpload 自然无法把录音落在他人会议下。

        :param meeting: 会议实体
        :param operator_name: 当前账号
        :param operator_user_id: 当前用户ID（用于主持人判定）
        :param is_admin: 是否超级管理员
        :raises ServiceException: 无权写入该会议
        """
        assert_meeting_writable(
            meeting, operator_name=operator_name, operator_user_id=operator_user_id, is_admin=is_admin
        )

    @classmethod
    async def _reuse_idempotent_session(
        cls,
        query_db: AsyncSession,
        hit: MtUploadSession,
        *,
        meeting_id: int,
        local_recording_id: str,
        file_size: int,
        file_sha256: str | None,
    ) -> dict[str, Any]:
        """
        幂等键命中时校验身份一致性并复用会话；跨会议或 payload 不一致返回显式冲突。

        :param query_db: 异步数据库会话
        :param hit: 幂等键命中的既有会话
        :param meeting_id: 本次请求的会议ID
        :param local_recording_id: 本次请求的本地录音ID
        :param file_size: 本次请求的文件字节数
        :param file_sha256: 本次请求的整文件摘要
        :return: 复用会话的响应载荷
        :raises ServiceException: 幂等键被跨会议或不同 payload 占用
        """
        if hit.meeting_id != meeting_id:
            raise ServiceException(
                message=(
                    f'IDEMPOTENCY_KEY_CONFLICT：幂等键已绑定会议 {hit.meeting_id}，'
                    f'不能用于会议 {meeting_id}，请改用新的幂等键'
                )
            )
        if hit.local_recording_id != local_recording_id or hit.file_size != file_size:
            raise ServiceException(
                message=(
                    'IDEMPOTENCY_KEY_CONFLICT：幂等键已绑定不同的录音身份'
                    f'（localRecordingId={hit.local_recording_id}, fileSize={hit.file_size}），'
                    '请改用新的幂等键'
                )
            )
        if file_sha256 and hit.file_sha256 and hit.file_sha256 != file_sha256:
            raise ServiceException(message='IDEMPOTENCY_KEY_CONFLICT：幂等键已绑定不同的整文件 SHA-256，请改用新的幂等键')
        if hit.status == 'aborted':
            raise ServiceException(message='IDEMPOTENCY_KEY_CONFLICT：幂等键绑定的会话已中止，请改用新的幂等键')
        # 已过期会话在调用前已由 init 释放幂等键并重建，这里不会命中；其余状态按幂等复用返回
        rows = await cls._list_chunk_rows(query_db, hit.upload_id)
        return cls._session_payload(hit, [cls._chunk_row_payload(r) for r in rows])

    # ========================== 5.2 uploadChunk ==========================

    @classmethod
    async def upload_chunk_services(
        cls,
        query_db: AsyncSession,
        upload_id: str,
        seq: int,
        body: bytes,
        *,
        chunk_sha256: str,
        operator_name: str,
        meeting_id_header: int | None = None,
    ) -> dict[str, Any]:
        """接收单个分片：先校验片长与 SHA-256 再落盘；相同摘要重试幂等，不同摘要覆盖旧片。"""
        session = await cls._get_uploading_session(query_db, upload_id, operator_name)

        if meeting_id_header is not None and meeting_id_header != session.meeting_id:
            raise ServiceException(
                message=f'MEETING_ID_MISMATCH：X-Meeting-Id（{meeting_id_header}）与上传会话归属会议（{session.meeting_id}）不一致'
            )

        if seq < 0 or seq >= session.total_chunks:
            raise ServiceException(message=f'CHUNK_SEQ_OUT_OF_RANGE：seq {seq} 超出范围 0..{session.total_chunks - 1}')
        is_last = seq == session.total_chunks - 1
        if not is_last and len(body) != UPLOAD_CHUNK_SIZE:
            raise ServiceException(
                message=f'CHUNK_SIZE_MISMATCH：非最后一片必须为 {UPLOAD_CHUNK_SIZE} 字节，seq {seq} 实收 {len(body)} 字节'
            )
        if len(body) == 0:
            raise ServiceException(message='CHUNK_EMPTY：分片内容为空')
        if is_last:
            # 最后一片不得超过 fileSize - seq*chunkSize，避免声明小文件却落盘大请求
            expected_last = session.file_size - seq * session.chunk_size
            if len(body) > expected_last:
                raise ServiceException(
                    message=f'CHUNK_SIZE_MISMATCH：最后一片最多 {expected_last} 字节，seq {seq} 实收 {len(body)} 字节'
                )

        digest = hashlib.sha256(body).hexdigest()
        provided = (chunk_sha256 or '').strip().lower()
        if not provided or provided != digest:
            raise ServiceException(message='CHUNK_HASH_MISMATCH：分片 SHA-256 校验失败，请丢弃该片后重传')

        existing = await query_db.execute(
            select(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id, MtUploadChunk.seq == seq)
        )
        row = existing.scalars().first()

        if row is not None and row.sha256 == digest:
            # 相同摘要的重试：幂等成功，不重复落盘、不改字节计数
            return {
                'uploadId': upload_id,
                'chunk': {**cls._chunk_row_payload(row), 'overwrote': False},
            }

        # 先判累计配额再落盘，超限不写磁盘、不留残留
        projected = session.received_bytes - (row.size if row is not None else 0) + len(body)
        if projected > _MAX_AUDIO_FILE_BYTES:
            raise HTTPException(status_code=_HTTP_413, detail='FILE_TOO_LARGE：分片累计字节超过 500MB 上限')

        rel_path, abs_path = cls._chunk_paths(session.meeting_id, upload_id, seq)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = abs_path.with_name(abs_path.name + '.tmp')
        tmp_path.write_bytes(body)
        tmp_path.replace(abs_path)

        now = TimezoneUtil.utc_now()
        if row is not None:
            # 摘要不同的重试：校验通过后覆盖旧片，不追加尾部
            delta = len(body) - row.size
            row.size = len(body)
            row.sha256 = digest
            row.storage_path = rel_path
            session.received_bytes += delta
            overwrote = True
        else:
            query_db.add(
                MtUploadChunk(upload_id=upload_id, seq=seq, size=len(body), sha256=digest, storage_path=rel_path)
            )
            session.received_bytes += len(body)
            overwrote = False

        await query_db.commit()
        return {
            'uploadId': upload_id,
            'chunk': {
                'seq': seq,
                'size': len(body),
                'sha256': digest,
                'receivedAt': TimezoneUtil.format_rfc3339(now),
                'overwrote': overwrote,
            },
        }

    # ========================== 5.3 queryChunks ==========================

    @classmethod
    async def query_chunks_services(
        cls, query_db: AsyncSession, upload_id: str, *, operator_name: str
    ) -> dict[str, Any]:
        """查询会话已收分片清单（按 seq 升序），客户端据此只补传缺失或摘要不同的片段。"""
        session = await cls._get_owned_session(query_db, upload_id, operator_name)
        cls._assert_not_expired(session)
        rows = await cls._list_chunk_rows(query_db, upload_id)
        return {
            'uploadId': upload_id,
            'status': session.status,
            'receivedChunks': [cls._chunk_row_payload(r) for r in rows],
            'expiresAt': TimezoneUtil.format_rfc3339(session.expires_at) if session.expires_at else None,
        }

    # ========================== 5.4 completeUpload ==========================

    @classmethod
    async def complete_upload_services(
        cls,
        query_db: AsyncSession,
        upload_id: str,
        payload: CompleteUploadRequestModel,
        *,
        operator_name: str,
    ) -> dict[str, Any]:
        """校验全部分片后按序合并为单文件，写入录音段并只触发一次转写；重复 complete 幂等返回。"""
        session = await cls._get_owned_session(query_db, upload_id, operator_name)

        if session.status == 'completed':
            # 重复 complete：直接返回第一次的成功结果和同一个 transcriptionJobId，不重复触发
            return {
                'uploadId': upload_id,
                'status': 'completed',
                'transcriptionJobId': session.transcription_job_id,
                'transcriptionTriggered': False,
                'transcriptionMessage': '重复 complete 不再触发转写',
                'recordingId': session.recording_id,
            }
        cls._assert_not_expired(session)
        if session.status == 'aborted':
            raise ServiceException(message='上传会话已中止，不能完成，请新建会话后重新上传')

        # 原子抢占合并权：并发 complete 只有一方进入合并，另一方读到 completed 结果或 UPLOAD_IN_PROGRESS
        if not await cls._claim_completing(query_db, upload_id, operator_name):
            await query_db.refresh(session)
            if session.status == 'completed':
                return {
                    'uploadId': upload_id,
                    'status': 'completed',
                    'transcriptionJobId': session.transcription_job_id,
                    'transcriptionTriggered': False,
                    'transcriptionMessage': '并发 complete 已由另一请求完成，本次不再触发转写',
                    'recordingId': session.recording_id,
                }
            raise ServiceException(message='UPLOAD_IN_PROGRESS：另一个 complete 正在合并该会话，请稍后重试')
        await query_db.refresh(session)

        try:
            return await cls._merge_and_complete(query_db, session, payload, operator_name=operator_name)
        except Exception:
            # 合并失败：回滚本次写入并把会话放回 uploading，客户端可 queryChunks 后重试，不删分片
            await query_db.rollback()
            await query_db.refresh(session)
            if session.status != 'completed':
                await cls._release_completing(query_db, upload_id, operator_name)
            raise

    @classmethod
    async def _merge_and_complete(  # noqa: PLR0912, PLR0915 - 校验/合并/触发顺序固定，拆分反而难读
        cls,
        query_db: AsyncSession,
        session: MtUploadSession,
        payload: CompleteUploadRequestModel,
        *,
        operator_name: str,
    ) -> dict[str, Any]:
        """已抢占合并权的会话：校验、合并、落录音段、标记完成并触发一次转写。"""
        upload_id = session.upload_id
        if payload.meeting_id != session.meeting_id:
            raise ServiceException(message='会议ID与上传会话归属不一致')
        if payload.total_chunks != session.total_chunks:
            raise ServiceException(
                message=f'UPLOAD_INCOMPLETE：总分片数不一致（会话 {session.total_chunks}，客户端 {payload.total_chunks}）'
            )
        if payload.total_bytes != session.file_size:
            raise ServiceException(
                message=f'UPLOAD_INCOMPLETE：总字节数不一致（会话 {session.file_size}，客户端 {payload.total_bytes}）'
            )

        rows = await cls._list_chunk_rows(query_db, upload_id)
        if len(rows) != session.total_chunks:
            present = {r.seq for r in rows}
            missing = [s for s in range(session.total_chunks) if s not in present]
            raise ServiceException(message=f'UPLOAD_INCOMPLETE：缺少分片 {missing[:20]}，请先 query 后补传')

        # 合并前逐片复核：序号连续、片长合规、总字节一致
        expected_total = 0
        for idx, row in enumerate(rows):
            if row.seq != idx:
                raise ServiceException(message=f'UPLOAD_INCOMPLETE：分片序号不连续，期望 {idx} 实收 {row.seq}')
            expected_size = UPLOAD_CHUNK_SIZE if idx < session.total_chunks - 1 else None
            if expected_size is not None and row.size != expected_size:
                raise ServiceException(message=f'UPLOAD_INCOMPLETE：分片 {idx} 片长不符协议')
            expected_total += row.size
        if expected_total != session.file_size:
            raise ServiceException(message='UPLOAD_INCOMPLETE：分片总字节与会话文件大小不一致')

        # 按序合并到临时分配的录音文件路径（与整文件上传同一分配器）
        ext = Path(session.file_name).suffix.lower()
        rel_path, abs_path = allocate_recording_path(session.meeting_id, ext)
        digest = hashlib.sha256()
        merged_total = 0
        try:
            with abs_path.open('wb') as out:
                for row in rows:
                    chunk_path = resolve_recording_path(row.storage_path)
                    if not chunk_path.is_file():
                        raise ServiceException(
                            message=f'UPLOAD_INCOMPLETE：分片 {row.seq} 的本地文件缺失，请重新上传该分片'
                        )
                    data = chunk_path.read_bytes()
                    # 合并前逐片重算摘要，防止磁盘上的分片被篡改后静默合并
                    if hashlib.sha256(data).hexdigest() != row.sha256:
                        raise ServiceException(
                            message=f'CHUNK_HASH_MISMATCH：分片 {row.seq} 的内容与登记摘要不一致，请丢弃该片后重传'
                        )
                    out.write(data)
                    digest.update(data)
                    merged_total += len(data)
        except Exception:
            if abs_path.is_file():
                try:
                    abs_path.unlink()
                except OSError:
                    pass
            raise

        if merged_total != session.file_size:
            abs_path.unlink(missing_ok=True)
            raise ServiceException(message='FILE_HASH_MISMATCH：合并字节数与会话文件大小不一致，未触发转写')

        final_sha = digest.hexdigest()
        expected_sha = (payload.file_sha256 or session.file_sha256 or '').strip().lower()
        if not expected_sha:
            # 整文件摘要必填：init 或 complete 任一提供，否则不允许跳过整文件校验
            abs_path.unlink(missing_ok=True)
            raise ServiceException(
                message='FILE_HASH_REQUIRED：completeUpload 必须提供整文件 SHA-256（init 或 complete 任一），不能跳过整文件校验'
            )
        if expected_sha != final_sha:
            abs_path.unlink(missing_ok=True)
            raise ServiceException(message='FILE_HASH_MISMATCH：整文件 SHA-256 校验失败，未触发转写')

        duration_ms = await probe_audio_duration_ms(abs_path)
        title = Path(session.file_name).stem[:128] or '桌面客户端上传录音'
        rec = await MeetingDao.add_recording_dao(
            query_db,
            {
                'meeting_id': session.meeting_id,
                'title': title,
                'source_type': 'offline_import',
                'file_name': session.file_name[:255],
                'file_path': rel_path,
                'file_size': session.file_size,
                'mime_type': session.content_type,
                'duration_ms': duration_ms,
                'transcribe_status': 'pending',
                'transcribe_error': '',
                'transcript_count': 0,
                'del_flag': '0',
                'create_by': operator_name[:64],
                'update_by': operator_name[:64],
            },
        )

        session.status = 'completed'
        session.transcription_job_id = f'trn_{uuid.uuid4().hex}'
        session.recording_id = rec.recording_id
        session.received_bytes = session.file_size
        session.update_by = operator_name[:64]

        # 分片记录随合并消费完毕，删除数据库行（分片文件在提交后清理）
        await query_db.execute(delete(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id))
        await query_db.commit()

        chunk_paths = [resolve_recording_path(r.storage_path) for r in rows]
        for p in chunk_paths:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

        # 只有抢占到合并权的那一次请求走到这里，因此转写只会被触发一次
        triggered, reason = await cls._trigger_transcription_once(
            query_db, session.meeting_id, rec.recording_id, operator_name
        )

        return {
            'uploadId': upload_id,
            'status': 'completed',
            'transcriptionJobId': session.transcription_job_id,
            'transcriptionTriggered': triggered,
            'transcriptionMessage': reason,
            'recordingId': rec.recording_id,
            'fileSha256': final_sha,
        }

    # ========================== 5.5 abortUpload ==========================

    @classmethod
    async def abort_upload_services(
        cls,
        query_db: AsyncSession,
        upload_id: str,
        payload: AbortUploadRequestModel,
        *,
        operator_name: str,
    ) -> dict[str, Any]:
        """中止会话并清理未合并分片；重复 abort 幂等成功；已完成会话拒绝。"""
        session = await cls._get_owned_session(query_db, upload_id, operator_name)

        if payload.meeting_id != session.meeting_id:
            raise ServiceException(
                message=f'MEETING_ID_MISMATCH：请求会议（{payload.meeting_id}）与上传会话归属会议（{session.meeting_id}）不一致'
            )
        if session.status == 'completed':
            raise ServiceException(message='UPLOAD_ALREADY_COMPLETED：上传会话已完成，不能中止')
        if session.status == 'aborted':
            return {'uploadId': upload_id, 'status': 'aborted', 'reason': payload.reason}
        cls._assert_not_expired(session)
        if session.status == 'completing':
            # 合并进行中不能删分片，否则会破坏正在合并的文件
            raise ServiceException(message='UPLOAD_IN_PROGRESS：上传会话正在合并，暂不能中止')

        rows = await cls._list_chunk_rows(query_db, upload_id)
        await query_db.execute(delete(MtUploadChunk).where(MtUploadChunk.upload_id == upload_id))
        session.status = 'aborted'
        session.update_by = operator_name[:64]
        await query_db.commit()

        for row in rows:
            try:
                resolve_recording_path(row.storage_path).unlink(missing_ok=True)
            except OSError:
                pass

        return {'uploadId': upload_id, 'status': 'aborted', 'reason': payload.reason}
