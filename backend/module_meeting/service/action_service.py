from typing import Any, Literal, overload

from sqlalchemy.ext.asyncio import AsyncSession

from common.vo import CrudResponseModel, PageModel
from exceptions.exception import ServiceException
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.vo.meeting_vo import ActionItemModel, ActionItemPageQueryModel
from module_meeting.service.meeting_access import (
    MeetingActor,
    _get_configured_corp_id,
    assert_meeting_manageable,
    can_manage_meeting,
    is_action_assignee,
)
from module_meeting.service.meeting_service import MeetingService
from utils.common_util import CamelCaseUtil
from utils.time_util import TimezoneUtil


class ActionService:
    """会议行动项/待办任务服务层。"""

    @classmethod
    @overload
    async def get_action_list_services(
        cls,
        query_db: AsyncSession,
        query_object: ActionItemPageQueryModel,
        is_page: Literal[True] = True,
        *,
        actor: MeetingActor | None = None,
    ) -> PageModel[dict[str, Any]]: ...

    @classmethod
    @overload
    async def get_action_list_services(
        cls,
        query_db: AsyncSession,
        query_object: ActionItemPageQueryModel,
        is_page: Literal[False],
        *,
        actor: MeetingActor | None = None,
    ) -> list[dict[str, Any]]: ...

    @classmethod
    async def get_action_list_services(
        cls,
        query_db: AsyncSession,
        query_object: ActionItemPageQueryModel,
        is_page: bool = True,
        *,
        actor: MeetingActor | None = None,
    ) -> PageModel[dict[str, Any]] | list[dict[str, Any]]:
        """
        分页查询会议待办列表。

        :param query_db: 异步数据库会话
        :param query_object: 分页查询参数
        :param is_page: 是否分页
        :param actor: 当前操作者身份（用于数据隔离过滤）
        :return: 分页对象或待办列表
        """
        return await MeetingDao.get_action_list(query_db, query_object, is_page=is_page, actor=actor)

    @classmethod
    async def add_action_services(
        cls, query_db: AsyncSession, action_model: ActionItemModel, *, actor: MeetingActor | None = None
    ) -> dict[str, Any]:
        """
        手动新增会议待办。

        :param query_db: 异步数据库会话
        :param action_model: 待办入参模型
        :param actor: 当前操作者身份（校验管理写权限）
        :return: 新增的待办 camelCase 字典
        :raises ServiceException: 会议ID/待办标题缺失、会议不存在或无权新增
        """
        if not action_model.meeting_id:
            raise ServiceException(message='所属会议ID不能为空')
        task_title = (action_model.task_title or '').strip()
        if not task_title:
            raise ServiceException(message='待办标题不能为空')

        meeting = await MeetingDao.get_meeting_by_id(query_db, action_model.meeting_id)
        if not meeting:
            raise ServiceException(message='所属会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='新增会议待办')

        assignee_user_id = action_model.assignee_user_id
        wecom_userid = (action_model.wecom_userid or '').strip()
        if assignee_user_id is not None and not wecom_userid:
            bind = await MeetingDao.get_bind_by_user_id(query_db, assignee_user_id)
            if bind and bind.wecom_userid:
                wecom_userid = bind.wecom_userid.strip()
        elif wecom_userid and assignee_user_id is None:
            corp_id = await _get_configured_corp_id(query_db)
            bind = await MeetingDao.get_bind_by_wecom_userid(query_db, wecom_userid, corp_id=corp_id)
            if bind and bind.user_id is not None:
                assignee_user_id = int(bind.user_id)

        payload: dict[str, Any] = {
            'meeting_id': action_model.meeting_id,
            'minutes_id': action_model.minutes_id,
            'task_title': task_title,
            'task_detail': action_model.task_detail or '',
            'assignee_name': action_model.assignee_name or '',
            'assignee_user_id': assignee_user_id,
            'feishu_open_id': action_model.feishu_open_id or '',
            'wecom_userid': wecom_userid[:128],
            'priority': action_model.priority or '2',
            'due_date': action_model.due_date,
            'feishu_task_guid': action_model.feishu_task_guid or '',
            'status': action_model.status or '0',
            'create_by': action_model.create_by or '',
            'update_by': action_model.update_by or '',
        }
        try:
            db_action = await MeetingDao.add_action_dao(query_db, payload)
            await query_db.commit()
            await query_db.refresh(db_action)
            result = CamelCaseUtil.transform_result(db_action)
            result['meetingTitle'] = meeting.title
            return result
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def edit_action_services(
        cls, query_db: AsyncSession, action_model: ActionItemModel, *, actor: MeetingActor | None = None
    ) -> CrudResponseModel:
        """
        编辑会议待办信息。

        - 会议发起人/主持人/管理员：可修改待办全部字段；
        - 待办责任人本人（非会议管理者）：仅可更新待办状态（开始处理/完成/重开）。

        :param query_db: 异步数据库会话
        :param action_model: 待办编辑模型
        :param actor: 当前操作者身份
        :return: 操作结果
        :raises ServiceException: 待办ID为空、记录不存在或无权编辑
        """
        if not action_model.action_id:
            raise ServiceException(message='待办ID不能为空')
        existing = await MeetingDao.get_action_by_id(query_db, action_model.action_id)
        if not existing:
            raise ServiceException(message='待办事项不存在')

        is_manager = True
        if actor is not None:
            meeting = await MeetingDao.get_meeting_by_id(query_db, existing.meeting_id)
            if not meeting:
                raise ServiceException(message='所属会议不存在或已被删除')
            is_manager = can_manage_meeting(meeting, actor)
            if not is_manager and not is_action_assignee(existing, actor):
                raise ServiceException(
                    message='MEETING_ACCESS_DENIED：仅会议发起人、主持人、管理员或待办责任人可修改该待办'
                )

        allowed_fields = (
            {
                'task_title',
                'task_detail',
                'assignee_name',
                'assignee_user_id',
                'feishu_open_id',
                'wecom_userid',
                'priority',
                'due_date',
                'status',
                'update_by',
            }
            if is_manager
            else {'status', 'update_by'}
        )
        raw_update = action_model.model_dump(exclude_unset=True)
        if not is_manager:
            # 责任人允许带上未改动的原值字段（兼容移动端整表提交），但若企图修改任意非状态字段则明确拒绝
            protected_fields = (
                'task_title',
                'task_detail',
                'assignee_name',
                'assignee_user_id',
                'feishu_open_id',
                'wecom_userid',
                'priority',
                'due_date',
            )
            for field in protected_fields:
                if field not in raw_update:
                    continue
                new_val = raw_update[field]
                old_val = getattr(existing, field, None)
                if isinstance(new_val, str) or isinstance(old_val, str):
                    if str(new_val or '').strip() != str(old_val or '').strip():
                        raise ServiceException(
                            message='MEETING_ACCESS_DENIED：待办责任人仅允许更新待办状态，无权修改其他字段'
                        )
                elif new_val != old_val:
                    raise ServiceException(
                        message='MEETING_ACCESS_DENIED：待办责任人仅允许更新待办状态，无权修改其他字段'
                    )

        update_data = {k: v for k, v in raw_update.items() if k in allowed_fields}
        if not is_manager and 'status' not in update_data:
            raise ServiceException(message='MEETING_ACCESS_DENIED：待办责任人仅允许更新待办状态')

        # 管理者改派待办责任人时，原子同步 assignee_user_id 与 wecom_userid，防止旧责任人残留访问权
        if is_manager:
            has_uid = 'assignee_user_id' in update_data
            has_wecom = 'wecom_userid' in update_data
            if has_uid and not has_wecom:
                new_uid = update_data['assignee_user_id']
                if new_uid is None:
                    update_data['wecom_userid'] = ''
                else:
                    bind = await MeetingDao.get_bind_by_user_id(query_db, int(new_uid))
                    update_data['wecom_userid'] = (bind.wecom_userid or '').strip() if bind else ''
            elif has_wecom and not has_uid:
                new_wecom = str(update_data['wecom_userid'] or '').strip()
                update_data['wecom_userid'] = new_wecom[:128]
                if not new_wecom:
                    update_data['assignee_user_id'] = None
                else:
                    corp_id = await _get_configured_corp_id(query_db)
                    bind = await MeetingDao.get_bind_by_wecom_userid(query_db, new_wecom, corp_id=corp_id)
                    update_data['assignee_user_id'] = int(bind.user_id) if bind and bind.user_id is not None else None
            elif has_wecom:
                update_data['wecom_userid'] = str(update_data['wecom_userid'] or '').strip()[:128]
        if 'task_title' in update_data:
            title = str(update_data['task_title'] or '').strip()
            if not title:
                raise ServiceException(message='待办标题不能为空')
            update_data['task_title'] = title
        if 'status' in update_data:
            if update_data['status'] == '2' and existing.status != '2':
                update_data['completed_time'] = TimezoneUtil.utc_now()
            elif update_data['status'] != '2' and existing.completed_time is not None:
                update_data['completed_time'] = None

        try:
            await MeetingDao.edit_action_dao(query_db, action_model.action_id, update_data)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message='修改成功')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def delete_action_services(
        cls, query_db: AsyncSession, action_ids: str, *, actor: MeetingActor | None = None
    ) -> CrudResponseModel:
        """
        批量删除待办事项（仅会议发起人/主持人/管理员可删）。

        :param query_db: 异步数据库会话
        :param action_ids: 逗号分隔的待办ID
        :param actor: 当前操作者身份
        :return: 操作结果
        """
        id_list = MeetingService.parse_ids(action_ids, '待办ID')
        if actor is not None:
            for aid in id_list:
                action = await MeetingDao.get_action_by_id(query_db, aid)
                if action is None:
                    continue
                meeting = await MeetingDao.get_meeting_by_id(query_db, action.meeting_id)
                if meeting is None:
                    raise ServiceException(message='所属会议不存在或已被删除')
                assert_meeting_manageable(meeting, actor, action_label='删除会议待办')
        try:
            await MeetingDao.delete_actions_dao(query_db, id_list)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message='删除成功')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def sync_action_to_feishu_services(
        cls,
        query_db: AsyncSession,
        action_id: int,
        operator_name: str = '',
        *,
        actor: MeetingActor | None = None,
    ) -> dict[str, Any]:
        """
        将单条待办同步为飞书任务并回写 feishu_task_guid。

        :param query_db: 异步数据库会话
        :param action_id: 待办ID
        :param operator_name: 操作人用户名
        :param actor: 当前操作者身份（校验管理写权限）
        :return: 同步结果字典
        :raises ServiceException: 待办不存在、无权操作或飞书同步失败
        """
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        action = await MeetingDao.get_action_by_id(query_db, action_id)
        if not action:
            raise ServiceException(message='待办事项不存在')
        if actor is not None:
            meeting = await MeetingDao.get_meeting_by_id(query_db, action.meeting_id)
            if not meeting:
                raise ServiceException(message='所属会议不存在或已被删除')
            assert_meeting_manageable(meeting, actor, action_label='同步待办到飞书')

        try:
            sync_result = await FeishuService.sync_single_action(
                query_db,
                action_id=action.action_id,
                task_title=action.task_title,
                task_detail=action.task_detail or '',
                assignee_name=action.assignee_name or '',
                feishu_open_id=action.feishu_open_id or '',
                due_date=action.due_date.isoformat() if action.due_date else None,
            )
        except Exception as exc:
            raise ServiceException(message=f'同步飞书待办失败：{exc}') from exc

        feishu_task_guid = str(
            sync_result.get('feishu_task_guid')
            or sync_result.get('feishuTaskGuid')
            or sync_result.get('guid')
            or ''
        )
        if feishu_task_guid:
            try:
                await MeetingDao.update_action_feishu_guid_dao(
                    query_db, action_id, feishu_task_guid, update_by=operator_name
                )
                await query_db.commit()
            except Exception as exc:
                await query_db.rollback()
                raise exc

        return {
            'actionId': action_id,
            'feishuTaskGuid': feishu_task_guid,
            'mode': sync_result.get('mode', 'mock'),
            'taskUrl': sync_result.get('task_url') or sync_result.get('taskUrl') or '',
        }
