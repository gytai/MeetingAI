from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, true, update
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from common.vo import PageModel
from module_admin.entity.do.user_do import SysUser
from module_meeting.entity.do.meeting_do import (
    MtActionItem,
    MtInsight,
    MtMeeting,
    MtMeetingAttendee,
    MtMeetingIdempotency,
    MtMeetingRecording,
    MtMinutes,
    MtQaLog,
    MtTranscript,
    MtUserVoiceprint,
    MtWeComUserBind,
)
from module_meeting.entity.vo.meeting_vo import ActionItemPageQueryModel, MeetingPageQueryModel
from utils.page_util import PageUtil
from utils.time_util import TimezoneUtil


def _to_utc_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def compute_minutes_sync_state(
    *,
    transcript_rows: list[tuple[int, datetime | None]],
    qa_rows: list[tuple[int, datetime | None]],
    latest_minutes_version: int,
    latest_minutes_time: datetime | None,
    latest_minutes_structured_json: dict[str, Any] | None,
    is_generating: bool = False,
) -> dict[str, Any]:
    """
    根据会议的聊天记录（定稿逐字稿 + 问答记录）与最新纪要版本的匹配关系，
    判定是否需要生成或重新生成纪要。
    """
    transcript_count = len(transcript_rows)
    qa_count = len(qa_rows)
    has_chat = transcript_count > 0 or qa_count > 0

    if is_generating:
        return {
            'transcript_count': transcript_count,
            'qa_count': qa_count,
            'latest_minutes_version': latest_minutes_version,
            'minutes_sync_status': 'generating',
            'needs_minutes_regenerate': False,
            'pending_transcript_count': 0,
            'minutes_sync_hint': '纪要正在后台生成中',
        }

    if not has_chat and latest_minutes_version == 0:
        return {
            'transcript_count': 0,
            'qa_count': 0,
            'latest_minutes_version': 0,
            'minutes_sync_status': 'empty',
            'needs_minutes_regenerate': False,
            'pending_transcript_count': 0,
            'minutes_sync_hint': '暂无发言记录',
        }

    if has_chat and latest_minutes_version == 0:
        hint = (
            f'已有 {transcript_count} 条发言，尚未生成纪要'
            if transcript_count > 0
            else f'已有 {qa_count} 条问答记录，尚未生成纪要'
        )
        return {
            'transcript_count': transcript_count,
            'qa_count': qa_count,
            'latest_minutes_version': 0,
            'minutes_sync_status': 'missing',
            'needs_minutes_regenerate': True,
            'pending_transcript_count': transcript_count,
            'minutes_sync_hint': hint,
        }

    # 已有历史纪要 -> 检查最新聊天记录是否晚于/超出该版纪要所覆盖的范围
    source_meta = (
        latest_minutes_structured_json.get('_source_meta')
        if isinstance(latest_minutes_structured_json, dict)
        else None
    )
    pending_transcript_count = 0
    has_new_qa = False

    if isinstance(source_meta, dict) and 'max_transcript_id' in source_meta:
        covered_tid = int(source_meta.get('max_transcript_id') or 0)
        covered_qid = int(source_meta.get('max_qa_id') or 0)
        pending_transcript_count = sum(1 for tid, _ in transcript_rows if tid > covered_tid)
        has_new_qa = any(qid > covered_qid for qid, _ in qa_rows)
    else:
        minutes_utc = _to_utc_dt(latest_minutes_time)
        if minutes_utc is not None:
            pending_transcript_count = sum(
                1
                for _, ts in transcript_rows
                if (ts_utc := _to_utc_dt(ts)) is not None and ts_utc > minutes_utc
            )
            has_new_qa = any(
                (ts_utc := _to_utc_dt(ts)) is not None and ts_utc > minutes_utc
                for _, ts in qa_rows
            )

    if pending_transcript_count > 0 or has_new_qa:
        hint = (
            f'有 {pending_transcript_count} 条新发言未写入纪要，请重新生成'
            if pending_transcript_count > 0
            else '有新问答记录未写入纪要，请重新生成'
        )
        return {
            'transcript_count': transcript_count,
            'qa_count': qa_count,
            'latest_minutes_version': latest_minutes_version,
            'minutes_sync_status': 'stale',
            'needs_minutes_regenerate': True,
            'pending_transcript_count': pending_transcript_count,
            'minutes_sync_hint': hint,
        }

    return {
        'transcript_count': transcript_count,
        'qa_count': qa_count,
        'latest_minutes_version': latest_minutes_version,
        'minutes_sync_status': 'synced',
        'needs_minutes_regenerate': False,
        'pending_transcript_count': 0,
        'minutes_sync_hint': f'已同步最新发言 (v{latest_minutes_version})',
    }


class MeetingDao:
    """智能会议助手数据库操作层。"""

    # ========================== 会议主表 mt_meeting ==========================

    @classmethod
    async def get_meeting_by_id(cls, db: AsyncSession, meeting_id: int) -> MtMeeting | None:
        """
        根据会议ID查询未删除的会议记录。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :return: 会议实体或 None
        """
        result = await db.execute(
            select(MtMeeting).where(MtMeeting.meeting_id == meeting_id, MtMeeting.del_flag == '0')
        )
        return result.scalars().first()

    @classmethod
    async def get_meeting_counts(cls, db: AsyncSession, meeting_id: int) -> dict[str, Any]:
        """
        查询会议关联统计计数及最新纪要信息。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :return: 关联统计字典
        """
        transcript_count = (
            await db.execute(
                select(func.count(MtTranscript.transcript_id)).where(
                    MtTranscript.meeting_id == meeting_id, MtTranscript.is_final.is_(True)
                )
            )
        ).scalar_one()
        insight_count = (
            await db.execute(select(func.count(MtInsight.insight_id)).where(MtInsight.meeting_id == meeting_id))
        ).scalar_one()
        qa_count = (
            await db.execute(select(func.count(MtQaLog.qa_id)).where(MtQaLog.meeting_id == meeting_id))
        ).scalar_one()
        action_count = (
            await db.execute(select(func.count(MtActionItem.action_id)).where(MtActionItem.meeting_id == meeting_id))
        ).scalar_one()
        latest_minutes = (
            (
                await db.execute(
                    select(MtMinutes.minutes_id, MtMinutes.version)
                    .where(MtMinutes.meeting_id == meeting_id)
                    .order_by(MtMinutes.version.desc())
                    .limit(1)
                )
            )
            .mappings()
            .first()
        )
        return {
            'transcript_count': int(transcript_count or 0),
            'insight_count': int(insight_count or 0),
            'qa_count': int(qa_count or 0),
            'action_count': int(action_count or 0),
            'latest_minutes_version': int(latest_minutes['version']) if latest_minutes else 0,
            'latest_minutes_id': int(latest_minutes['minutes_id']) if latest_minutes else None,
        }

    @classmethod
    async def get_meetings_minutes_sync_map(
        cls,
        db: AsyncSession,
        meeting_ids: list[int],
        *,
        generating_ids: set[int] | None = None,
    ) -> dict[int, dict[str, Any]]:
        """
        批量计算多场会议的聊天记录（逐字稿/问答）与最新纪要版本的匹配状态。

        :param db: 异步数据库会话
        :param meeting_ids: 会议 ID 列表
        :param generating_ids: 当前正在后台生成纪要的会议 ID 集合
        :return: {meeting_id: sync_state_dict}
        """
        if not meeting_ids:
            return {}
        gen_set = generating_ids or set()

        ts_rows_raw = (
            await db.execute(
                select(MtTranscript.meeting_id, MtTranscript.transcript_id, MtTranscript.create_time).where(
                    MtTranscript.meeting_id.in_(meeting_ids),
                    MtTranscript.is_final.is_(True),
                )
            )
        ).all()
        ts_by_meeting: dict[int, list[tuple[int, datetime | None]]] = {mid: [] for mid in meeting_ids}
        for mid, tid, ctime in ts_rows_raw:
            ts_by_meeting.setdefault(int(mid), []).append((int(tid), ctime))

        qa_rows_raw = (
            await db.execute(
                select(MtQaLog.meeting_id, MtQaLog.qa_id, MtQaLog.create_time).where(
                    MtQaLog.meeting_id.in_(meeting_ids)
                )
            )
        ).all()
        qa_by_meeting: dict[int, list[tuple[int, datetime | None]]] = {mid: [] for mid in meeting_ids}
        for mid, qid, ctime in qa_rows_raw:
            qa_by_meeting.setdefault(int(mid), []).append((int(qid), ctime))

        minutes_rows_raw = (
            await db.execute(
                select(
                    MtMinutes.meeting_id,
                    MtMinutes.version,
                    MtMinutes.create_time,
                    MtMinutes.structured_json,
                )
                .where(MtMinutes.meeting_id.in_(meeting_ids))
                .order_by(MtMinutes.meeting_id.asc(), MtMinutes.version.desc(), MtMinutes.minutes_id.desc())
            )
        ).all()
        latest_minutes_by_meeting: dict[int, tuple[int, datetime | None, dict[str, Any] | None]] = {}
        for mid, ver, ctime, sjson in minutes_rows_raw:
            imid = int(mid)
            if imid not in latest_minutes_by_meeting:
                latest_minutes_by_meeting[imid] = (
                    int(ver or 0),
                    ctime,
                    sjson if isinstance(sjson, dict) else None,
                )

        result: dict[int, dict[str, Any]] = {}
        for mid in meeting_ids:
            ver, mtime, sjson = latest_minutes_by_meeting.get(mid, (0, None, None))
            result[mid] = compute_minutes_sync_state(
                transcript_rows=ts_by_meeting.get(mid, []),
                qa_rows=qa_by_meeting.get(mid, []),
                latest_minutes_version=ver,
                latest_minutes_time=mtime,
                latest_minutes_structured_json=sjson,
                is_generating=(mid in gen_set),
            )
        return result

    @classmethod
    async def get_meeting_list(
        cls,
        db: AsyncSession,
        query_object: MeetingPageQueryModel,
        is_page: bool = True,
        *,
        actor: Any = None,
    ) -> PageModel[dict[str, Any]] | list[dict[str, Any]]:
        """
        分页查询未删除会议列表（按当前用户数据权限过滤）。

        :param db: 异步数据库会话
        :param query_object: 会议分页查询参数
        :param is_page: 是否开启分页
        :param actor: 当前操作者 MeetingActor（None 时不做用户范围过滤）
        :return: 分页或全量会议列表
        """
        from module_meeting.service.meeting_access import build_meeting_visibility_clause  # noqa: PLC0415

        time_range = TimezoneUtil.local_date_strings_to_utc(
            query_object.begin_time, query_object.end_time, timezone_name=TimezoneUtil.get_request_timezone()
        )

        def _build_query(*, include_attendees: bool) -> Any:
            visibility_clause = build_meeting_visibility_clause(
                actor, scope=getattr(query_object, 'scope', None), include_attendees=include_attendees
            )
            return (
                select(MtMeeting)
                .where(
                    MtMeeting.del_flag == '0',
                    visibility_clause,
                    MtMeeting.title.like(f'%{query_object.title}%') if query_object.title else true(),
                    MtMeeting.status == query_object.status if query_object.status else true(),
                    MtMeeting.host_user_name.like(f'%{query_object.host_user_name}%')
                    if query_object.host_user_name
                    else true(),
                    MtMeeting.create_time >= time_range[0] if time_range and time_range[0] is not None else true(),
                    MtMeeting.create_time < time_range[1] if time_range and time_range[1] is not None else true(),
                )
                .order_by(MtMeeting.meeting_id.desc())
            )

        try:
            async with db.begin_nested():
                return await PageUtil.paginate(
                    db, _build_query(include_attendees=True), query_object.page_num, query_object.page_size, is_page
                )
        except (OperationalError, ProgrammingError):
            return await PageUtil.paginate(
                db, _build_query(include_attendees=False), query_object.page_num, query_object.page_size, is_page
            )

    @classmethod
    async def get_creator_names_map(cls, db: AsyncSession, create_by_list: list[str]) -> dict[str, str]:
        """
        按创建人账号批量查询未删除用户的姓名（供会议列表展示创建人姓名）。

        :param db: 异步数据库会话
        :param create_by_list: 创建人账号（create_by）列表
        :return: {账号: 姓名} 映射；账号缺失或未匹配到用户时不在映射中
        """
        accounts = sorted({str(account).strip() for account in create_by_list if account and str(account).strip()})
        if not accounts:
            return {}
        rows = (
            await db.execute(
                select(SysUser.user_name, SysUser.nick_name).where(
                    SysUser.user_name.in_(accounts),
                    SysUser.del_flag == '0',
                )
            )
        ).all()
        return {str(user_name): str(nick_name or '') for user_name, nick_name in rows if user_name}

    @classmethod
    async def add_meeting_dao(cls, db: AsyncSession, meeting_data: dict[str, Any]) -> MtMeeting:
        """
        新增会议记录。

        :param db: 异步数据库会话
        :param meeting_data: 会议字段字典
        :return: 新增的会议实体
        """
        payload = {k: v for k, v in meeting_data.items() if k not in {'meeting_id', 'create_time', 'update_time'}}
        db_meeting = MtMeeting(**payload)
        db.add(db_meeting)
        await db.flush()
        return db_meeting

    @classmethod
    async def get_meeting_idempotency_dao(
        cls, db: AsyncSession, create_by: str, idempotency_key: str
    ) -> MtMeetingIdempotency | None:
        """
        按账号与幂等键查询建会幂等映射。

        :param db: 异步数据库会话
        :param create_by: 创建者账号（幂等键按账号隔离）
        :param idempotency_key: 客户端 X-Idempotency-Key
        :return: 幂等映射实体或 None
        """
        result = await db.execute(
            select(MtMeetingIdempotency).where(
                MtMeetingIdempotency.create_by == create_by,
                MtMeetingIdempotency.idempotency_key == idempotency_key,
            )
        )
        return result.scalars().first()

    @classmethod
    async def add_meeting_idempotency_dao(
        cls, db: AsyncSession, idempotency_data: dict[str, Any]
    ) -> MtMeetingIdempotency:
        """
        新增建会幂等映射（同账号同键唯一，冲突时由唯一约束拦截）。

        :param db: 异步数据库会话
        :param idempotency_data: 幂等映射字段字典
        :return: 新增的幂等映射实体
        """
        payload = {k: v for k, v in idempotency_data.items() if k not in {'id', 'create_time'}}
        row = MtMeetingIdempotency(**payload)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def edit_meeting_dao(cls, db: AsyncSession, meeting_id: int, update_data: dict[str, Any]) -> None:
        """
        按会议ID更新会议记录。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :param update_data: 待更新字段字典
        """
        payload = {k: v for k, v in update_data.items() if k not in {'meeting_id', 'create_time'}}
        payload.setdefault('update_time', TimezoneUtil.utc_now())
        await db.execute(
            update(MtMeeting)
            .where(MtMeeting.meeting_id == meeting_id, MtMeeting.del_flag == '0')
            .values(**payload)
        )

    @classmethod
    async def soft_delete_meetings_dao(cls, db: AsyncSession, meeting_ids: list[int], update_by: str = '') -> None:
        """
        批量逻辑删除会议记录。

        :param db: 异步数据库会话
        :param meeting_ids: 会议ID列表
        :param update_by: 操作人
        """
        if not meeting_ids:
            return
        await db.execute(
            update(MtMeeting)
            .where(MtMeeting.meeting_id.in_(meeting_ids), MtMeeting.del_flag == '0')
            .values(del_flag='2', update_by=update_by, update_time=TimezoneUtil.utc_now())
        )

    @classmethod
    async def update_meeting_status_dao(
        cls,
        db: AsyncSession,
        meeting_id: int,
        status: str,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        update_by: str | None = None,
    ) -> None:
        """
        更新会议状态及起止时间。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :param status: 目标状态
        :param start_time: 可选开始时间
        :param end_time: 可选结束时间
        :param update_by: 可选更新者
        """
        values: dict[str, Any] = {'status': status, 'update_time': TimezoneUtil.utc_now()}
        if start_time is not None:
            values['start_time'] = start_time
        if end_time is not None:
            values['end_time'] = end_time
        if update_by is not None:
            values['update_by'] = update_by
        await db.execute(
            update(MtMeeting).where(MtMeeting.meeting_id == meeting_id, MtMeeting.del_flag == '0').values(**values)
        )

    # ========================== 逐字稿 mt_transcript ==========================

    @classmethod
    async def get_transcripts_by_meeting(
        cls,
        db: AsyncSession,
        meeting_id: int,
        *,
        is_final: bool | None = None,
        speaker_label: str | None = None,
    ) -> list[MtTranscript]:
        """
        查询指定会议的逐字稿列表。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :param is_final: 是否仅定稿句过滤
        :param speaker_label: 说话人标签过滤
        :return: 逐字稿实体列表
        """
        query = (
            select(MtTranscript)
            .where(
                MtTranscript.meeting_id == meeting_id,
                MtTranscript.is_final.is_(is_final) if is_final is not None else true(),
                MtTranscript.speaker_label == speaker_label if speaker_label else true(),
            )
            .order_by(MtTranscript.seq_no.asc(), MtTranscript.transcript_id.asc())
        )
        return list((await db.execute(query)).scalars().all())

    @classmethod
    async def get_max_transcript_seq_no(cls, db: AsyncSession, meeting_id: int) -> int:
        """获取指定会议当前最大逐字稿序号。"""
        max_seq = (
            await db.execute(select(func.max(MtTranscript.seq_no)).where(MtTranscript.meeting_id == meeting_id))
        ).scalar_one()
        return int(max_seq or 0)

    @classmethod
    async def add_transcripts_batch_dao(
        cls, db: AsyncSession, transcripts_data: list[dict[str, Any]]
    ) -> list[MtTranscript]:
        """批量新增会议逐字稿记录。"""
        items: list[MtTranscript] = []
        for row in transcripts_data:
            payload = {k: v for k, v in row.items() if k not in {'transcript_id'}}
            items.append(MtTranscript(**payload))
        if items:
            db.add_all(items)
            await db.flush()
        return items

    @classmethod
    async def delete_offline_transcripts_dao(cls, db: AsyncSession, meeting_id: int) -> int:
        """删除指定会议中通过离线转写生成的逐字稿（用于强制全量重新转写）。"""
        res = await db.execute(
            delete(MtTranscript).where(
                MtTranscript.meeting_id == meeting_id,
                MtTranscript.source_type == 'offline',
            )
        )
        return int(res.rowcount or 0)

    @classmethod
    async def rename_transcript_speaker_dao(
        cls,
        db: AsyncSession,
        meeting_id: int,
        *,
        new_speaker: str,
        old_speaker: str = '',
        transcript_id: int | None = None,
    ) -> int:
        """更新会议逐字稿中的说话人名称（支持单条或整场批量替换）。"""
        if transcript_id is not None:
            stmt = (
                update(MtTranscript)
                .where(MtTranscript.meeting_id == meeting_id, MtTranscript.transcript_id == transcript_id)
                .values(speaker_label=new_speaker)
            )
        else:
            stmt = (
                update(MtTranscript)
                .where(MtTranscript.meeting_id == meeting_id, MtTranscript.speaker_label == old_speaker)
                .values(speaker_label=new_speaker)
            )
        res = await db.execute(stmt)
        return int(res.rowcount or 0)

    # ========================== 录音段 mt_meeting_recording ==========================

    @classmethod
    async def get_recording_by_id(cls, db: AsyncSession, recording_id: int) -> MtMeetingRecording | None:
        """按录音ID查询未删除录音记录。"""
        result = await db.execute(
            select(MtMeetingRecording).where(
                MtMeetingRecording.recording_id == recording_id,
                MtMeetingRecording.del_flag == '0',
            )
        )
        return result.scalars().first()

    @classmethod
    async def get_recordings_by_meeting(cls, db: AsyncSession, meeting_id: int) -> list[MtMeetingRecording]:
        """查询指定会议下全部未删除录音段（按创建时间正序）。"""
        query = (
            select(MtMeetingRecording)
            .where(
                MtMeetingRecording.meeting_id == meeting_id,
                MtMeetingRecording.del_flag == '0',
            )
            .order_by(MtMeetingRecording.create_time.asc(), MtMeetingRecording.recording_id.asc())
        )
        return list((await db.execute(query)).scalars().all())

    @classmethod
    async def add_recording_dao(cls, db: AsyncSession, recording_data: dict[str, Any]) -> MtMeetingRecording:
        """新增一条会议录音记录。"""
        payload = {k: v for k, v in recording_data.items() if k not in {'recording_id', 'create_time', 'update_time'}}
        db_rec = MtMeetingRecording(**payload)
        db.add(db_rec)
        await db.flush()
        return db_rec

    @classmethod
    async def update_recording_dao(cls, db: AsyncSession, recording_id: int, update_data: dict[str, Any]) -> None:
        """更新单条录音记录状态或元数据。"""
        payload = {k: v for k, v in update_data.items() if k not in {'recording_id', 'create_time'}}
        payload.setdefault('update_time', TimezoneUtil.utc_now())
        await db.execute(
            update(MtMeetingRecording)
            .where(MtMeetingRecording.recording_id == recording_id, MtMeetingRecording.del_flag == '0')
            .values(**payload)
        )

    @classmethod
    async def soft_delete_recording_dao(cls, db: AsyncSession, recording_id: int, update_by: str = '') -> None:
        """逻辑删除单条录音记录。"""
        await db.execute(
            update(MtMeetingRecording)
            .where(MtMeetingRecording.recording_id == recording_id, MtMeetingRecording.del_flag == '0')
            .values(del_flag='2', update_by=update_by, update_time=TimezoneUtil.utc_now())
        )

    @classmethod
    async def get_meetings_recording_stats_map(
        cls, db: AsyncSession, meeting_ids: list[int]
    ) -> dict[int, dict[str, int]]:
        """批量统计多场会议的录音总数与待转写/失败录音段数。"""
        if not meeting_ids:
            return {}
        stats: dict[int, dict[str, int]] = {
            mid: {'recording_count': 0, 'pending_recording_count': 0} for mid in meeting_ids
        }
        try:
            rows = (
                await db.execute(
                    select(MtMeetingRecording.meeting_id, MtMeetingRecording.transcribe_status).where(
                        MtMeetingRecording.meeting_id.in_(meeting_ids),
                        MtMeetingRecording.del_flag == '0',
                    )
                )
            ).all()
        except (OperationalError, ProgrammingError):
            return stats
        for mid, status in rows:
            entry = stats.setdefault(int(mid), {'recording_count': 0, 'pending_recording_count': 0})
            entry['recording_count'] += 1
            if str(status or 'pending') in {'pending', 'failed', 'transcribing'}:
                entry['pending_recording_count'] += 1
        return stats

    # ========================== 慢脑观点 mt_insight ==========================

    @classmethod
    async def get_insight_by_id(cls, db: AsyncSession, insight_id: int) -> MtInsight | None:
        """
        根据观点ID查询观点记录。

        :param db: 异步数据库会话
        :param insight_id: 观点ID
        :return: 观点实体或 None
        """
        result = await db.execute(select(MtInsight).where(MtInsight.insight_id == insight_id))
        return result.scalars().first()

    @classmethod
    async def get_insights_by_meeting(
        cls,
        db: AsyncSession,
        meeting_id: int,
        *,
        category: str | None = None,
        min_severity: int | None = None,
        user_feedback: str | None = None,
    ) -> list[MtInsight]:
        """
        查询指定会议的慢思考脑观点列表。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :param category: 观点类型过滤
        :param min_severity: 最低严重度过滤
        :param user_feedback: 反馈状态过滤
        :return: 观点实体列表
        """
        query = (
            select(MtInsight)
            .where(
                MtInsight.meeting_id == meeting_id,
                MtInsight.category == category if category else true(),
                MtInsight.severity >= min_severity if min_severity is not None else true(),
                MtInsight.user_feedback == user_feedback if user_feedback else true(),
            )
            .order_by(MtInsight.create_time.desc(), MtInsight.insight_id.desc())
        )
        return list((await db.execute(query)).scalars().all())

    @classmethod
    async def update_insight_feedback_dao(cls, db: AsyncSession, insight_id: int, user_feedback: str) -> None:
        """
        更新参会人对观点的采纳/忽略反馈。

        :param db: 异步数据库会话
        :param insight_id: 观点ID
        :param user_feedback: 反馈值（0/1/2）
        """
        await db.execute(
            update(MtInsight)
            .where(MtInsight.insight_id == insight_id)
            .values(user_feedback=user_feedback, update_time=TimezoneUtil.utc_now())
        )

    # ========================== 问答记录 mt_qa_log ==========================

    @classmethod
    async def get_qa_logs_by_meeting(cls, db: AsyncSession, meeting_id: int) -> list[MtQaLog]:
        """
        查询指定会议的前台问答记录列表。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :return: 问答记录实体列表
        """
        query = (
            select(MtQaLog)
            .where(MtQaLog.meeting_id == meeting_id)
            .order_by(MtQaLog.create_time.asc(), MtQaLog.qa_id.asc())
        )
        return list((await db.execute(query)).scalars().all())

    # ========================== 会议纪要 mt_minutes ==========================

    @classmethod
    async def get_minutes_by_id(cls, db: AsyncSession, minutes_id: int) -> MtMinutes | None:
        """
        按纪要ID查询单条纪要。

        :param db: 异步数据库会话
        :param minutes_id: 纪要ID
        :return: 纪要实体或 None
        """
        result = await db.execute(select(MtMinutes).where(MtMinutes.minutes_id == minutes_id))
        return result.scalars().first()

    @classmethod
    async def get_minutes_list_by_meeting(cls, db: AsyncSession, meeting_id: int) -> list[MtMinutes]:
        """
        查询指定会议的全部纪要版本（按版本号降序）。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :return: 纪要实体列表
        """
        query = (
            select(MtMinutes)
            .where(MtMinutes.meeting_id == meeting_id)
            .order_by(MtMinutes.version.desc(), MtMinutes.minutes_id.desc())
        )
        return list((await db.execute(query)).scalars().all())

    @classmethod
    async def get_next_minutes_version(cls, db: AsyncSession, meeting_id: int) -> int:
        """
        获取指定会议的下一个纪要版本号。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :return: 下一版本号（从1开始）
        """
        max_ver = (
            await db.execute(select(func.max(MtMinutes.version)).where(MtMinutes.meeting_id == meeting_id))
        ).scalar_one()
        return int(max_ver or 0) + 1

    @classmethod
    async def add_minutes_dao(cls, db: AsyncSession, minutes_data: dict[str, Any]) -> MtMinutes:
        """
        新增会议纪要版本。

        :param db: 异步数据库会话
        :param minutes_data: 纪要字段字典
        :return: 新增的纪要实体
        """
        payload = {k: v for k, v in minutes_data.items() if k not in {'minutes_id', 'create_time', 'update_time'}}
        db_minutes = MtMinutes(**payload)
        db.add(db_minutes)
        await db.flush()
        return db_minutes

    @classmethod
    async def update_minutes_dao(cls, db: AsyncSession, minutes_id: int, update_data: dict[str, Any]) -> None:
        """
        更新会议纪要正文或飞书推送状态字段。

        :param db: 异步数据库会话
        :param minutes_id: 纪要ID
        :param update_data: 待更新字段字典
        """
        payload = {k: v for k, v in update_data.items() if k not in {'minutes_id', 'create_time'}}
        payload.setdefault('update_time', TimezoneUtil.utc_now())
        await db.execute(update(MtMinutes).where(MtMinutes.minutes_id == minutes_id).values(**payload))

    # ========================== 待办事项 mt_action_item ==========================

    @classmethod
    async def get_action_by_id(cls, db: AsyncSession, action_id: int) -> MtActionItem | None:
        """
        根据待办ID查询待办记录。

        :param db: 异步数据库会话
        :param action_id: 待办ID
        :return: 待办实体或 None
        """
        result = await db.execute(select(MtActionItem).where(MtActionItem.action_id == action_id))
        return result.scalars().first()

    @classmethod
    async def get_action_list(
        cls,
        db: AsyncSession,
        query_object: ActionItemPageQueryModel,
        is_page: bool = True,
        *,
        actor: Any = None,
    ) -> PageModel[dict[str, Any]] | list[dict[str, Any]]:
        """
        分页查询会议待办列表（关联会议主题，过滤已逻辑删除的会议及当前用户可见范围）。

        :param db: 异步数据库会话
        :param query_object: 待办分页查询参数
        :param is_page: 是否开启分页
        :param actor: 当前操作者 MeetingActor（None 时不做用户范围过滤）
        :return: 分页或全量待办列表
        """
        from module_meeting.service.meeting_access import build_action_visibility_clause  # noqa: PLC0415

        def _build_query(*, include_attendees: bool) -> Any:
            visibility_clause = build_action_visibility_clause(
                actor, scope=getattr(query_object, 'scope', None), include_attendees=include_attendees
            )
            return (
                select(
                    MtActionItem.action_id.label('action_id'),
                    MtActionItem.meeting_id.label('meeting_id'),
                    MtMeeting.title.label('meeting_title'),
                    MtActionItem.minutes_id.label('minutes_id'),
                    MtActionItem.task_title.label('task_title'),
                    MtActionItem.task_detail.label('task_detail'),
                    MtActionItem.assignee_name.label('assignee_name'),
                    MtActionItem.assignee_user_id.label('assignee_user_id'),
                    MtActionItem.feishu_open_id.label('feishu_open_id'),
                    MtActionItem.wecom_userid.label('wecom_userid'),
                    MtActionItem.priority.label('priority'),
                    MtActionItem.due_date.label('due_date'),
                    MtActionItem.feishu_task_guid.label('feishu_task_guid'),
                    MtActionItem.completed_time.label('completed_time'),
                    MtActionItem.status.label('status'),
                    MtActionItem.create_by.label('create_by'),
                    MtActionItem.create_time.label('create_time'),
                    MtActionItem.update_by.label('update_by'),
                    MtActionItem.update_time.label('update_time'),
                )
                .join(MtMeeting, MtMeeting.meeting_id == MtActionItem.meeting_id)
                .where(
                    MtMeeting.del_flag == '0',
                    visibility_clause,
                    MtActionItem.meeting_id == query_object.meeting_id
                    if query_object.meeting_id is not None
                    else true(),
                    MtActionItem.status == query_object.status if query_object.status else true(),
                    MtActionItem.assignee_name.like(f'%{query_object.assignee_name}%')
                    if query_object.assignee_name
                    else true(),
                    MtActionItem.priority == query_object.priority if query_object.priority else true(),
                    MtActionItem.task_title.like(f'%{query_object.task_title}%')
                    if query_object.task_title
                    else true(),
                )
                .order_by(MtActionItem.action_id.desc())
            )

        try:
            async with db.begin_nested():
                return await PageUtil.paginate(
                    db,
                    _build_query(include_attendees=True),
                    query_object.page_num,
                    query_object.page_size,
                    is_page,
                    as_mappings=True,
                )
        except (OperationalError, ProgrammingError):
            return await PageUtil.paginate(
                db,
                _build_query(include_attendees=False),
                query_object.page_num,
                query_object.page_size,
                is_page,
                as_mappings=True,
            )

    @classmethod
    async def get_actions_by_meeting(
        cls, db: AsyncSession, meeting_id: int, minutes_id: int | None = None
    ) -> list[MtActionItem]:
        """
        按会议ID（及可选纪要版本ID）查询待办列表。

        :param db: 异步数据库会话
        :param meeting_id: 会议ID
        :param minutes_id: 可选纪要ID
        :return: 待办实体列表
        """
        query = (
            select(MtActionItem)
            .where(
                MtActionItem.meeting_id == meeting_id,
                MtActionItem.minutes_id == minutes_id if minutes_id is not None else true(),
            )
            .order_by(MtActionItem.priority.asc(), MtActionItem.action_id.asc())
        )
        return list((await db.execute(query)).scalars().all())

    @classmethod
    async def add_action_dao(cls, db: AsyncSession, action_data: dict[str, Any]) -> MtActionItem:
        """
        新增单条会议待办。

        :param db: 异步数据库会话
        :param action_data: 待办字段字典
        :return: 新增的待办实体
        """
        payload = {
            k: v
            for k, v in action_data.items()
            if k not in {'action_id', 'meeting_title', 'create_time', 'update_time'}
        }
        db_action = MtActionItem(**payload)
        db.add(db_action)
        await db.flush()
        return db_action

    @classmethod
    async def add_actions_batch_dao(cls, db: AsyncSession, actions_data: list[dict[str, Any]]) -> list[MtActionItem]:
        """
        批量新增会议待办。

        :param db: 异步数据库会话
        :param actions_data: 待办字段字典列表
        :return: 新增的待办实体列表
        """
        items: list[MtActionItem] = []
        for action_data in actions_data:
            payload = {
                k: v
                for k, v in action_data.items()
                if k not in {'action_id', 'meeting_title', 'create_time', 'update_time'}
            }
            items.append(MtActionItem(**payload))
        if items:
            db.add_all(items)
            await db.flush()
        return items

    @classmethod
    async def edit_action_dao(cls, db: AsyncSession, action_id: int, update_data: dict[str, Any]) -> None:
        """
        更新单条会议待办。

        :param db: 异步数据库会话
        :param action_id: 待办ID
        :param update_data: 待更新字段字典
        """
        payload = {k: v for k, v in update_data.items() if k not in {'action_id', 'meeting_title', 'create_time'}}
        payload.setdefault('update_time', TimezoneUtil.utc_now())
        await db.execute(update(MtActionItem).where(MtActionItem.action_id == action_id).values(**payload))

    @classmethod
    async def delete_actions_dao(cls, db: AsyncSession, action_ids: list[int]) -> None:
        """
        批量物理删除待办记录。

        :param db: 异步数据库会话
        :param action_ids: 待办ID列表
        """
        if not action_ids:
            return
        await db.execute(delete(MtActionItem).where(MtActionItem.action_id.in_(action_ids)))

    @classmethod
    async def update_action_feishu_guid_dao(
        cls, db: AsyncSession, action_id: int, feishu_task_guid: str, update_by: str = ''
    ) -> None:
        """
        回写待办的飞书任务 GUID。

        :param db: 异步数据库会话
        :param action_id: 待办ID
        :param feishu_task_guid: 飞书任务 GUID
        :param update_by: 更新者
        """
        await db.execute(
            update(MtActionItem)
            .where(MtActionItem.action_id == action_id)
            .values(feishu_task_guid=feishu_task_guid, update_by=update_by, update_time=TimezoneUtil.utc_now())
        )

    @classmethod
    async def get_series_pending_actions(
        cls,
        db: AsyncSession,
        series_key: str,
        exclude_meeting_id: int | None = None,
        *,
        actor: Any = None,
    ) -> list[dict[str, Any]]:
        """
        带出同系列最近一次会议的未完成待办（复盘用，仅在当前用户可见的会议范围内检索）。

        :param db: 异步数据库会话
        :param series_key: 系列归属键
        :param exclude_meeting_id: 排除的会议ID（当前新建会议）
        :param actor: 当前操作者 MeetingActor
        :return: 未完成待办 camelCase 友好字典列表
        """
        from module_meeting.service.meeting_access import build_meeting_visibility_clause  # noqa: PLC0415

        key = (series_key or '').strip()
        if not key:
            return []

        def _build_stmt(*, include_attendees: bool) -> Any:
            visibility_clause = build_meeting_visibility_clause(actor, include_attendees=include_attendees)
            stmt = (
                select(MtMeeting)
                .where(MtMeeting.series_key == key, MtMeeting.del_flag == '0', visibility_clause)
                .order_by(MtMeeting.meeting_id.desc())
            )
            if exclude_meeting_id is not None:
                stmt = stmt.where(MtMeeting.meeting_id != exclude_meeting_id)
            return stmt.limit(1)

        try:
            async with db.begin_nested():
                previous_meeting = (await db.execute(_build_stmt(include_attendees=True))).scalars().first()
        except (OperationalError, ProgrammingError):
            previous_meeting = (await db.execute(_build_stmt(include_attendees=False))).scalars().first()
        if not previous_meeting:
            return []
        actions = (
            (
                await db.execute(
                    select(MtActionItem).where(
                        MtActionItem.meeting_id == previous_meeting.meeting_id,
                        MtActionItem.status != '2',
                        MtActionItem.status != '3',
                    )
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                'action_id': a.action_id,
                'meeting_id': previous_meeting.meeting_id,
                'meeting_title': previous_meeting.title,
                'task_title': a.task_title,
                'assignee_name': a.assignee_name or '',
                'priority': a.priority,
                'due_date': a.due_date.isoformat() if a.due_date else None,
                'status': a.status,
            }
            for a in actions
        ]

    # ========================== 参会人名册 mt_meeting_attendee ==========================

    @classmethod
    async def get_attendees_by_meeting(cls, db: AsyncSession, meeting_id: int) -> list[MtMeetingAttendee]:
        """查询会议参会人名册（按 attendee_id 正序）；缺失名册表时优雅返回空列表。"""
        query = (
            select(MtMeetingAttendee)
            .where(MtMeetingAttendee.meeting_id == meeting_id)
            .order_by(MtMeetingAttendee.attendee_id.asc())
        )
        try:
            async with db.begin_nested():
                return list((await db.execute(query)).scalars().all())
        except (OperationalError, ProgrammingError):
            return []

    @classmethod
    async def replace_attendees(
        cls,
        db: AsyncSession,
        meeting_id: int,
        attendees: list[dict[str, Any]],
    ) -> list[MtMeetingAttendee]:
        """整场替换参会人名册（先删后插；未传 user_id 时按企微绑定自动回填）。"""
        await db.execute(delete(MtMeetingAttendee).where(MtMeetingAttendee.meeting_id == meeting_id))
        wecom_ids = {
            str(item.get('wecom_userid') or '').strip()
            for item in attendees
            if not item.get('user_id') and str(item.get('wecom_userid') or '').strip()
        }
        wecom_to_uid: dict[str, int] = {}
        if wecom_ids:
            from module_meeting.service.meeting_access import _get_configured_corp_id  # noqa: PLC0415

            corp_id = await _get_configured_corp_id(db)
            try:
                async with db.begin_nested():
                    bind_stmt = select(MtWeComUserBind.wecom_userid, MtWeComUserBind.user_id).where(
                        MtWeComUserBind.wecom_userid.in_(wecom_ids)
                    )
                    if corp_id:
                        bind_stmt = bind_stmt.where(MtWeComUserBind.corp_id == corp_id)
                    bind_rows = (await db.execute(bind_stmt)).all()
                    for wuid, uid in bind_rows:
                        if wuid and uid is not None:
                            wecom_to_uid[str(wuid).strip()] = int(uid)
            except (OperationalError, ProgrammingError):
                pass
        rows: list[MtMeetingAttendee] = []
        for item in attendees:
            wecom_uid = str(item.get('wecom_userid') or '').strip()[:128]
            resolved_uid = item.get('user_id') or wecom_to_uid.get(wecom_uid)
            row = MtMeetingAttendee(
                meeting_id=meeting_id,
                user_id=resolved_uid,
                wecom_userid=wecom_uid,
                display_name=str(item.get('display_name') or '')[:64],
                role=str(item.get('role') or 'attendee')[:16],
                create_time=TimezoneUtil.utc_now(),
            )
            rows.append(row)
        if rows:
            db.add_all(rows)
            await db.flush()
        return rows

    @classmethod
    async def get_actions_by_card_task_id(cls, db: AsyncSession, task_id: str) -> MtActionItem | None:
        """按企微交互卡片 task_id 定位待办。"""
        result = await db.execute(
            select(MtActionItem).where(MtActionItem.wecom_card_task_id == task_id)
        )
        return result.scalars().first()

    @classmethod
    async def update_action_status_by_card(
        cls,
        db: AsyncSession,
        action_id: int,
        status: str,
        *,
        completed_time: datetime | None = None,
        update_by: str = 'wecom:callback',
    ) -> None:
        """卡片回调回写待办状态（含实际完成时间）。"""
        values: dict[str, Any] = {
            'status': status,
            'update_by': update_by,
            'update_time': TimezoneUtil.utc_now(),
        }
        if status == '2':
            values['completed_time'] = completed_time or TimezoneUtil.utc_now()
        await db.execute(update(MtActionItem).where(MtActionItem.action_id == action_id).values(**values))

    @classmethod
    async def update_action_card_task_id(cls, db: AsyncSession, action_id: int, task_id: str) -> None:
        """回写企微交互卡片 task_id。"""
        await db.execute(
            update(MtActionItem)
            .where(MtActionItem.action_id == action_id)
            .values(wecom_card_task_id=task_id, update_time=TimezoneUtil.utc_now())
        )

    @classmethod
    async def update_minutes_wecom_push(
        cls,
        db: AsyncSession,
        minutes_id: int,
        *,
        status: str,
        time: datetime | None = None,
        message: str = '',
    ) -> None:
        """回写纪要企微分发状态。"""
        await db.execute(
            update(MtMinutes)
            .where(MtMinutes.minutes_id == minutes_id)
            .values(
                wecom_push_status=status,
                wecom_push_time=time or TimezoneUtil.utc_now(),
                wecom_push_message=message[:500],
                update_time=TimezoneUtil.utc_now(),
            )
        )

    @classmethod
    async def mark_pre_remind_sent(cls, db: AsyncSession, meeting_id: int) -> None:
        """标记会议会前提醒已发（幂等）。"""
        await db.execute(
            update(MtMeeting)
            .where(MtMeeting.meeting_id == meeting_id)
            .values(pre_remind_sent='1', update_time=TimezoneUtil.utc_now())
        )

    @classmethod
    async def get_upcoming_meetings(
        cls, db: AsyncSession, now: datetime, window_minutes: int = 15
    ) -> list[MtMeeting]:
        """扫描 [now, now+window] 内即将开始、未提醒、未删除的会议。"""
        from datetime import timedelta

        end = now + timedelta(minutes=window_minutes)
        query = (
            select(MtMeeting)
            .where(
                MtMeeting.status == '0',
                MtMeeting.pre_remind_sent == '0',
                MtMeeting.del_flag == '0',
                MtMeeting.planned_start_time.isnot(None),
                MtMeeting.planned_start_time >= now,
                MtMeeting.planned_start_time <= end,
            )
            .order_by(MtMeeting.planned_start_time.asc())
        )
        return list((await db.execute(query)).scalars().all())

    # ========================== 用户绑定 mt_wecom_user_bind ==========================

    @classmethod
    async def get_bind_by_wecom_userid(
        cls, db: AsyncSession, wecom_userid: str, corp_id: str = ''
    ) -> MtWeComUserBind | None:
        """按企微 userid 查询绑定（可限定 corp_id）；缺失绑定表时优雅返回 None。"""
        query = select(MtWeComUserBind).where(MtWeComUserBind.wecom_userid == wecom_userid)
        if corp_id:
            query = query.where(MtWeComUserBind.corp_id == corp_id)
        try:
            async with db.begin_nested():
                return (await db.execute(query)).scalars().first()
        except (OperationalError, ProgrammingError):
            return None

    @classmethod
    async def get_bind_by_user_id(cls, db: AsyncSession, user_id: int | None) -> MtWeComUserBind | None:
        """按系统用户ID查询企微绑定；缺失绑定表时优雅返回 None。"""
        if user_id is None:
            return None
        query = select(MtWeComUserBind).where(MtWeComUserBind.user_id == user_id)
        try:
            async with db.begin_nested():
                return (await db.execute(query)).scalars().first()
        except (OperationalError, ProgrammingError):
            return None

    # ========================== 声纹档案 mt_user_voiceprint ==========================

    @classmethod
    async def get_voiceprint_by_user(cls, db: AsyncSession, user_id: int) -> MtUserVoiceprint | None:
        """按系统用户查询声纹档案。"""
        result = await db.execute(
            select(MtUserVoiceprint).where(MtUserVoiceprint.user_id == user_id)
        )
        return result.scalars().first()

    @classmethod
    async def get_voiceprints_by_user_ids(
        cls, db: AsyncSession, user_ids: list[int]
    ) -> list[MtUserVoiceprint]:
        """批量查询声纹档案（供本场参会人声纹锚点加载）；缺失声纹表时优雅返回空列表。"""
        if not user_ids:
            return []
        query = select(MtUserVoiceprint).where(MtUserVoiceprint.user_id.in_(user_ids))
        try:
            async with db.begin_nested():
                return list((await db.execute(query)).scalars().all())
        except (OperationalError, ProgrammingError):
            return []

    @classmethod
    async def list_all_voiceprints(
        cls, db: AsyncSession, *, limit: int = 200
    ) -> list[MtUserVoiceprint]:
        """查询全库已建档声纹档案（供临时面聊及未显式选参会人的会议室兜底听声辨人）。"""
        query = (
            select(MtUserVoiceprint)
            .order_by(MtUserVoiceprint.update_time.desc(), MtUserVoiceprint.voiceprint_id.desc())
            .limit(max(1, int(limit)))
        )
        try:
            async with db.begin_nested():
                return list((await db.execute(query)).scalars().all())
        except (OperationalError, ProgrammingError):
            return []

    @classmethod
    async def upsert_voiceprint(
        cls,
        db: AsyncSession,
        *,
        user_id: int,
        embedding: list[float],
        wecom_userid: str = '',
        display_name: str = '',
        sample_count: int = 1,
        engine_version: str = 'campplus-v1',
    ) -> MtUserVoiceprint:
        """新建或 EMA 增量合并声纹档案。"""
        import json

        row = await cls.get_voiceprint_by_user(db, user_id)
        if row is None:
            row = MtUserVoiceprint(
                user_id=user_id,
                wecom_userid=wecom_userid[:128],
                display_name=display_name[:64],
                embedding_json=embedding,
                sample_count=sample_count,
                engine_version=engine_version[:32],
                create_time=TimezoneUtil.utc_now(),
                update_time=TimezoneUtil.utc_now(),
            )
            db.add(row)
            await db.flush()
            return row

        old = row.embedding_json if isinstance(row.embedding_json, list) else []
        alpha = max(0.08, min(0.30, 1.0 / (int(row.sample_count or 1) + 1)))
        if old and len(old) == len(embedding):
            merged = [(1.0 - alpha) * float(a) + alpha * float(b) for a, b in zip(old, embedding)]
            norm = sum(v * v for v in merged) ** 0.5
            if norm > 1e-8:
                merged = [v / norm for v in merged]
            row.embedding_json = merged
        else:
            row.embedding_json = embedding
        row.sample_count = int(row.sample_count or 1) + 1
        row.engine_version = engine_version[:32]
        if wecom_userid:
            row.wecom_userid = wecom_userid[:128]
        if display_name:
            row.display_name = display_name[:64]
        row.update_time = TimezoneUtil.utc_now()
        await db.flush()
        return row

    @classmethod
    async def delete_voiceprint_by_user(cls, db: AsyncSession, user_id: int) -> int:
        """删除个人声纹档案。"""
        res = await db.execute(delete(MtUserVoiceprint).where(MtUserVoiceprint.user_id == user_id))
        return int(res.rowcount or 0)
