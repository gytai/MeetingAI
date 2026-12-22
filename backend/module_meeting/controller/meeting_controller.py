from typing import Annotated, Any

from fastapi import Body, Header, Path, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel, PageResponseModel, ResponseBaseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.vo.meeting_vo import (
    InsightFeedbackModel,
    InsightModel,
    MeetingAttendeeModel,
    MeetingDetailModel,
    MeetingEndRequestModel,
    MeetingModel,
    MeetingPageQueryModel,
    QaLogModel,
    TranscriptModel,
)
from module_meeting.service.meeting_access import resolve_meeting_actor
from module_meeting.service.meeting_service import MeetingService
from utils.log_util import logger
from utils.response_util import ResponseUtil

meeting_controller = APIRouterPro(
    prefix='/meeting',
    order_num=25,
    tags=['智能会议-会议管理'],
    dependencies=[PreAuthDependency()],
)


# 固定路径必须位于 /{meeting_id} 动态路径之前，防止 FastAPI 路径拦截
@meeting_controller.get(
    '/list',
    summary='获取会议分页列表',
    description='分页查询未删除会议列表，支持按标题、状态、日期范围筛选',
    response_model=PageResponseModel[MeetingModel],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:list')],
)
async def get_meeting_list(
    request: Request,
    meeting_page_query: Annotated[MeetingPageQueryModel, Query()],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MeetingService.get_meeting_list_services(query_db, meeting_page_query, is_page=True, actor=actor)
    logger.info('获取会议分页列表成功')
    return ResponseUtil.success(model_content=result)


@meeting_controller.get(
    '/idempotency',
    summary='按幂等键查询已建会议',
    description='建会响应丢失后按 X-Idempotency-Key 反查已绑定的真实会议；未命中返回 data 为 null，不会新建会议',
    response_model=DataResponseModel[MeetingModel | None],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_by_idempotency_key(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    key: Annotated[str, Query(description='客户端幂等键（约定传 localMeetingId）')],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    found = await MeetingService.get_meeting_by_idempotency_key_services(
        query_db, idempotency_key=key, operator_name=current_user.user.user_name, actor=actor
    )
    logger.info(f'按幂等键查询会议: key={key}, hit={found is not None}')
    return ResponseUtil.success(data=found)


@meeting_controller.patch(
    '/insight/{insight_id}/feedback',
    summary='标记观点采纳/忽略反馈',
    description='参会人对小美慢思考脑主动观点标记反馈（1已采纳 / 2已忽略）',
    response_model=ResponseBaseModel,
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:control')],
)
@Log(title='会议观点反馈', business_type=BusinessType.UPDATE)
async def update_insight_feedback(
    request: Request,
    insight_id: Annotated[int, Path(description='观点ID')],
    feedback_model: InsightFeedbackModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MeetingService.update_insight_feedback_services(query_db, insight_id, feedback_model, actor=actor)
    logger.info(f'观点 {insight_id} 反馈更新成功: {feedback_model.user_feedback}')
    return ResponseUtil.success(msg=result.message)


@meeting_controller.post(
    '',
    summary='创建新会议',
    description='创建一场新的智能会议并配置唤醒词、预设规则、插话策略与关联飞书群；带 X-Idempotency-Key 时按账号幂等，同键重试返回同一真实 meetingId',
    response_model=DataResponseModel[MeetingModel],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:add')],
)
@Log(title='智能会议', business_type=BusinessType.INSERT)
async def add_meeting(
    request: Request,
    add_meeting_model: MeetingModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    idempotency_key: Annotated[str | None, Header(alias='X-Idempotency-Key')] = None,
) -> Response:
    add_meeting_model.create_by = current_user.user.user_name
    add_meeting_model.update_by = current_user.user.user_name
    if add_meeting_model.host_user_id is None:
        add_meeting_model.host_user_id = current_user.user.user_id
    if not add_meeting_model.host_user_name:
        add_meeting_model.host_user_name = current_user.user.nick_name or current_user.user.user_name
    if add_meeting_model.dept_id is None:
        add_meeting_model.dept_id = current_user.user.dept_id

    created = await MeetingService.add_meeting_services(
        query_db, add_meeting_model, idempotency_key=idempotency_key
    )
    logger.info(f'新增会议成功: meetingId={created.get("meetingId")}')
    return ResponseUtil.success(msg='新增成功', data=created)


@meeting_controller.put(
    '',
    summary='修改会议配置',
    description='修改会议主题、背景说明、预设规则、唤醒词、插话策略、严重度门槛、冷却时长及飞书群',
    response_model=ResponseBaseModel,
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='智能会议', business_type=BusinessType.UPDATE)
async def edit_meeting(
    request: Request,
    edit_meeting_model: MeetingModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    edit_meeting_model.update_by = current_user.user.user_name
    result = await MeetingService.edit_meeting_services(query_db, edit_meeting_model, actor=actor)
    logger.info(result.message)
    return ResponseUtil.success(msg=result.message)


@meeting_controller.post(
    '/{meeting_id}/start',
    summary='开始会议',
    description='将会议状态置为进行中（1），写入开始时间并初始化 Redis 实时会话态',
    response_model=DataResponseModel[MeetingDetailModel],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:control')],
)
@Log(title='开始会议', business_type=BusinessType.UPDATE)
async def start_meeting(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    detail = await MeetingService.start_meeting_services(
        query_db,
        meeting_id,
        redis=request.app.state.redis,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    logger.info(f'会议 {meeting_id} 已开始')
    return ResponseUtil.success(msg='会议已开始', data=detail.model_dump(by_alias=True))


@meeting_controller.post(
    '/{meeting_id}/end',
    summary='结束会议',
    description='结束会议并释放实时协程，可选自动触发结构化会议纪要生成',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:control')],
)
@Log(title='结束会议', business_type=BusinessType.UPDATE)
async def end_meeting(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    end_request: Annotated[MeetingEndRequestModel | None, Body()] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    payload = end_request or MeetingEndRequestModel()
    msg, result_data = await MeetingService.end_meeting_services(
        query_db,
        meeting_id,
        payload,
        redis=request.app.state.redis,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    logger.info(f'会议 {meeting_id} 已结束: {msg}')
    return ResponseUtil.success(msg=msg, data=result_data)


@meeting_controller.get(
    '/{meeting_id}/transcripts',
    summary='获取会议逐字稿列表',
    description='按序号升序返回会议实时/精校逐字稿，支持按 isFinal 和 speakerLabel 过滤',
    response_model=DataResponseModel[list[TranscriptModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_transcripts(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    is_final: Annotated[bool | None, Query(alias='isFinal', description='是否最终定稿句')] = None,
    speaker_label: Annotated[str | None, Query(alias='speakerLabel', description='说话人标签')] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    rows = await MeetingService.get_transcripts_services(
        query_db,
        meeting_id,
        is_final=is_final,
        speaker_label=speaker_label,
        actor=actor,
    )
    logger.info(f'获取会议 {meeting_id} 逐字稿成功，共 {len(rows)} 条')
    return ResponseUtil.success(data=rows)


@meeting_controller.get(
    '/{meeting_id}/insights',
    summary='获取慢思考脑主动观点与预警列表',
    description='获取指定会议的慢思考脑主动观点/挑错预警列表，支持按 category、minSeverity、userFeedback 过滤',
    response_model=DataResponseModel[list[InsightModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_insights(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    category: Annotated[str | None, Query(description='观点分类')] = None,
    min_severity: Annotated[int | None, Query(alias='minSeverity', ge=1, le=10, description='最低严重度')] = None,
    user_feedback: Annotated[str | None, Query(alias='userFeedback', description='反馈状态（0/1/2）')] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    rows = await MeetingService.get_insights_services(
        query_db,
        meeting_id,
        category=category,
        min_severity=min_severity,
        user_feedback=user_feedback,
        actor=actor,
    )
    logger.info(f'获取会议 {meeting_id} 主动观点成功，共 {len(rows)} 条')
    return ResponseUtil.success(data=rows)


@meeting_controller.get(
    '/{meeting_id}/qa-logs',
    summary='获取小美前台快对话问答历史',
    description='获取指定会议的问答与打断记录列表',
    response_model=DataResponseModel[list[QaLogModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_qa_logs(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    rows = await MeetingService.get_qa_logs_services(query_db, meeting_id, actor=actor)
    logger.info(f'获取会议 {meeting_id} 问答历史成功，共 {len(rows)} 条')
    return ResponseUtil.success(data=rows)


@meeting_controller.get(
    '/{meeting_id}/attendees',
    summary='获取会议参会人名册',
    description='获取指定会议的参会人名单（企微选人组件写入）',
    response_model=DataResponseModel[list[MeetingAttendeeModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_attendees(
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    rows = await MeetingService.get_attendees_services(query_db, meeting_id, actor=actor)
    return ResponseUtil.success(data=rows)


@meeting_controller.put(
    '/{meeting_id}/attendees',
    summary='整场替换会议参会人名册',
    description='按传入名单整场替换会议参会人（企微 userid / 姓名 / 角色）',
    response_model=DataResponseModel[list[MeetingAttendeeModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='智能会议-参会人', business_type=BusinessType.UPDATE)
async def put_meeting_attendees(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    attendees: Annotated[list[dict[str, Any]], Body(description='参会人名单')],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    rows = await MeetingService.replace_attendees_services(query_db, meeting_id, attendees, actor=actor)
    return ResponseUtil.success(msg='参会人已更新', data=rows)


@meeting_controller.delete(
    '/{meeting_ids}',
    summary='批量逻辑删除会议',
    description='按逗号分隔的会议ID批量逻辑删除会议（置 del_flag=2）',
    response_model=ResponseBaseModel,
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:remove')],
)
@Log(title='智能会议', business_type=BusinessType.DELETE)
async def delete_meetings(
    request: Request,
    meeting_ids: Annotated[str, Path(description='逗号分隔的会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MeetingService.delete_meeting_services(
        query_db,
        meeting_ids,
        update_by=current_user.user.user_name,
        actor=actor,
    )
    logger.info(result.message)
    return ResponseUtil.success(msg=result.message)


@meeting_controller.get(
    '/{meeting_id}',
    summary='获取会议详情',
    description='获取会议基础信息及关联统计计数（逐字稿数、观点数、问答数、待办数、最新纪要版本）',
    response_model=DataResponseModel[MeetingDetailModel],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_detail(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    detail = await MeetingService.get_meeting_detail_services(query_db, meeting_id, actor=actor)
    logger.info(f'获取会议 {meeting_id} 详情成功')
    return ResponseUtil.success(data=detail.model_dump(by_alias=True))


@meeting_controller.get(
    '/series/pending',
    summary='带出同系列上次未完成待办',
    description='按 series_key 查询同系列最近一次会议的未完成待办，供新建会议时上期复盘带出',
    response_model=DataResponseModel[list[dict[str, Any]]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_series_pending_actions(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    series_key: str = Query(..., alias='seriesKey', description='会议系列归属键'),
    exclude_meeting_id: int | None = Query(default=None, alias='excludeMeetingId', description='排除的会议ID'),
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    data = await MeetingService.get_series_pending_actions_services(
        query_db, series_key, exclude_meeting_id, actor=actor
    )
    return ResponseUtil.success(data=data)
