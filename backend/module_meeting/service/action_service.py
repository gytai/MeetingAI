from typing import Any, Literal, overload

from sqlalchemy.ext.asyncio import AsyncSession

from common.vo import CrudResponseModel, PageModel
from exceptions.exception import ServiceException
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.vo.meeting_vo import ActionItemModel, ActionItemPageQueryModel
from module_meeting.service.meeting_service import MeetingService
from utils.common_util import CamelCaseUtil


class ActionService:
    """会议行动项/待办任务服务层。"""

    @classmethod
    @overload
    async def get_action_list_services(
        cls, query_db: AsyncSession, query_object: ActionItemPageQueryModel, is_page: Literal[True] = True
    ) -> PageModel[dict[str, Any]]: ...

    @classmethod
    @overload
    async def get_action_list_services(
        cls, query_db: AsyncSession, query_object: ActionItemPageQueryModel, is_page: Literal[False]
    ) -> list[dict[str, Any]]: ...

    @classmethod
    async def get_action_list_services(
        cls, query_db: AsyncSession, query_object: ActionItemPageQueryModel, is_page: bool = True
    ) -> PageModel[dict[str, Any]] | list[dict[str, Any]]:
        """
        分页查询会议待办列表。

        :param query_db: 异步数据库会话
        :param query_object: 分页查询参数
        :param is_page: 是否分页
        :return: 分页对象或待办列表
        """
        return await MeetingDao.get_action_list(query_db, query_object, is_page=is_page)

    @classmethod
    async def add_action_services(cls, query_db: AsyncSession, action_model: ActionItemModel) -> dict[str, Any]:
        """
        手动新增会议待办。

        :param query_db: 异步数据库会话
        :param action_model: 待办入参模型
        :return: 新增的待办 camelCase 字典
        :raises ServiceException: 会议ID/待办标题缺失或会议不存在
        """
        if not action_model.meeting_id:
            raise ServiceException(message='所属会议ID不能为空')
        task_title = (action_model.task_title or '').strip()
        if not task_title:
            raise ServiceException(message='待办标题不能为空')

        meeting = await MeetingDao.get_meeting_by_id(query_db, action_model.meeting_id)
        if not meeting:
            raise ServiceException(message='所属会议不存在或已被删除')

        payload: dict[str, Any] = {
            'meeting_id': action_model.meeting_id,
            'minutes_id': action_model.minutes_id,
            'task_title': task_title,
            'task_detail': action_model.task_detail or '',
            'assignee_name': action_model.assignee_name or '',
            'assignee_user_id': action_model.assignee_user_id,
            'feishu_open_id': action_model.feishu_open_id or '',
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
    async def edit_action_services(cls, query_db: AsyncSession, action_model: ActionItemModel) -> CrudResponseModel:
        """
        编辑会议待办信息。

        :param query_db: 异步数据库会话
        :param action_model: 待办编辑模型
        :return: 操作结果
        :raises ServiceException: 待办ID为空或记录不存在
        """
        if not action_model.action_id:
            raise ServiceException(message='待办ID不能为空')
        existing = await MeetingDao.get_action_by_id(query_db, action_model.action_id)
        if not existing:
            raise ServiceException(message='待办事项不存在')

        allowed_fields = {
            'task_title',
            'task_detail',
            'assignee_name',
            'assignee_user_id',
            'feishu_open_id',
            'priority',
            'due_date',
            'status',
            'update_by',
        }
        raw_update = action_model.model_dump(exclude_unset=True)
        update_data = {k: v for k, v in raw_update.items() if k in allowed_fields}
        if 'task_title' in update_data:
            title = str(update_data['task_title'] or '').strip()
            if not title:
                raise ServiceException(message='待办标题不能为空')
            update_data['task_title'] = title

        try:
            await MeetingDao.edit_action_dao(query_db, action_model.action_id, update_data)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message='修改成功')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def delete_action_services(cls, query_db: AsyncSession, action_ids: str) -> CrudResponseModel:
        """
        批量删除待办事项。

        :param query_db: 异步数据库会话
        :param action_ids: 逗号分隔的待办ID
        :return: 操作结果
        """
        id_list = MeetingService.parse_ids(action_ids, '待办ID')
        try:
            await MeetingDao.delete_actions_dao(query_db, id_list)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message='删除成功')
        except Exception as exc:
            await query_db.rollback()
            raise exc

    @classmethod
    async def sync_action_to_feishu_services(
        cls, query_db: AsyncSession, action_id: int, operator_name: str = ''
    ) -> dict[str, Any]:
        """
        将单条待办同步为飞书任务并回写 feishu_task_guid。

        :param query_db: 异步数据库会话
        :param action_id: 待办ID
        :param operator_name: 操作人用户名
        :return: 同步结果字典
        :raises ServiceException: 待办不存在或飞书同步失败
        """
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        action = await MeetingDao.get_action_by_id(query_db, action_id)
        if not action:
            raise ServiceException(message='待办事项不存在')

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
