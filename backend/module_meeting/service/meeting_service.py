from decimal import Decimal
from typing import Any, Literal, overload

from redis import asyncio as aioredis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from common.vo import CrudResponseModel, PageModel
from exceptions.exception import ServiceException
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.vo.meeting_vo import (
    InsightFeedbackModel,
    MeetingDetailModel,
    MeetingEndRequestModel,
    MeetingModel,
    MeetingPageQueryModel,
)
from module_meeting.service.meeting_access import (
    MeetingActor,
    assert_meeting_manageable,
    assert_meeting_readable,
)
from utils.common_util import CamelCaseUtil, SqlalchemyUtil
from utils.log_util import logger
from utils.time_util import TimezoneUtil


class MeetingService:
    """智能会议核心业务服务层。"""

    @staticmethod
    def parse_ids(raw_ids: str, label: str = '会议ID') -> list[int]:
        """
        解析逗号分隔的主键ID字符串。

        :param raw_ids: 逗号分隔的ID字符串
        :param label: 错误提示中的字段名称
        :return: 去重后的整数ID列表
        :raises ServiceException: ID为空或格式非法
        """
        if not raw_ids or not raw_ids.strip():
            raise ServiceException(message=f'传入{label}为空')
        try:
            ids = list(dict.fromkeys(int(item.strip()) for item in raw_ids.split(',') if item.strip()))
        except ValueError as exc:
            raise ServiceException(message=f'{label}格式不正确') from exc
        if not ids:
            raise ServiceException(message=f'传入{label}为空')
        return ids

    @staticmethod
    def _serialize_model(obj: Any) -> dict[str, Any]:
        """将 ORM 实体转换为 camelCase 字典，并将 Decimal 转为 float。"""
        data = CamelCaseUtil.transform_result(obj)
        if isinstance(data, dict):
            for key, value in list(data.items()):
                if isinstance(value, Decimal):
                    data[key] = float(value)
        return data

    @classmethod
    @overload
    async def get_meeting_list_services(
        cls,
        query_db: AsyncSession,
        query_object: MeetingPageQueryModel,
        is_page: Literal[True] = True,
        *,
        actor: MeetingActor | None = None,
    ) -> PageModel[dict[str, Any]]: ...

    @classmethod
    @overload
    async def get_meeting_list_services(
        cls,
        query_db: AsyncSession,
        query_object: MeetingPageQueryModel,
        is_page: Literal[False],
        *,
        actor: MeetingActor | None = None,
    ) -> list[dict[str, Any]]: ...

    @classmethod
    async def get_meeting_list_services(
        cls,
        query_db: AsyncSession,
        query_object: MeetingPageQueryModel,
        is_page: bool = True,
        *,
        actor: MeetingActor | None = None,
    ) -> PageModel[dict[str, Any]] | list[dict[str, Any]]:
        """
        分页查询会议列表，并附带每场会议的聊天记录与纪要匹配状态（是否需要生成/重新生成纪要）。

        :param query_db: 异步数据库会话
        :param query_object: 查询条件
        :param is_page: 是否分页
        :param actor: 当前操作者身份（用于数据隔离过滤）
        :return: 分页对象或会议字典列表
        """
        from module_meeting.service.minutes_service import MinutesService  # noqa: PLC0415
        from module_meeting.service.recording_service import RecordingService  # noqa: PLC0415

        result = await MeetingDao.get_meeting_list(query_db, query_object, is_page=is_page, actor=actor)
        rows = result.rows if isinstance(result, PageModel) else result
        meeting_ids = [
            int(row['meetingId'])
            for row in rows
            if isinstance(row, dict) and row.get('meetingId') is not None
        ]
        # 按当前页（或全量）行的 create_by 批量查询创建人姓名，避免逐行发请求
        creator_names_map = await MeetingDao.get_creator_names_map(
            query_db, [row.get('createBy') for row in rows if isinstance(row, dict)]
        )
        for row in rows:
            if not isinstance(row, dict):
                continue
            create_by = row.get('createBy')
            # 账号缺失或找不到对应未删除用户时保持原账号，姓名回退为 —
            row['creatorName'] = (creator_names_map.get(str(create_by)) if create_by else '') or '—'
        if meeting_ids:
            generating_ids = {mid for mid in meeting_ids if MinutesService.is_generating(mid)}
            sync_map = await MeetingDao.get_meetings_minutes_sync_map(
                query_db, meeting_ids, generating_ids=generating_ids
            )
            rec_stats_map = await MeetingDao.get_meetings_recording_stats_map(query_db, meeting_ids)
            for row in rows:
                if not isinstance(row, dict) or row.get('meetingId') is None:
                    continue
                mid = int(row['meetingId'])
                sync = sync_map.get(mid)
                rec_stats = rec_stats_map.get(mid, {'recording_count': 0, 'pending_recording_count': 0})
                if sync:
                    row.update(
                        {
                            'transcriptCount': sync['transcript_count'],
                            'qaCount': sync['qa_count'],
                            'latestMinutesVersion': sync['latest_minutes_version'],
                            'minutesSyncStatus': sync['minutes_sync_status'],
                            'needsMinutesRegenerate': sync['needs_minutes_regenerate'],
                            'pendingTranscriptCount': sync['pending_transcript_count'],
                            'minutesSyncHint': sync['minutes_sync_hint'],
                        }
                    )
                row.update(
                    {
                        'recordingCount': rec_stats['recording_count'],
                        'pendingRecordingCount': rec_stats['pending_recording_count'],
                        'reprocessing': RecordingService.is_reprocessing(mid),
                    }
                )
        return result

    @classmethod
    async def get_meeting_detail_services(
        cls, query_db: AsyncSession, meeting_id: int, *, actor: MeetingActor | None = None
    ) -> MeetingDetailModel:
        """
        获取会议详情及关联统计计数。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param actor: 当前操作者身份（校验读权限）
        :return: 会议详情模型
        :raises ServiceException: 会议不存在或无权查看
        """
        from module_meeting.service.minutes_service import MinutesService  # noqa: PLC0415
        from module_meeting.service.recording_service import RecordingService  # noqa: PLC0415

        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        counts = await MeetingDao.get_meeting_counts(query_db, meeting_id)
        sync_map = await MeetingDao.get_meetings_minutes_sync_map(
            query_db,
            [meeting_id],
            generating_ids={meeting_id} if MinutesService.is_generating(meeting_id) else set(),
        )
        rec_stats = (await MeetingDao.get_meetings_recording_stats_map(query_db, [meeting_id])).get(
            meeting_id, {'recording_count': 0, 'pending_recording_count': 0}
        )
        base_dict = SqlalchemyUtil.base_to_dict(meeting, 'no_case')
        base_dict.update(counts)
        if meeting_id in sync_map:
            base_dict.update(sync_map[meeting_id])
        base_dict.update(rec_stats)
        base_dict['reprocessing'] = RecordingService.is_reprocessing(meeting_id)
        return MeetingDetailModel(**base_dict)

    @staticmethod
    async def _sync_wecom_schedule(
        db: AsyncSession,
        meeting_id: int,
        *,
        title: str,
        start_time: Any,
        end_time: Any = None,
        location: str = '',
        attendees: list[dict[str, Any]] | None = None,
        schedule_id: str = '',
        delete: bool = False,
    ) -> str:
        """同步企微日程（创建/更新/删除），失败只记告警并返回空串。"""
        from module_wecom.schedule_service import WeComScheduleService  # noqa: PLC0415

        try:
            if delete:
                if schedule_id:
                    await WeComScheduleService.delete_schedule(db, schedule_id=schedule_id, meeting_id=meeting_id)
                return ''
            if schedule_id:
                res = await WeComScheduleService.update_schedule(
                    db,
                    schedule_id=schedule_id,
                    meeting_id=meeting_id,
                    title=title,
                    start_time=start_time,
                    end_time=end_time,
                    location=location,
                    attendees=attendees,
                )
            else:
                res = await WeComScheduleService.create_schedule(
                    db,
                    meeting_id=meeting_id,
                    title=title,
                    start_time=start_time,
                    end_time=end_time,
                    location=location,
                    attendees=attendees,
                )
            new_id = str(res.get('schedule_id') or '')
            if new_id:
                await MeetingDao.edit_meeting_dao(db, meeting_id, {'wecom_schedule_id': new_id})
                await db.commit()
            return new_id
        except Exception as exc:
            logger.warning(f'会议 {meeting_id} 企微日程同步失败（已忽略，不影响会议保存）: {exc}')
            return ''

    @classmethod
    async def add_meeting_services(
        cls,
        query_db: AsyncSession,
        meeting_model: MeetingModel,
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """
        创建新会议；带 X-Idempotency-Key 时按账号隔离幂等，同键重试返回同一真实 meetingId。

        :param query_db: 异步数据库会话
        :param meeting_model: 会议入参模型
        :param idempotency_key: 客户端幂等键（约定传 localMeetingId），为空则不做幂等
        :return: 创建后（或幂等命中）的会议 camelCase 字典
        :raises ServiceException: 标题为空，或幂等键绑定的会议已被删除
        """
        title = (meeting_model.title or '').strip()
        if not title:
            raise ServiceException(message='会议主题不能为空')

        operator_name = (meeting_model.create_by or '').strip()[:64]
        key = (idempotency_key or '').strip()[:128] or None
        if key:
            existing = await MeetingDao.get_meeting_idempotency_dao(query_db, operator_name, key)
            if existing is not None:
                return await cls._resolve_idempotent_meeting(query_db, existing.meeting_id, key)

        payload: dict[str, Any] = {
            'title': title,
            'description': meeting_model.description or '',
            'context_rules': meeting_model.context_rules,
            'status': '0',
            'wake_word': (meeting_model.wake_word or '小美同学').strip() or '小美同学',
            'interject_mode': meeting_model.interject_mode or '2',
            'severity_threshold': meeting_model.severity_threshold if meeting_model.severity_threshold is not None else 8,
            'cooldown_seconds': meeting_model.cooldown_seconds if meeting_model.cooldown_seconds is not None else 180,
            'feishu_chat_id': meeting_model.feishu_chat_id or '',
            'feishu_chat_name': meeting_model.feishu_chat_name or '',
            'host_user_id': meeting_model.host_user_id,
            'host_user_name': meeting_model.host_user_name or '',
            'dept_id': meeting_model.dept_id,
            'del_flag': '0',
            'create_by': meeting_model.create_by or '',
            'update_by': meeting_model.update_by or '',
            'remark': meeting_model.remark,
            'series_key': (meeting_model.series_key or '').strip(),
            'planned_start_time': meeting_model.planned_start_time,
            'planned_end_time': meeting_model.planned_end_time,
            'location': meeting_model.location or '',
        }
        attendees = [a.model_dump() for a in (meeting_model.attendees or [])]
        try:
            db_meeting = await MeetingDao.add_meeting_dao(query_db, payload)
            if attendees:
                await MeetingDao.replace_attendees(query_db, db_meeting.meeting_id, attendees)
            if key:
                # 与建会同一事务写入映射：响应丢失后同键重试仍返回同一真实 meetingId
                await MeetingDao.add_meeting_idempotency_dao(
                    query_db,
                    {
                        'idempotency_key': key,
                        'meeting_id': db_meeting.meeting_id,
                        'create_by': operator_name,
                    },
                )
            await query_db.commit()
            await query_db.refresh(db_meeting)

            # 企微日程同步（失败只记告警，不阻断会议保存）
            if meeting_model.sync_wecom_schedule and meeting_model.planned_start_time:
                await cls._sync_wecom_schedule(
                    query_db,
                    db_meeting.meeting_id,
                    title=title,
                    start_time=meeting_model.planned_start_time,
                    end_time=meeting_model.planned_end_time,
                    location=meeting_model.location or '',
                    attendees=attendees,
                )
                await query_db.refresh(db_meeting)
            return cls._serialize_model(db_meeting)
        except IntegrityError:
            # 并发同键建会：唯一约束拦截后回滚本次插入，改查已提交的那一条
            await query_db.rollback()
            if not key:
                raise
            existing = await MeetingDao.get_meeting_idempotency_dao(query_db, operator_name, key)
            if existing is None:
                raise
            return await cls._resolve_idempotent_meeting(query_db, existing.meeting_id, key)
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def _resolve_idempotent_meeting(
        cls, query_db: AsyncSession, meeting_id: int, idempotency_key: str
    ) -> dict[str, Any]:
        """
        幂等键命中时返回已绑定的真实会议；绑定会议已被删除时明确拒绝，避免同键再造重复会议。

        :param query_db: 异步数据库会话
        :param meeting_id: 幂等键首次绑定的真实会议ID
        :param idempotency_key: 客户端幂等键
        :return: 已绑定会议的 camelCase 字典
        :raises ServiceException: 绑定会议不存在或已被删除
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if meeting is None:
            raise ServiceException(
                message=f'IDEMPOTENCY_KEY_BOUND_TO_DELETED_MEETING：幂等键 {idempotency_key} 绑定的会议 {meeting_id} 已被删除'
            )
        return cls._serialize_model(meeting)

    @classmethod
    async def get_meeting_by_idempotency_key_services(
        cls,
        query_db: AsyncSession,
        *,
        idempotency_key: str,
        operator_name: str,
        actor: MeetingActor | None = None,
    ) -> dict[str, Any] | None:
        """
        按账号与幂等键查询已绑定的真实会议（供建会响应丢失后确认映射，不新建会议）。

        :param query_db: 异步数据库会话
        :param idempotency_key: 客户端幂等键
        :param operator_name: 当前账号（幂等键按账号隔离）
        :param actor: 当前操作者身份
        :return: 命中时返回会议 camelCase 字典，未命中返回 None
        """
        key = (idempotency_key or '').strip()[:128]
        if not key:
            return None
        existing = await MeetingDao.get_meeting_idempotency_dao(query_db, (operator_name or '').strip()[:64], key)
        if existing is None:
            return None
        meeting = await MeetingDao.get_meeting_by_id(query_db, existing.meeting_id)
        if meeting is None:
            return None
        await assert_meeting_readable(query_db, meeting, actor)
        return cls._serialize_model(meeting)

    @classmethod
    async def edit_meeting_services(
        cls, query_db: AsyncSession, meeting_model: MeetingModel, *, actor: MeetingActor | None = None
    ) -> CrudResponseModel:
        """
        修改会议配置。

        :param query_db: 异步数据库会话
        :param meeting_model: 会议编辑模型
        :param actor: 当前操作者身份（校验管理写权限）
        :return: 操作结果
        :raises ServiceException: 会议ID为空、会议不存在或无权编辑
        """
        if not meeting_model.meeting_id:
            raise ServiceException(message='会议ID不能为空')
        existing = await MeetingDao.get_meeting_by_id(query_db, meeting_model.meeting_id)
        if not existing:
            raise ServiceException(message='会议不存在或已被删除')
        assert_meeting_manageable(existing, actor, action_label='编辑会议')

        allowed_fields = {
            'title',
            'description',
            'context_rules',
            'wake_word',
            'interject_mode',
            'severity_threshold',
            'cooldown_seconds',
            'feishu_chat_id',
            'feishu_chat_name',
            'remark',
            'series_key',
            'planned_start_time',
            'planned_end_time',
            'location',
            'update_by',
        }
        update_data = {
            k: v
            for k, v in meeting_model.model_dump(exclude_unset=True).items()
            # planned_start_time/planned_end_time 允许显式传 null：编辑时清空计划时间（后端置 NULL）；其余字段仍忽略 null
            if k in allowed_fields and (v is not None or k in ('planned_start_time', 'planned_end_time'))
        }
        if 'title' in update_data:
            title = str(update_data['title']).strip()
            if not title:
                raise ServiceException(message='会议主题不能为空')
            update_data['title'] = title
        if 'wake_word' in update_data:
            wake_word = str(update_data['wake_word']).strip()
            if wake_word:
                update_data['wake_word'] = wake_word

        # 参会人名册：传入 attendees 时整场替换
        attendees_payload: list[dict[str, Any]] | None = None
        submitted = meeting_model.model_dump(exclude_unset=True)
        raw_attendees = submitted.get('attendees')
        if raw_attendees is not None:
            attendees_payload = []
            for item in raw_attendees:
                if isinstance(item, dict):
                    attendees_payload.append(
                        {
                            'user_id': item.get('user_id'),
                            'wecom_userid': item.get('wecom_userid') or '',
                            'display_name': item.get('display_name') or '',
                            'role': item.get('role') or 'attendee',
                        }
                    )

        try:
            await MeetingDao.edit_meeting_dao(query_db, meeting_model.meeting_id, update_data)
            if attendees_payload is not None:
                await MeetingDao.replace_attendees(query_db, meeting_model.meeting_id, attendees_payload)
            await query_db.commit()

            # 企微日程同步（更新），失败只记告警
            sync_flag = submitted.get('sync_wecom_schedule')
            if sync_flag is None:
                sync_flag = meeting_model.sync_wecom_schedule
            if sync_flag and (meeting_model.planned_start_time or update_data.get('planned_start_time')):
                await cls._sync_wecom_schedule(
                    query_db,
                    meeting_model.meeting_id,
                    title=update_data.get('title') or existing.title,
                    start_time=update_data.get('planned_start_time') or existing.planned_start_time,
                    end_time=update_data.get('planned_end_time') or existing.planned_end_time,
                    location=update_data.get('location') or existing.location or '',
                    attendees=attendees_payload,
                    schedule_id=existing.wecom_schedule_id or '',
                )
            return CrudResponseModel(is_success=True, message='修改成功')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def delete_meeting_services(
        cls,
        query_db: AsyncSession,
        meeting_ids: str,
        update_by: str = '',
        *,
        actor: MeetingActor | None = None,
    ) -> CrudResponseModel:
        """
        批量逻辑删除会议。

        :param query_db: 异步数据库会话
        :param meeting_ids: 逗号分隔的会议ID
        :param update_by: 操作人
        :param actor: 当前操作者身份（校验管理写权限）
        :return: 操作结果
        """
        id_list = cls.parse_ids(meeting_ids, '会议ID')
        # 删除前先校验归属权限并取企微日程ID，任一会议无权删除则整批拒绝
        schedule_ids: dict[int, str] = {}
        for mid in id_list:
            meeting = await MeetingDao.get_meeting_by_id(query_db, mid)
            if meeting is None:
                continue
            assert_meeting_manageable(meeting, actor, action_label='删除会议')
            if meeting.wecom_schedule_id:
                schedule_ids[mid] = meeting.wecom_schedule_id
        try:
            await MeetingDao.soft_delete_meetings_dao(query_db, id_list, update_by=update_by)
            await query_db.commit()
            # 企微日程删除（失败只记告警）
            for mid, sid in schedule_ids.items():
                await cls._sync_wecom_schedule(query_db, mid, title='', start_time=None, schedule_id=sid, delete=True)
            return CrudResponseModel(is_success=True, message='删除成功')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def start_meeting_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        redis: aioredis.Redis,
        operator_name: str = '',
        *,
        actor: MeetingActor | None = None,
    ) -> MeetingDetailModel:
        """
        开始会议：将状态置为 1、写入 start_time、初始化 Redis 实时会话态。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param redis: Redis 客户端
        :param operator_name: 操作人用户名
        :param actor: 当前操作者身份（校验管理写权限）
        :return: 更新后的会议详情模型
        """
        from module_ai.session_manager import meeting_session_manager  # noqa: PLC0415

        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='开始会议')

        start_time = meeting.start_time or TimezoneUtil.utc_now()
        try:
            await MeetingDao.update_meeting_status_dao(
                query_db,
                meeting_id,
                '1',
                start_time=start_time,
                update_by=operator_name,
            )
            await query_db.commit()
        except Exception as exc:
            await query_db.rollback()
            raise exc

        await meeting_session_manager.start_meeting_state(meeting_id, redis)
        return await cls.get_meeting_detail_services(query_db, meeting_id, actor=actor)

    @classmethod
    async def end_meeting_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        end_request: MeetingEndRequestModel,
        redis: aioredis.Redis,
        operator_name: str = '',
        *,
        actor: MeetingActor | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """
        结束会议：停止实时会话、将状态置为 2 并写入 end_time；
        若 auto_generate_minutes=True 则自动生成纪要并将状态置为 3。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param end_request: 结束会议选项
        :param redis: Redis 客户端
        :param operator_name: 操作人用户名
        :param actor: 当前操作者身份（校验管理写权限）
        :return: (提示消息, 结束会议回执数据)
        """
        from module_ai.session_manager import meeting_session_manager  # noqa: PLC0415
        from module_meeting.service.minutes_service import MinutesService  # noqa: PLC0415

        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='结束会议')

        try:
            await meeting_session_manager.stop_meeting(meeting_id, redis)
        except Exception as exc:
            logger.warning(f'停止会议实时会话失败(meeting_id={meeting_id}): {exc}')

        try:
            await MeetingDao.update_meeting_status_dao(
                query_db,
                meeting_id,
                '2',
                end_time=TimezoneUtil.utc_now(),
                update_by=operator_name,
            )
            await query_db.commit()
        except Exception as exc:
            await query_db.rollback()
            raise exc

        rec_stats = (await MeetingDao.get_meetings_recording_stats_map(query_db, [meeting_id])).get(
            meeting_id, {'recording_count': 0, 'pending_recording_count': 0}
        )
        final_turns = await MeetingDao.get_transcripts_by_meeting(query_db, meeting_id, is_final=True)
        result_data: dict[str, Any] = {
            'meetingId': meeting_id,
            'status': '2',
            'minutesId': None,
            'minutesVersion': None,
            'actionCount': 0,
            'recordingCount': rec_stats['recording_count'],
            'pendingRecordingCount': rec_stats['pending_recording_count'],
            'minutesSkippedReason': '',
        }
        msg = '会议已结束'

        if end_request.auto_generate_minutes:
            if not final_turns and rec_stats['pending_recording_count'] > 0:
                reason = (
                    f'已安全保存 {rec_stats["pending_recording_count"]} 段待转写录音，'
                    '待语音与大模型服务正常后，请手动点击「重新转写并汇总」'
                )
                result_data['minutesSkippedReason'] = reason
                msg = f'会议已结束，{reason}'
            else:
                try:
                    minutes_result = await MinutesService.generate_minutes_services(
                        query_db, meeting_id, operator_name=operator_name, strict_cloud=True
                    )
                    result_data.update(
                        {
                            'status': '3',
                            'minutesId': minutes_result.get('minutesId'),
                            'minutesVersion': minutes_result.get('version'),
                            'actionCount': minutes_result.get('actionCount', 0),
                        }
                    )
                    msg = '会议已结束，结构化纪要已生成'
                except Exception as exc:
                    reason = f'纪要暂未生成（{str(exc)[:120]}），录音与对话原文已安全保存，可稍后手动重新汇总'
                    logger.warning(f'结束会议 {meeting_id} 时跳过自动生成纪要: {exc}')
                    result_data['minutesSkippedReason'] = reason
                    msg = f'会议已结束，{reason}'

        return msg, result_data

    @classmethod
    async def get_transcripts_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        *,
        is_final: bool | None = None,
        speaker_label: str | None = None,
        actor: MeetingActor | None = None,
    ) -> list[dict[str, Any]]:
        """
        获取会议逐字稿列表。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param is_final: 是否仅定稿句过滤
        :param speaker_label: 说话人标签过滤
        :param actor: 当前操作者身份（校验读权限）
        :return: 逐字稿字典列表
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        transcripts = await MeetingDao.get_transcripts_by_meeting(
            query_db, meeting_id, is_final=is_final, speaker_label=speaker_label
        )
        return [cls._serialize_model(item) for item in transcripts]

    @classmethod
    async def get_insights_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        *,
        category: str | None = None,
        min_severity: int | None = None,
        user_feedback: str | None = None,
        actor: MeetingActor | None = None,
    ) -> list[dict[str, Any]]:
        """
        获取慢思考脑主动观点/预警列表。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param category: 类型过滤
        :param min_severity: 最低严重度过滤
        :param user_feedback: 反馈状态过滤
        :param actor: 当前操作者身份（校验读权限）
        :return: 观点字典列表
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        insights = await MeetingDao.get_insights_by_meeting(
            query_db,
            meeting_id,
            category=category,
            min_severity=min_severity,
            user_feedback=user_feedback,
        )
        return [cls._serialize_model(item) for item in insights]

    @classmethod
    async def update_insight_feedback_services(
        cls,
        query_db: AsyncSession,
        insight_id: int,
        feedback_model: InsightFeedbackModel,
        *,
        actor: MeetingActor | None = None,
    ) -> CrudResponseModel:
        """
        更新参会人对小美观点的反馈（采纳/忽略）。

        :param query_db: 异步数据库会话
        :param insight_id: 观点ID
        :param feedback_model: 反馈请求模型
        :param actor: 当前操作者身份（校验会议读/参与权限）
        :return: 操作结果
        :raises ServiceException: 观点记录不存在或无权操作
        """
        insight = await MeetingDao.get_insight_by_id(query_db, insight_id)
        if not insight:
            raise ServiceException(message='观点预警记录不存在')
        meeting = await MeetingDao.get_meeting_by_id(query_db, insight.meeting_id)
        if not meeting:
            raise ServiceException(message='关联会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        try:
            await MeetingDao.update_insight_feedback_dao(query_db, insight_id, feedback_model.user_feedback)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message='反馈已记录')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def get_qa_logs_services(
        cls, query_db: AsyncSession, meeting_id: int, *, actor: MeetingActor | None = None
    ) -> list[dict[str, Any]]:
        """
        获取小美前台快对话问答历史记录。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param actor: 当前操作者身份（校验读权限）
        :return: 问答记录字典列表
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        qa_logs = await MeetingDao.get_qa_logs_by_meeting(query_db, meeting_id)
        return [cls._serialize_model(item) for item in qa_logs]

    @classmethod
    async def get_series_pending_actions_services(
        cls,
        query_db: AsyncSession,
        series_key: str,
        exclude_meeting_id: int | None = None,
        *,
        actor: MeetingActor | None = None,
    ) -> list[dict[str, Any]]:
        """带出同系列上次会议的未完成待办（上期复盘，仅限当前用户可见会议）。"""
        return await MeetingDao.get_series_pending_actions(query_db, series_key, exclude_meeting_id, actor=actor)

    # ========================== 参会人名册 ==========================

    @classmethod
    async def get_attendees_services(
        cls, query_db: AsyncSession, meeting_id: int, *, actor: MeetingActor | None = None
    ) -> list[dict[str, Any]]:
        """查询会议参会人名册。"""
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        rows = await MeetingDao.get_attendees_by_meeting(query_db, meeting_id)
        return [cls._serialize_model(row) for row in rows]

    @classmethod
    async def replace_attendees_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        attendees: list[dict[str, Any]],
        *,
        actor: MeetingActor | None = None,
    ) -> list[dict[str, Any]]:
        """整场替换参会人名册。"""
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='修改参会人')
        payload = [
            {
                'user_id': item.get('user_id') or item.get('userId'),
                'wecom_userid': item.get('wecom_userid') or item.get('wecomUserId') or '',
                'display_name': item.get('display_name') or item.get('displayName') or '',
                'role': item.get('role') or 'attendee',
            }
            for item in attendees
            if isinstance(item, dict)
        ]
        try:
            rows = await MeetingDao.replace_attendees(query_db, meeting_id, payload)
            await query_db.commit()
            return [cls._serialize_model(row) for row in rows]
        except Exception as exc:
            await query_db.rollback()
            raise exc
