import asyncio
import re
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from config.database import DataSourceRegistry
from exceptions.exception import ServiceException
from module_ai.minutes_analyzer import MinutesAnalyzer
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtMeeting, MtMinutes
from module_meeting.entity.vo.meeting_vo import MinutesAnalyzeRequestModel, MinutesUpdateModel, PushFeishuRequestModel
from utils.common_util import CamelCaseUtil, SqlalchemyUtil
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_ISO_DATE_LENGTH = 10


class MinutesService:
    """会议纪要与飞书一键同步服务层。"""

    # 进程内后台生成任务表：即使客户端中途刷新/断开，任务仍会独立完成落库
    _running_tasks: dict[int, asyncio.Task[dict[str, Any]]] = {}
    # 按会议记录队尾供状态查询，按版本复用排队中或执行中的分析。
    _running_analysis_tasks: dict[int, asyncio.Task[dict[str, Any]]] = {}
    _analysis_by_version: dict[tuple[int, int | None], asyncio.Task[dict[str, Any]]] = {}

    @classmethod
    def is_analyzing(cls, meeting_id: int) -> bool:
        task = cls._running_analysis_tasks.get(meeting_id)
        return task is not None and not task.done()

    @classmethod
    def is_generating(cls, meeting_id: int) -> bool:
        """判断指定会议是否有后台纪要生成任务正在运行。"""
        task = cls._running_tasks.get(meeting_id)
        return task is not None and not task.done()

    @staticmethod
    def _to_snake_dict(obj: Any) -> dict[str, Any]:
        """将 ORM 对象转换为 snake_case 字典并清理 Decimal 类型。"""
        data = SqlalchemyUtil.base_to_dict(obj, 'no_case')
        for key, value in list(data.items()):
            if isinstance(value, Decimal):
                data[key] = float(value)
        return data

    @staticmethod
    def _parse_optional_date(raw_value: Any) -> date | None:
        """宽松解析待办截止日期，无效值安全降级为 None。"""
        if raw_value is None or raw_value == '':
            return None
        if isinstance(raw_value, date):
            return raw_value
        if isinstance(raw_value, str):
            text = raw_value.strip()
            if len(text) >= _ISO_DATE_LENGTH:
                try:
                    return date.fromisoformat(text[:_ISO_DATE_LENGTH])
                except ValueError:
                    return None
        return None

    @staticmethod
    def _normalize_priority(raw_value: Any) -> str:
        """归一化待办优先级为 '1'/'2'/'3'。"""
        text = str(raw_value or '2').strip().lower()
        if text in {'1', 'high', 'p0', 'p1', '高'}:
            return '1'
        if text in {'3', 'low', 'p3', '低'}:
            return '3'
        return '2'

    @classmethod
    async def get_minutes_list_services(cls, query_db: AsyncSession, meeting_id: int) -> dict[str, Any]:
        """
        获取指定会议的全部纪要版本列表与最新正文。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :return: 含最新纪要与版本列表的字典
        :raises ServiceException: 会议不存在
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        minutes_list = await MeetingDao.get_minutes_list_by_meeting(query_db, meeting_id)
        versions = [CamelCaseUtil.transform_result(item) for item in minutes_list]
        generating = cls.is_generating(meeting_id)
        sync_map = await MeetingDao.get_meetings_minutes_sync_map(
            query_db,
            [meeting_id],
            generating_ids={meeting_id} if generating else set(),
        )
        sync = sync_map.get(meeting_id, {})
        return {
            'meetingId': meeting_id,
            'meetingTitle': meeting.title,
            'generating': generating,
            'analyzing': cls.is_analyzing(meeting_id),
            'minutesSyncStatus': sync.get('minutes_sync_status'),
            'needsMinutesRegenerate': bool(sync.get('needs_minutes_regenerate', False)),
            'pendingTranscriptCount': int(sync.get('pending_transcript_count', 0)),
            'minutesSyncHint': sync.get('minutes_sync_hint') or '',
            'latest': versions[0] if versions else None,
            'versions': versions,
        }

    @classmethod
    async def generate_minutes_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        operator_name: str = '',
        *,
        background_analysis: bool = False,
        strict_cloud: bool = False,
    ) -> dict[str, Any]:
        """
        在独立后台协程中生成新版本纪要并自动落库行动项。

        1. 若前端在生成中途刷新或断开连接，后台任务不会被取消，仍会完整落盘 MySQL；
        2. 若同一会议已在生成中，则复用现有后台任务避免重复调用大模型。
        """
        existing_meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not existing_meeting:
            raise ServiceException(message='会议不存在或已被删除')

        return await cls._generate_in_background(
            meeting_id,
            operator_name,
            background_analysis=background_analysis,
            strict_cloud=strict_cloud,
        )

    @classmethod
    async def _generate_in_background(
        cls,
        meeting_id: int,
        operator_name: str,
        *,
        background_analysis: bool = False,
        strict_cloud: bool = False,
    ) -> dict[str, Any]:
        task = cls._running_tasks.get(meeting_id)
        if task is None or task.done():
            task = asyncio.create_task(
                cls._run_generate_detached(
                    meeting_id,
                    operator_name,
                    background_analysis=background_analysis,
                    strict_cloud=strict_cloud,
                )
            )
            cls._running_tasks[meeting_id] = task

            def _cleanup(_t: asyncio.Task[Any]) -> None:
                if cls._running_tasks.get(meeting_id) is _t:
                    cls._running_tasks.pop(meeting_id, None)

            task.add_done_callback(_cleanup)

        # 使用 shield 保护后台任务不被客户端断开/刷新取消
        return await asyncio.shield(task)

    @classmethod
    async def _run_generate_detached(
        cls,
        meeting_id: int,
        operator_name: str = '',
        *,
        background_analysis: bool = False,
        strict_cloud: bool = False,
    ) -> dict[str, Any]:
        """使用独立数据库会话执行纪要生成与待办落库，避免依赖请求级生命周期。"""
        async with DataSourceRegistry.session(log_sql=False) as detached_db:
            return await cls._generate_minutes_core(
                detached_db,
                meeting_id,
                operator_name,
                background_analysis=background_analysis,
                strict_cloud=strict_cloud,
            )

    @classmethod
    async def _load_sources(
        cls, query_db: AsyncSession, meeting_id: int, structured: dict[str, Any] | None = None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        transcripts = await MeetingDao.get_transcripts_by_meeting(query_db, meeting_id, is_final=True)
        insights = await MeetingDao.get_insights_by_meeting(query_db, meeting_id)
        qa_logs = await MeetingDao.get_qa_logs_by_meeting(query_db, meeting_id)
        # 重分析旧版本时，只读取该版纪要覆盖的发言和问答。没有来源标记的历史记录沿用整场数据。
        source = structured.get('_source_meta') if isinstance(structured, dict) else None
        if isinstance(source, dict):
            max_turn, max_qa = source.get('max_transcript_id'), source.get('max_qa_id')
            if isinstance(max_turn, int):
                transcripts = [turn for turn in transcripts if turn.transcript_id <= max_turn]
            if isinstance(max_qa, int):
                qa_logs = [qa for qa in qa_logs if qa.qa_id <= max_qa]
        return (
            [cls._to_snake_dict(turn) for turn in transcripts],
            [cls._to_snake_dict(insight) for insight in insights],
            [cls._to_snake_dict(qa) for qa in qa_logs],
        )

    @classmethod
    async def _generate_minutes_core(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        operator_name: str = '',
        *,
        background_analysis: bool = False,
        strict_cloud: bool = False,
    ) -> dict[str, Any]:
        """
        基于逐字稿、观点预警和问答记录生成新版本纪要。

        自动保存拆解出的 mt_action_item 并将会议状态更新为 3（纪要已生成）。
        """
        from module_ai.minutes_generator import MinutesGenerator  # noqa: PLC0415

        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')

        meeting_dict = cls._to_snake_dict(meeting)
        transcripts, insights, qa_logs = await cls._load_sources(query_db, meeting_id)

        try:
            generated = await MinutesGenerator.generate(
                query_db,
                meeting_dict,
                transcripts,
                insights,
                qa_logs,
                allow_mock_fallback=not strict_cloud,
            )
        except RuntimeError as exc:
            raise ServiceException(message=str(exc)) from exc
        summary_md = str(generated.get('summary_md') or '').strip()
        if not summary_md:
            summary_md = f'# {meeting.title} 会议纪要\n\n暂无会议逐字稿内容。'
        structured_json = generated.get('structured_json')
        structured_payload = dict(structured_json) if isinstance(structured_json, dict) else {}
        structured_payload['_source_meta'] = {
            'max_transcript_id': max((int(t.get('transcript_id') or 0) for t in transcripts), default=0),
            'max_qa_id': max((int(q.get('qa_id') or 0) for q in qa_logs), default=0),
            'transcript_count': len(transcripts),
            'qa_count': len(qa_logs),
        }
        raw_actions = generated.get('action_items') or []

        next_version = await MeetingDao.get_next_minutes_version(query_db, meeting_id)

        try:
            db_minutes = await MeetingDao.add_minutes_dao(
                query_db,
                {
                    'meeting_id': meeting_id,
                    'version': next_version,
                    'summary_md': summary_md,
                    'structured_json': structured_payload,
                    'push_status': '0',
                    'create_by': operator_name,
                    'update_by': operator_name,
                },
            )

            actions_to_insert: list[dict[str, Any]] = []
            for item in raw_actions:
                if not isinstance(item, dict):
                    continue
                task_title = str(
                    item.get('task_title') or item.get('taskTitle') or item.get('title') or ''
                ).strip()
                if not task_title:
                    continue
                task_detail = str(
                    item.get('task_detail') or item.get('taskDetail') or item.get('detail') or ''
                ).strip()
                assignee_name = str(
                    item.get('assignee_name') or item.get('assigneeName') or item.get('assignee') or ''
                ).strip()
                actions_to_insert.append(
                    {
                        'meeting_id': meeting_id,
                        'minutes_id': db_minutes.minutes_id,
                        'task_title': task_title[:255],
                        'task_detail': task_detail[:1000],
                        'assignee_name': assignee_name[:64],
                        'assignee_user_id': item.get('assignee_user_id') or item.get('assigneeUserId'),
                        'feishu_open_id': str(item.get('feishu_open_id') or item.get('feishuOpenId') or '')[:128],
                        'priority': cls._normalize_priority(item.get('priority')),
                        'due_date': cls._parse_optional_date(item.get('due_date') or item.get('dueDate')),
                        'status': '0',
                        'create_by': operator_name,
                        'update_by': operator_name,
                    }
                )

            created_actions = await MeetingDao.add_actions_batch_dao(query_db, actions_to_insert)
            if not background_analysis:
                try:
                    report = await MinutesAnalyzer.analyze(
                        query_db,
                        meeting_dict,
                        transcripts,
                        insights,
                        qa_logs,
                        actions_to_insert,
                        minutes_dict=cls._to_snake_dict(db_minutes),
                        allow_mock_fallback=not strict_cloud,
                    )
                    # 插入时已 flush，必须重新赋值才能让 SQLAlchemy 跟踪 JSON 变化。
                    db_minutes.structured_json = {**structured_payload, 'analysisReport': report}
                except Exception as exc:
                    logger.warning(f'会议 {meeting_id} 的纪要分析失败，继续保存正文和行动项（{type(exc).__name__}）')
            await MeetingDao.update_meeting_status_dao(query_db, meeting_id, '3', update_by=operator_name)
            await query_db.commit()
            await query_db.refresh(db_minutes)

            if background_analysis:
                cls._spawn_analysis_task(meeting_id, db_minutes.minutes_id, operator_name)

            result = CamelCaseUtil.transform_result(db_minutes)
            result['actionCount'] = len(created_actions)
            result['actionItems'] = [CamelCaseUtil.transform_result(act) for act in created_actions]
            result['analyzing'] = cls.is_analyzing(meeting_id)
            return result
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def _analysis_target(
        cls, query_db: AsyncSession, meeting_id: int, minutes_id: int | None
    ) -> tuple[MtMeeting, MtMinutes | None]:
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        if minutes_id is None:
            versions = await MeetingDao.get_minutes_list_by_meeting(query_db, meeting_id)
            return meeting, versions[0] if versions else None
        minutes = await MeetingDao.get_minutes_by_id(query_db, minutes_id)
        if not minutes or minutes.meeting_id != meeting_id:
            raise ServiceException(message='指定的会议纪要不存在')
        return meeting, minutes

    @classmethod
    def _analysis_status(cls, meeting: MtMeeting, minutes: MtMinutes | None) -> dict[str, Any]:
        structured = minutes.structured_json if minutes else None
        report = None
        if isinstance(structured, dict):
            report = structured.get('analysisReport') or structured.get('analysis_report')
        return {
            'meetingId': meeting.meeting_id,
            'meetingTitle': meeting.title,
            'minutesId': minutes.minutes_id if minutes else None,
            'version': minutes.version if minutes else 0,
            'analyzing': cls.is_analyzing(meeting.meeting_id),
            'hasAnalysis': isinstance(report, dict) and bool(report),
            'analysisReport': report if isinstance(report, dict) and report else None,
        }

    @classmethod
    async def get_minutes_analysis_services(
        cls, query_db: AsyncSession, meeting_id: int, minutes_id: int | None = None
    ) -> dict[str, Any]:
        meeting, minutes = await cls._analysis_target(query_db, meeting_id, minutes_id)
        sync_map = await MeetingDao.get_meetings_minutes_sync_map(
            query_db, [meeting_id], generating_ids={meeting_id} if cls.is_generating(meeting_id) else set()
        )
        sync = sync_map.get(meeting_id, {})
        return {
            **cls._analysis_status(meeting, minutes),
            'needsMinutesRegenerate': bool(sync.get('needs_minutes_regenerate')),
            'minutesSyncHint': sync.get('minutes_sync_hint') or '',
        }

    @classmethod
    def _spawn_analysis_task(
        cls,
        meeting_id: int,
        minutes_id: int | None,
        operator_name: str = '',
    ) -> asyncio.Task[dict[str, Any]]:
        target = (meeting_id, minutes_id)
        running = cls._analysis_by_version.get(target)
        if running is not None and not running.done():
            return running

        previous = cls._running_analysis_tasks.get(meeting_id)

        async def run() -> dict[str, Any]:
            # 排队也在后台执行。只等前一个版本完成，不传播其他版本的结果或异常。
            if previous is not None and not previous.done():
                await asyncio.wait({previous})
            return await cls._run_analysis_detached(meeting_id, minutes_id, operator_name)

        task = asyncio.create_task(run())
        cls._running_analysis_tasks[meeting_id] = task
        cls._analysis_by_version[target] = task

        def cleanup(finished: asyncio.Task[dict[str, Any]]) -> None:
            if cls._analysis_by_version.get(target) is finished:
                cls._analysis_by_version.pop(target, None)
            if cls._running_analysis_tasks.get(meeting_id) is finished:
                cls._running_analysis_tasks.pop(meeting_id, None)
            if not finished.cancelled() and (error := finished.exception()):
                logger.warning(f'会议 {meeting_id} 的后台分析失败（{type(error).__name__}）')

        task.add_done_callback(cleanup)
        return task

    @classmethod
    async def analyze_minutes_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        request_model: MinutesAnalyzeRequestModel,
        operator_name: str = '',
    ) -> dict[str, Any]:
        meeting, minutes = await cls._analysis_target(query_db, meeting_id, request_model.minutes_id)
        status = cls._analysis_status(meeting, minutes)
        if status['hasAnalysis'] and not request_model.force_regenerate:
            return status

        # 在请求到达时固定版本，避免排队期间有新纪要生成导致目标漂移。
        minutes_id = status['minutesId']
        task = cls._spawn_analysis_task(meeting_id, minutes_id, operator_name)
        if request_model.background and not task.done():
            return {**status, 'analyzing': True}
        return await asyncio.shield(task)

    @classmethod
    async def _run_analysis_detached(
        cls, meeting_id: int, minutes_id: int | None, operator_name: str
    ) -> dict[str, Any]:
        # 复用正常的生成流程和任务表，首次分析与“生成纪要”同时触发也只创建一个版本。
        creating = minutes_id is None
        if creating:
            generated = await cls._generate_in_background(meeting_id, operator_name)
            minutes_id = generated['minutesId']

        async with DataSourceRegistry.session(log_sql=False) as db:
            meeting, minutes = await cls._analysis_target(db, meeting_id, minutes_id)
            if not minutes:
                raise ServiceException(message='会议纪要不存在')
            status = cls._analysis_status(meeting, minutes)
            status['analyzing'] = False
            if creating and status['hasAnalysis']:
                return status

            transcripts, insights, qa_logs = await cls._load_sources(db, meeting_id, minutes.structured_json)
            actions = await MeetingDao.get_actions_by_meeting(db, meeting_id, minutes_id=minutes.minutes_id)
            report = await MinutesAnalyzer.analyze(
                db,
                cls._to_snake_dict(meeting),
                transcripts,
                insights,
                qa_logs,
                [cls._to_snake_dict(action) for action in actions],
                minutes_dict=cls._to_snake_dict(minutes),
            )
            # 推理期间可能有人在线编辑。仅在合并写回时锁定并重读 JSON，保留最新正文和来源标记。
            await db.refresh(minutes, ['structured_json'], with_for_update=True)
            structured = dict(minutes.structured_json) if isinstance(minutes.structured_json, dict) else {}
            structured.pop('analysis_report', None)
            structured['analysisReport'] = report
            await MeetingDao.update_minutes_dao(
                db, minutes.minutes_id, {'structured_json': structured, 'update_by': operator_name}
            )
            await db.commit()
            return {**status, 'hasAnalysis': True, 'analysisReport': report}

    @staticmethod
    def _merge_edited_structure(previous: dict[str, Any] | None, edited: dict[str, Any]) -> dict[str, Any]:
        merged = dict(edited)
        if not isinstance(previous, dict):
            return merged
        if '_source_meta' in previous:
            merged.setdefault('_source_meta', previous['_source_meta'])
        # 显式传入任一别名（包括 null）均视为主动替换。
        if 'analysisReport' not in merged and 'analysis_report' not in merged:
            for key in ('analysisReport', 'analysis_report'):
                if key in previous:
                    merged[key] = previous[key]
        return merged

    @classmethod
    async def update_minutes_services(
        cls,
        query_db: AsyncSession,
        minutes_id: int,
        update_model: MinutesUpdateModel,
        operator_name: str = '',
    ) -> dict[str, Any]:
        """
        人工在线编辑会议纪要（支持原地更新或另存为新版本）。

        :param query_db: 异步数据库会话
        :param minutes_id: 纪要ID
        :param update_model: 编辑参数模型
        :param operator_name: 操作人用户名
        :return: 保存后的纪要 camelCase 字典
        :raises ServiceException: 纪要不存在
        """
        existing = await MeetingDao.get_minutes_by_id(query_db, minutes_id)
        if not existing:
            raise ServiceException(message='会议纪要不存在')

        try:
            merged_structured = existing.structured_json
            if update_model.structured_json is not None:
                await query_db.refresh(existing, ['structured_json'], with_for_update=True)
                merged_structured = cls._merge_edited_structure(existing.structured_json, update_model.structured_json)

            if update_model.create_new_version:
                next_version = await MeetingDao.get_next_minutes_version(query_db, existing.meeting_id)
                saved = await MeetingDao.add_minutes_dao(
                    query_db,
                    {
                        'meeting_id': existing.meeting_id,
                        'version': next_version,
                        'summary_md': update_model.summary_md,
                        'structured_json': merged_structured,
                        'push_status': '0',
                        'create_by': operator_name,
                        'update_by': operator_name,
                    },
                )
                await query_db.commit()
                await query_db.refresh(saved)
                return CamelCaseUtil.transform_result(saved)

            update_payload: dict[str, Any] = {
                'summary_md': update_model.summary_md,
                'update_by': operator_name,
            }
            if update_model.structured_json is not None:
                update_payload['structured_json'] = merged_structured
            await MeetingDao.update_minutes_dao(query_db, minutes_id, update_payload)
            await query_db.commit()
            refreshed = await MeetingDao.get_minutes_by_id(query_db, minutes_id)
            return CamelCaseUtil.transform_result(refreshed)
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def export_minutes_markdown_services(cls, query_db: AsyncSession, minutes_id: int) -> tuple[str, bytes]:
        """
        导出会议纪要为 Markdown 字节流。

        :param query_db: 异步数据库会话
        :param minutes_id: 纪要ID
        :return: (下载文件名, UTF-8 编码的 Markdown 字节)
        :raises ServiceException: 纪要不存在
        """
        minutes = await MeetingDao.get_minutes_by_id(query_db, minutes_id)
        if not minutes:
            raise ServiceException(message='会议纪要不存在')
        meeting = await MeetingDao.get_meeting_by_id(query_db, minutes.meeting_id)
        title = meeting.title if meeting else f'meeting_{minutes.meeting_id}'
        safe_title = re.sub(r'[\\/:*?"<>|\r\n]+', '_', title).strip('_') or f'meeting_{minutes.meeting_id}'
        filename = f'{safe_title}_v{minutes.version}.md'
        content_bytes = (minutes.summary_md or '').encode('utf-8')
        return filename, content_bytes

    @staticmethod
    def _synced_action_pairs(push_result: dict[str, Any]) -> list[tuple[int, str]]:
        synced_pairs: list[tuple[int, str]] = []
        raw_synced_list = (
            push_result.get('synced_actions')
            or push_result.get('syncedActions')
            or push_result.get('action_results')
            or []
        )
        if isinstance(raw_synced_list, list):
            for entry in raw_synced_list:
                if not isinstance(entry, dict):
                    continue
                aid = entry.get('action_id') or entry.get('actionId')
                guid = entry.get('feishu_task_guid') or entry.get('feishuTaskGuid') or entry.get('guid')
                if aid is not None and guid:
                    synced_pairs.append((int(aid), str(guid)))

        raw_guid_map = push_result.get('task_guid_map') or push_result.get('action_task_guids') or {}
        if isinstance(raw_guid_map, dict):
            for aid_key, guid_val in raw_guid_map.items():
                if guid_val:
                    synced_pairs.append((int(aid_key), str(guid_val)))

        return synced_pairs

    @classmethod
    async def push_minutes_to_feishu_services(  # noqa: PLR0912, PLR0915 - 推送/回执/多通道分支固定，拆分反而难读
        cls,
        query_db: AsyncSession,
        minutes_id: int,
        push_request: PushFeishuRequestModel,
        operator_name: str = '',
    ) -> dict[str, Any]:
        """
        一键同步飞书云文档、群卡片及关联待办。

        并回写 mt_minutes 与 mt_action_item.feishu_task_guid。

        :param query_db: 异步数据库会话
        :param minutes_id: 纪要ID
        :param push_request: 推送配置参数
        :param operator_name: 操作人用户名
        :return: 飞书同步回执字典
        :raises ServiceException: 纪要或会议不存在
        """
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        minutes = await MeetingDao.get_minutes_by_id(query_db, minutes_id)
        if not minutes:
            raise ServiceException(message='会议纪要不存在')
        meeting = await MeetingDao.get_meeting_by_id(query_db, minutes.meeting_id)
        if not meeting:
            raise ServiceException(message='关联会议不存在或已被删除')

        feishu_chat_id = (push_request.feishu_chat_id or meeting.feishu_chat_id or '').strip()

        actions_orm = await MeetingDao.get_actions_by_meeting(query_db, meeting.meeting_id, minutes_id=minutes_id)
        if not actions_orm:
            actions_orm = [
                act
                for act in await MeetingDao.get_actions_by_meeting(query_db, meeting.meeting_id)
                if act.status != '3'
            ]
        action_dicts = []
        for act in actions_orm:
            item = cls._to_snake_dict(act)
            if isinstance(item.get('due_date'), date):
                item['due_date'] = item['due_date'].isoformat()
            action_dicts.append(item)

        push_time = TimezoneUtil.utc_now()
        from module_push.channel import get_enabled_channels  # noqa: PLC0415

        channels = await get_enabled_channels(query_db)
        feishu_enabled = any(channel.name == 'feishu' for channel in channels)
        push_result: dict[str, Any] = {'mode': 'disabled'}
        if feishu_enabled:
            try:
                push_result = await FeishuService.push_minutes_bundle(
                    query_db,
                    meeting_id=meeting.meeting_id,
                    meeting_title=meeting.title,
                    version=minutes.version,
                    minutes_md=minutes.summary_md,
                    structured_json=minutes.structured_json or {},
                    action_items=action_dicts,
                    feishu_chat_id=feishu_chat_id,
                    sync_doc=push_request.sync_doc,
                    send_card=push_request.send_card,
                    sync_actions=push_request.sync_actions,
                )
            except Exception as exc:
                await MeetingDao.update_minutes_dao(
                    query_db,
                    minutes_id,
                    {'push_status': '2', 'push_time': push_time, 'update_by': operator_name},
                )
                await query_db.commit()
                raise ServiceException(message=f'同步飞书失败：{exc}') from exc

        doc_token = str(push_result.get('feishu_doc_token') or push_result.get('feishuDocToken') or '')
        doc_url = str(push_result.get('feishu_doc_url') or push_result.get('feishuDocUrl') or '')
        msg_id = str(push_result.get('feishu_msg_id') or push_result.get('feishuMsgId') or '')
        mode = str(push_result.get('mode') or 'mock')
        push_status = str(push_result.get('push_status') or push_result.get('pushStatus') or '1')

        synced_pairs = cls._synced_action_pairs(push_result)

        try:
            await MeetingDao.update_minutes_dao(
                query_db,
                minutes_id,
                {
                    'feishu_doc_token': doc_token or minutes.feishu_doc_token or '',
                    'feishu_doc_url': doc_url or minutes.feishu_doc_url or '',
                    'feishu_msg_id': msg_id or minutes.feishu_msg_id or '',
                    'push_status': push_status,
                    'push_time': push_time,
                    'update_by': operator_name,
                },
            )
            for aid, guid in synced_pairs:
                await MeetingDao.update_action_feishu_guid_dao(query_db, aid, guid, update_by=operator_name)
            await query_db.commit()
        except Exception as exc:
            await query_db.rollback()
            raise exc

        synced_count = push_result.get('synced_action_count')
        if synced_count is None:
            synced_count = push_result.get('syncedActionCount')
        if synced_count is None:
            synced_count = len(synced_pairs)

        # 非飞书通道（企微等）按同一开关下发等价纪要卡片；单通道失败不影响其他通道与主流程
        channel_results: dict[str, Any] = {}
        for channel in channels:
            if channel.name == 'feishu':
                continue
            try:
                channel_results[channel.name] = await channel.push_card(
                    query_db,
                    title=f'会议纪要：{meeting.title}（v{minutes.version}）',
                    markdown=minutes.summary_md or '',
                    url=doc_url,
                )
            except Exception as exc:
                logger.warning(f'纪要推送通道 {channel.name} 失败：{exc}')
                channel_results[channel.name] = {'ok': False, 'message': str(exc)}

        # 持久化企微推送状态，刷新或重启后不再回退为「尚未推送」
        wecom_result = channel_results.get('wecom')
        if wecom_result is not None:
            wecom_ok = bool(wecom_result.get('ok', True))
            await MeetingDao.update_minutes_dao(
                query_db,
                minutes_id,
                {
                    'wecom_push_status': '1' if wecom_ok else '2',
                    'wecom_push_time': push_time,
                    'wecom_push_message': str(wecom_result.get('message') or wecom_result.get('mode') or '')[:255],
                    'update_by': operator_name,
                },
            )
            await query_db.commit()

        return {
            'mode': mode,
            'feishuDocToken': doc_token,
            'feishuDocUrl': doc_url,
            'feishuMsgId': msg_id,
            'syncedActionCount': int(synced_count),
            'pushStatus': push_status,
            'pushTime': push_time,
            'channelResults': channel_results,
        }
