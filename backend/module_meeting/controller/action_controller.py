from typing import Annotated, Any

from fastapi import Body, Path, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel, PageResponseModel, ResponseBaseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.vo.meeting_vo import ActionItemModel, ActionItemPageQueryModel
from module_meeting.service.action_service import ActionService
from module_meeting.service.meeting_access import resolve_meeting_actor
from utils.log_util import logger
from utils.response_util import ResponseUtil

action_controller = APIRouterPro(
    prefix='/meeting/action',
    order_num=22,
    tags=['智能会议-待办任务管理'],
    dependencies=[PreAuthDependency()],
)


@action_controller.get(
    '/list',
    summary='获取会议待办分页列表',
    description='支持按 meetingId、status、assigneeName、priority、taskTitle 筛选会议待办',
    response_model=PageResponseModel[ActionItemModel],
    dependencies=[UserInterfaceAuthDependency('meeting:action:list')],
)
async def get_action_list(
    request: Request,
    action_page_query: Annotated[ActionItemPageQueryModel, Query()],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await ActionService.get_action_list_services(query_db, action_page_query, is_page=True, actor=actor)
    logger.info('获取会议待办分页列表成功')
    return ResponseUtil.success(model_content=result)


@action_controller.post(
    '',
    summary='新增会议待办',
    description='手动新增一条会议行动项/待办任务',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:action:add')],
)
@Log(title='会议待办', business_type=BusinessType.INSERT)
async def add_action_item(
    request: Request,
    add_action: ActionItemModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    add_action.create_by = current_user.user.user_name
    add_action.update_by = current_user.user.user_name
    created = await ActionService.add_action_services(query_db, add_action, actor=actor)
    logger.info(f'新增会议待办成功: actionId={created.get("actionId")}')
    return ResponseUtil.success(msg='新增成功', data=created)


@action_controller.put(
    '',
    summary='编辑会议待办',
    description='修改待办标题、负责人、截止日期、优先级、状态等信息',
    response_model=ResponseBaseModel,
    dependencies=[UserInterfaceAuthDependency('meeting:action:edit')],
)
@Log(title='会议待办', business_type=BusinessType.UPDATE)
async def edit_action_item(
    request: Request,
    edit_action: ActionItemModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    edit_action.update_by = current_user.user.user_name
    result = await ActionService.edit_action_services(query_db, edit_action, actor=actor)
    logger.info(result.message)
    return ResponseUtil.success(msg=result.message)


@action_controller.delete(
    '/{action_ids}',
    summary='批量删除会议待办',
    description='按逗号分隔的待办ID批量删除待办事项',
    response_model=ResponseBaseModel,
    dependencies=[UserInterfaceAuthDependency('meeting:action:remove')],
)
@Log(title='会议待办', business_type=BusinessType.DELETE)
async def delete_action_items(
    request: Request,
    action_ids: Annotated[str, Path(description='逗号分隔的待办ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await ActionService.delete_action_services(query_db, action_ids, actor=actor)
    logger.info(result.message)
    return ResponseUtil.success(msg=result.message)


@action_controller.post(
    '/{action_id}/sync-feishu',
    summary='单条待办同步到飞书任务',
    description='将单条会议待办同步为飞书任务并返回 feishuTaskGuid',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:feishu:push')],
)
@Log(title='待办同步飞书', business_type=BusinessType.OTHER)
async def sync_action_to_feishu(
    request: Request,
    action_id: Annotated[int, Path(description='待办ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await ActionService.sync_action_to_feishu_services(
        query_db,
        action_id,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    logger.info(f'待办 {action_id} 同步飞书成功')
    return ResponseUtil.success(msg='同步飞书任务成功', data=result)


@action_controller.post(
    '/feishu/callback',
    summary='飞书任务状态回调（预留）',
    description='接收飞书任务状态变更回调并按 feishu_task_guid 幂等回写本地待办状态；当前闭环以轮询对账为准，此接口为公网回调预留',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:feishu:push')],
)
async def feishu_task_callback(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: dict[str, Any] = Body(default={}),
) -> Response:
    task_guid = str(payload.get('task_guid') or payload.get('taskGuid') or '').strip()
    status = str(payload.get('status') or '').strip()
    if not task_guid or status not in {'0', '1', '2', '3'}:
        return ResponseUtil.failure(msg='缺少 task_guid 或非法 status')
    from sqlalchemy import select  # noqa: PLC0415

    from module_meeting.entity.do.meeting_do import MtActionItem  # noqa: PLC0415

    action = (
        (await query_db.execute(select(MtActionItem).where(MtActionItem.feishu_task_guid == task_guid)))
        .scalars()
        .first()
    )
    if not action:
        return ResponseUtil.success(msg='未匹配到本地待办，忽略', data={'matched': False})
    if action.status == status:
        return ResponseUtil.success(msg='状态未变化，幂等忽略', data={'matched': True, 'changed': False})
    actor = await resolve_meeting_actor(query_db, current_user)
    await ActionService.edit_action_services(
        query_db,
        ActionItemModel(action_id=action.action_id, status=status, update_by='feishu-callback'),
        actor=actor,
    )
    return ResponseUtil.success(msg='回调回写成功', data={'matched': True, 'changed': True})
