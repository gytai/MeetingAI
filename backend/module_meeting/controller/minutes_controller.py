import io
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Body, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.vo.meeting_vo import MinutesAnalyzeRequestModel, MinutesUpdateModel, PushFeishuRequestModel
from module_meeting.service.meeting_access import resolve_meeting_actor
from module_meeting.service.minutes_service import MinutesService
from utils.log_util import logger
from utils.response_util import ResponseUtil

minutes_controller = APIRouterPro(
    prefix='/meeting/minutes',
    order_num=21,
    tags=['智能会议-会议纪要管理'],
    dependencies=[PreAuthDependency()],
)


@minutes_controller.get(
    '/{meeting_id}',
    summary='获取会议纪要版本列表与最新正文',
    description='获取指定会议的全部纪要版本列表与最新版本正文',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_minutes(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MinutesService.get_minutes_list_services(query_db, meeting_id, actor=actor)
    logger.info(f'获取会议 {meeting_id} 纪要列表成功')
    return ResponseUtil.success(data=result)


@minutes_controller.post(
    '/{meeting_id}/generate',
    summary='生成结构化会议纪要',
    description='基于逐字稿、采纳观点和问答记录调用强推理模型生成新版本纪要并自动拆解待办',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:minutes:edit')],
)
@Log(title='生成会议纪要', business_type=BusinessType.INSERT, response_log_mode='summary')
async def generate_meeting_minutes(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MinutesService.generate_minutes_services(
        query_db,
        meeting_id,
        operator_name=current_user.user.user_name,
        background_analysis=True,
        strict_cloud=True,
        actor=actor,
    )
    logger.info(f'生成会议 {meeting_id} 纪要成功，版本 v{result.get("version")}')
    return ResponseUtil.success(msg='结构化纪要生成成功', data=result)


@minutes_controller.get(
    '/{meeting_id}/analysis',
    summary='获取会议纪要深度分析',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_minutes_analysis(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    minutes_id: Annotated[int | None, Query(alias='minutesId')] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    report = await MinutesService.get_minutes_analysis_services(query_db, meeting_id, minutes_id, actor=actor)
    return ResponseUtil.success(data=report)


@minutes_controller.post(
    '/{meeting_id}/analyze',
    summary='生成会议纪要分析',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:minutes:edit')],
)
@Log(title='生成会议纪要分析', business_type=BusinessType.OTHER, response_log_mode='summary')
async def analyze_meeting_minutes(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    analyze_request: Annotated[MinutesAnalyzeRequestModel | None, Body()] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    report = await MinutesService.analyze_minutes_services(
        query_db,
        meeting_id,
        analyze_request or MinutesAnalyzeRequestModel(),
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    return ResponseUtil.success(msg='会议纪要分析生成成功', data=report)


@minutes_controller.put(
    '/{minutes_id}',
    summary='在线编辑会议纪要',
    description='人工在线编辑会议纪要 Markdown，支持原地保存或另存为新版本',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:minutes:edit')],
)
@Log(
    title='编辑会议纪要',
    business_type=BusinessType.UPDATE,
    request_log_mode='summary',
    response_log_mode='summary',
)
async def update_meeting_minutes(
    request: Request,
    minutes_id: Annotated[int, Path(description='纪要ID')],
    update_model: MinutesUpdateModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MinutesService.update_minutes_services(
        query_db,
        minutes_id,
        update_model,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    logger.info(f'更新会议纪要 {minutes_id} 成功')
    return ResponseUtil.success(msg='纪要保存成功', data=result)


@minutes_controller.get(
    '/{minutes_id}/export',
    summary='导出会议纪要为 Markdown 文件',
    description='以附件流形式下载指定版本的会议纪要 Markdown 文件',
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def export_meeting_minutes(
    request: Request,
    minutes_id: Annotated[int, Path(description='纪要ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> StreamingResponse:
    actor = await resolve_meeting_actor(query_db, current_user)
    filename, content_bytes = await MinutesService.export_minutes_markdown_services(query_db, minutes_id, actor=actor)
    encoded_filename = quote(filename)
    headers = {
        'Content-Disposition': f"attachment; filename=\"minutes_{minutes_id}.md\"; filename*=UTF-8''{encoded_filename}",
    }
    logger.info(f'导出会议纪要 {minutes_id} 成功: {filename}')
    return StreamingResponse(
        io.BytesIO(content_bytes),
        media_type='text/markdown; charset=utf-8',
        headers=headers,
    )


@minutes_controller.post(
    '/{minutes_id}/push-feishu',
    summary='一键同步纪要到飞书',
    description='创建飞书云文档、发送飞书群纪要卡片并同步关联待办为飞书任务',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:feishu:push')],
)
@Log(title='纪要同步飞书', business_type=BusinessType.OTHER)
async def push_minutes_to_feishu(
    request: Request,
    minutes_id: Annotated[int, Path(description='纪要ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    push_request: Annotated[PushFeishuRequestModel | None, Body()] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    payload = push_request or PushFeishuRequestModel()
    result = await MinutesService.push_minutes_to_feishu_services(
        query_db,
        minutes_id,
        payload,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    logger.info(f'会议纪要 {minutes_id} 同步飞书成功')
    return ResponseUtil.success(msg='同步飞书成功', data=result)


@minutes_controller.post(
    '/{minutes_id}/dispatch-wecom',
    summary='企业微信一键分发纪要',
    description='向已绑定企微的参会人群发纪要卡片，并向待办责任人私发按钮交互卡片（含状态回写与幂等）',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:feishu:push')],
)
@Log(title='纪要企微分发', business_type=BusinessType.OTHER)
async def dispatch_minutes_to_wecom(
    request: Request,
    minutes_id: Annotated[int, Path(description='纪要ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await MinutesService.dispatch_wecom_services(
        query_db,
        minutes_id,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    logger.info(f'会议纪要 {minutes_id} 企微分发完成: {result.get("message")}')
    return ResponseUtil.success(msg='企微分发完成', data=result)
