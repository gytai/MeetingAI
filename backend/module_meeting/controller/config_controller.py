from typing import Annotated, Any

from fastapi import Body, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.vo.meeting_vo import (
    FeishuQrPollResponseModel,
    FeishuQrStartRequestModel,
    FeishuQrStartResponseModel,
    FeishuWebhookTestRequestModel,
    MeetingAIConfigModel,
    MeetingTTSPreviewRequestModel,
)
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
    '/push/channels',
    summary='获取推送通道启用状态',
    description='读取统一 PushChannel 的 sys_config 开关，供界面区分「通道未开启」与「尚未推送」',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_push_channels(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
) -> Response:
    from module_push.channel import load_push_settings  # noqa: PLC0415
    from module_wecom.config import (  # noqa: PLC0415
        KEY_MODE,
        get_wecom_config,
        is_app_configured,
        normalize_delivery_mode,
    )

    settings = await load_push_settings(query_db)
    wecom_config = await get_wecom_config(query_db)
    enabled = lambda value: str(value).strip() in ('1', 'true', 'True')  # noqa: E731
    try:
        lead_minutes = int(settings.get('remind_upcoming_lead_minutes') or 10)
    except (TypeError, ValueError):
        lead_minutes = 10
    lead_minutes = max(1, min(120, lead_minutes))
    return ResponseUtil.success(
        data={
            'feishuEnabled': enabled(settings.get('feishu_enabled', '1')),
            'wecomEnabled': enabled(settings.get('wecom_enabled', '0')),
            'wecomWebhookConfigured': bool(settings.get('wecom_webhook_url')),
            'wecomDeliveryMode': normalize_delivery_mode(settings.get('wecom_delivery_mode')),
            'wecomAppConfigured': is_app_configured(wecom_config),
            'wecomMode': 'real',
            'remindUpcomingEnabled': enabled(settings.get('remind_upcoming_enabled', '1')),
            'remindUpcomingLeadMinutes': lead_minutes,
            'remindOverdueEnabled': enabled(settings.get('remind_overdue_enabled', '1')),
        }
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
    description='测试当前大模型与飞书配置连通性，支持 scope=all|llm|feishu 按需只测某一条链路',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_meeting_ai_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    config_model: MeetingAIConfigModel | None = Body(default=None),
    scope: str = Query(default='all', description='测试范围：all=大模型+飞书 / llm=仅大模型 / feishu=仅飞书'),
) -> Response:
    normalized_scope = (scope or 'all').strip().lower()
    if normalized_scope == 'llm':
        test_result = await MeetingConfigService.test_llm_config_services(query_db, override_model=config_model)
    elif normalized_scope == 'feishu':
        test_result = await MeetingConfigService.test_feishu_config_services(query_db, override_model=config_model)
    else:
        test_result = await MeetingConfigService.test_ai_config_services(query_db, override_model=config_model)
    logger.info(f'完成会议AI配置连通性测试（scope={normalized_scope}）')
    return ResponseUtil.success(msg='测试完成', data=test_result)


@config_controller.post(
    '/llm/test',
    summary='仅测试大模型配置连通性',
    description='支持表单实时参数，脱敏/空密钥自动回退数据库已存密钥；绝不探测飞书或企业微信',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_meeting_llm_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    config_model: MeetingAIConfigModel | None = Body(default=None),
) -> Response:
    test_result = await MeetingConfigService.test_llm_config_services(query_db, override_model=config_model)
    logger.info('完成大模型配置独立连通性测试')
    return ResponseUtil.success(msg='测试完成', data=test_result)


@config_controller.post(
    '/speech/test',
    summary='仅测试语音识别（ASR）配置连通性',
    description='支持表单实时参数（llmBaseUrl/llmApiKey/asrProvider/asrModel），空/脱敏密钥回退数据库；绝不探测飞书或企业微信',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_meeting_speech_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    config_model: MeetingAIConfigModel | None = Body(default=None),
) -> Response:
    test_result = await MeetingConfigService.test_speech_config_services(query_db, override_model=config_model)
    logger.info('完成语音识别配置独立连通性测试')
    return ResponseUtil.success(msg='测试完成', data=test_result)


@config_controller.post(
    '/speech/tts-preview',
    summary='音色试听（合成一段 MP3 试听音频）',
    description='按当前或表单实时 TTS 配置合成一段试听音频；CosyVoice 不可用时自动切换 Edge 神经语音兜底',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def preview_meeting_tts_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    payload: MeetingTTSPreviewRequestModel | None = Body(default=None),
) -> Response:
    result = await MeetingConfigService.preview_tts_config_services(query_db, override_model=payload)
    logger.info('完成 TTS 音色试听音频生成')
    return ResponseUtil.success(msg='试听音频已生成', data=result)


@config_controller.post(
    '/feishu/test',
    summary='仅测试飞书配置连通性',
    description='webhook 模式发送真实测试卡片；real 模式验证 tenant_access_token 鉴权；mock 模式返回演示提示；绝不探测大模型或企微',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_meeting_feishu_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    config_model: MeetingAIConfigModel | None = Body(default=None),
) -> Response:
    test_result = await MeetingConfigService.test_feishu_config_services(query_db, override_model=config_model)
    logger.info('完成飞书配置独立连通性测试')
    return ResponseUtil.success(msg='测试完成', data=test_result)


@config_controller.get(
    '/ai/health',
    summary='检测语音与大模型服务实时可达性',
    description='轻量探测当前 ASR 语音识别与 LLM 大模型服务可达性，供会议室与录音重处理使用',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def check_meeting_ai_health(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
) -> Response:
    health = await MeetingConfigService.check_service_health_services(query_db)
    return ResponseUtil.success(data=health)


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
    strict: bool = Query(default=False, description='为 true 时若飞书鉴权失败直接返回错误提示；为 false 时优雅降级返回空列表'),
) -> Response:
    try:
        chats = await MeetingConfigService.list_feishu_chats_services(query_db)
    except Exception as exc:
        err_msg = str(exc) or '获取飞书群列表失败'
        logger.warning(f'获取飞书群列表异常: {err_msg}')
        if strict:
            return ResponseUtil.failure(msg=err_msg)
        return ResponseUtil.success(msg=err_msg, data=[])
    logger.info('获取飞书群列表成功')
    return ResponseUtil.success(data=chats)


@config_controller.post(
    '/feishu/qr/start',
    summary='发起飞书扫码一键绑定',
    description='向飞书开放平台申请扫码创建/绑定会话，返回二维码授权链接与一次性授权码',
    response_model=DataResponseModel[FeishuQrStartResponseModel],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def start_feishu_qr_bind(
    request: Request,
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: FeishuQrStartRequestModel | None = Body(default=None),
) -> Response:
    brand = payload.brand if payload is not None else 'feishu'
    try:
        session_data = await MeetingConfigService.start_feishu_qr_bind_services(
            redis=request.app.state.redis,
            operator_user_id=int(current_user.user.user_id),
            brand=brand,
        )
    except Exception as exc:
        logger.warning(f'发起飞书扫码绑定失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '发起飞书扫码绑定失败，请稍后重试')
    return ResponseUtil.success(data=session_data)


@config_controller.get(
    '/feishu/qr/poll',
    summary='轮询飞书扫码绑定状态',
    description='轮询飞书授权结果；手机端确认后自动保存 AppID/AppSecret 并切换为真实飞书联动模式',
    response_model=DataResponseModel[FeishuQrPollResponseModel],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def poll_feishu_qr_bind(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    session_id: str = Query(..., alias='sessionId', description='扫码会话ID'),
) -> Response:
    try:
        poll_data = await MeetingConfigService.poll_feishu_qr_bind_services(
            query_db,
            redis=request.app.state.redis,
            session_id=session_id,
            operator_user_id=int(current_user.user.user_id),
            operator_name=current_user.user.user_name or '',
        )
    except PermissionError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.warning(f'轮询飞书扫码状态失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '查询飞书扫码状态失败')
    return ResponseUtil.success(data=poll_data)


@config_controller.post(
    '/feishu/unbind',
    summary='解除飞书扫码绑定',
    description='清空当前保存的飞书 AppID、AppSecret 与默认接收群，并切回演示模式',
    response_model=DataResponseModel[MeetingAIConfigModel],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
@Log(
    title='解除飞书联动绑定',
    business_type=BusinessType.UPDATE,
    request_log_mode='summary',
    response_log_mode='summary',
)
async def unbind_feishu_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    updated = await MeetingConfigService.unbind_feishu_services(
        query_db,
        redis=request.app.state.redis,
        operator_name=current_user.user.user_name or '',
    )
    logger.info('解除飞书联动绑定成功')
    return ResponseUtil.success(msg='已解除飞书绑定', data=updated.model_dump(by_alias=True))


@config_controller.post(
    '/feishu/webhook/test',
    summary='测试飞书群机器人 Webhook 发卡片',
    description='向指定或已保存的飞书群自定义机器人 Webhook 地址真实发送一张连通性测试卡片',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_feishu_webhook(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    payload: FeishuWebhookTestRequestModel | None = Body(default=None),
) -> Response:
    try:
        res = await MeetingConfigService.test_feishu_webhook_services(
            query_db,
            webhook_url=payload.webhook_url if payload else None,
            webhook_secret=payload.webhook_secret if payload else None,
        )
    except Exception as exc:
        logger.warning(f'飞书 Webhook 测试卡片发送失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '发送测试卡片失败')
    return ResponseUtil.success(msg=res.get('message') or '测试卡片发送成功', data=res)


@config_controller.post(
    '/wecom/webhook/test',
    summary='测试企微群机器人 Webhook 发消息',
    description='向指定或已保存的企微群机器人 Webhook 地址真实发送一条连通性测试消息',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_wecom_webhook(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    payload: FeishuWebhookTestRequestModel | None = Body(default=None),
) -> Response:
    try:
        res = await MeetingConfigService.test_wecom_webhook_services(
            query_db,
            webhook_url=payload.webhook_url if payload else None,
            webhook_secret=payload.webhook_secret if payload else None,
        )
    except Exception as exc:
        logger.warning(f'企微 Webhook 测试消息发送失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '发送测试消息失败')
    if res.get('ok') is False:
        msg_text = str(res.get('message') or '发送测试消息失败')
        return ResponseUtil.failure(msg=msg_text, data=res)
    return ResponseUtil.success(msg=res.get('message') or '测试消息发送成功', data=res)
