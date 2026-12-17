from typing import Annotated, Any

from fastapi import Body, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.vo.meeting_vo import MeetingAIConfigModel
from module_meeting.service.config_service import MeetingConfigService
from utils.log_util import logger
from utils.response_util import ResponseUtil

config_controller = APIRouterPro(
    prefix='/meeting/config',
    order_num=20,
    tags=['智能会议-AI引擎与飞书配置'],
    dependencies=[PreAuthDependency()],
)


@config_controller.get(
    '/ai',
    summary='获取会议AI引擎与飞书联动配置',
    description='读取 sys_config 中 meeting.% 参数，对 APIKey 与 AppSecret 做脱敏展示',
    response_model=DataResponseModel[MeetingAIConfigModel],
    dependencies=[UserInterfaceAuthDependency('meeting:config:list')],
)
async def get_meeting_ai_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
) -> Response:
    config = await MeetingConfigService.get_ai_config_services(query_db)
    logger.info('获取会议AI与飞书配置成功')
    return ResponseUtil.success(data=config.model_dump(by_alias=True))


@config_controller.put(
    '/ai',
    summary='保存会议AI引擎与飞书联动配置',
    description='动态保存配置到 sys_config 并刷新 Redis 缓存与 Provider 工厂；密钥提交空串或 ****** 时保持原值',
    response_model=DataResponseModel[MeetingAIConfigModel],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
@Log(
    title='会议AI引擎配置',
    business_type=BusinessType.UPDATE,
    request_log_mode='summary',
    response_log_mode='summary',
)
async def update_meeting_ai_config(
    request: Request,
    config_model: MeetingAIConfigModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    updated = await MeetingConfigService.update_ai_config_services(
        query_db,
        config_model,
        redis=request.app.state.redis,
        operator_name=current_user.user.user_name,
    )
    logger.info('保存会议AI与飞书配置成功')
    return ResponseUtil.success(msg='保存成功', data=updated.model_dump(by_alias=True))


@config_controller.post(
    '/ai/test',
    summary='测试会议AI与飞书配置连通性',
    description='测试当前大模型与飞书配置连通性，返回响应延迟与生效模式（cloud/mock）',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_meeting_ai_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    config_model: MeetingAIConfigModel | None = Body(default=None),
) -> Response:
    test_result = await MeetingConfigService.test_ai_config_services(query_db, override_model=config_model)
    logger.info('完成会议AI配置连通性测试')
    return ResponseUtil.success(msg='测试完成', data=test_result)


@config_controller.get(
    '/feishu/chats',
    summary='获取可选飞书群列表',
    description='real 模式调用飞书接口获取机器人所在群，mock 模式返回内置演示群列表',
    response_model=DataResponseModel[list[dict[str, Any]]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def list_feishu_chats(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
) -> Response:
    chats = await MeetingConfigService.list_feishu_chats_services(query_db)
    logger.info('获取飞书群列表成功')
    return ResponseUtil.success(data=chats)
