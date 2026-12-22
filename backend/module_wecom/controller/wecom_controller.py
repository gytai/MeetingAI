"""企业微信自建应用路由（OAuth 免登 / 回调 / JSSDK / 用户绑定 / 连通测试）。

公开路由（免 JWT）：oauth-url、login、callback（GET 验证 / POST 事件）；
鉴权路由：jssdk-config、users、users/bind、test。

本文件位于 module_wecom/controller/ 下，会被 common.router 的自动注册机制
（`*/controller/[!_]*.py`）扫描到。
"""

import time
from typing import Annotated, Any

from fastapi import Body, Query, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.router import APIRouterPro
from common.vo import DataResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.do.meeting_do import MtActionItem
from module_wecom.auth_service import WeComAuthService
from module_wecom.client import WeComClient
from module_wecom.config import (
    KEY_AGENT_ID,
    KEY_CALLBACK_AES_KEY,
    KEY_CALLBACK_TOKEN,
    KEY_CORP_ID,
    KEY_SECRET,
    get_wecom_config,
)
from module_wecom.crypto import (
    WeComCryptoError,
    decrypt,
    parse_callback_message,
    verify_signature,
    verify_url,
)
from module_wecom.message_service import WeComMessageService
from utils.log_util import logger
from utils.response_util import ResponseUtil
from utils.time_util import TimezoneUtil

# 公开路由（无 PreAuthDependency，免 JWT）
wecom_public_controller = APIRouterPro(
    prefix='/wecom',
    order_num=18,
    tags=['企业微信-公开接口'],
)

# 鉴权路由（需 JWT）
wecom_controller = APIRouterPro(
    prefix='/wecom',
    order_num=19,
    tags=['企业微信-自建应用'],
    dependencies=[PreAuthDependency()],
)


@wecom_public_controller.get(
    '/auth/oauth-url',
    summary='获取企微 OAuth 免登授权 URL',
    response_model=DataResponseModel[dict[str, Any]],
)
async def get_wecom_oauth_url(
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    redirect_uri: str = Query(default='', description='授权回调地址'),
    state: str = Query(default='wecom_login', description='防 CSRF state'),
) -> Response:
    try:
        url = await WeComAuthService.build_oauth_url(query_db, redirect_uri=redirect_uri, state=state)
    except Exception as exc:
        logger.warning(f'获取企微 OAuth 授权地址失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '获取企业微信授权地址失败')
    return ResponseUtil.success(data={'url': url})


@wecom_public_controller.post(
    '/auth/login',
    summary='企微 OAuth 免登登录',
    description='用企业微信 OAuth code 换取企微 userid，自动建账号/绑定并签发项目兼容的 JWT Token',
)
async def wecom_login(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    payload: dict[str, Any] = Body(default_factory=dict),
) -> Response:
    code = str(payload.get('code') or '').strip()
    try:
        result = await WeComAuthService.login_by_code(
            query_db, request, code=code
        )
    except Exception as exc:
        logger.warning(f'企微免登失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '企微免登失败')
    return ResponseUtil.success(msg='登录成功', data=result)


@wecom_public_controller.get(
    '/callback',
    summary='企微回调 URL 验证',
    description='验证签名后解密 echostr，返回明文（纯文本）完成回调地址配置',
    response_class=PlainTextResponse,
)
async def wecom_callback_verify(
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    msg_signature: str = Query(default='', alias='msg_signature'),
    timestamp: str = Query(default=''),
    nonce: str = Query(default=''),
    echostr: str = Query(default=''),
) -> Response:
    config = await get_wecom_config(query_db)
    token = str(config.get(KEY_CALLBACK_TOKEN) or '').strip()
    aes_key = str(config.get(KEY_CALLBACK_AES_KEY) or '').strip()
    try:
        plaintext = verify_url(token, aes_key, timestamp, nonce, echostr, msg_signature)
        return PlainTextResponse(plaintext)
    except WeComCryptoError as exc:
        logger.warning(f'企微回调 URL 验证失败: {exc}')
        return PlainTextResponse('signature verification failed', status_code=403)


@wecom_public_controller.post(
    '/callback',
    summary='企微回调事件（模板卡片按钮）',
    description='验签解密后处理 template_card_event：按 task_id 更新待办状态并原地更新卡片，返回 success',
    response_class=PlainTextResponse,
)
async def wecom_callback_event(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    msg_signature: str = Query(default='', alias='msg_signature'),
    timestamp: str = Query(default=''),
    nonce: str = Query(default=''),
) -> Response:
    config = await get_wecom_config(query_db)
    token = str(config.get(KEY_CALLBACK_TOKEN) or '').strip()
    aes_key = str(config.get(KEY_CALLBACK_AES_KEY) or '').strip()

    raw_text = (await request.body()).decode('utf-8', errors='replace').strip()
    body = parse_callback_message(raw_text) if raw_text else {}

    encrypt = str(body.get('encrypt') or body.get('Encrypt') or '').strip()
    signature = msg_signature or str(body.get('msgsignature') or body.get('msg_signature') or '').strip()
    require_signed = bool(token and aes_key)

    # 配置了回调加解密参数时强制验签解密，防止明文伪造回调越权改待办状态
    msg_text = ''
    if encrypt:
        if not verify_signature(token, timestamp, nonce, encrypt, signature):
            return PlainTextResponse('signature verification failed', status_code=403)
        try:
            msg_text, _receive_id = decrypt(aes_key, encrypt)
        except WeComCryptoError as exc:
            logger.warning(f'企微回调事件解密失败: {exc}')
            return PlainTextResponse('decrypt failed', status_code=400)
    elif require_signed:
        return PlainTextResponse('encrypted payload required', status_code=403)
    else:
        msg_text = str(body.get('plaintext') or body.get('xml') or '')

    event = parse_callback_message(msg_text) if msg_text else body
    await _handle_template_card_event(request, query_db, event)
    return PlainTextResponse('success')


async def _handle_template_card_event(request: Request, db: AsyncSession, event: dict[str, Any]) -> None:
    """处理 template_card_event：更新 mt_action_item 状态并原地更新卡片。"""
    event_type = str(event.get('event') or event.get('Event') or '').strip()
    if event_type != 'template_card_event':
        return
    card_event = event.get('card_event') or event.get('CardEvent') or {}
    if not isinstance(card_event, dict):
        card_event = {}
    event_key = str(
        card_event.get('event_key')
        or card_event.get('eventkey')
        or card_event.get('EventKey')
        or event.get('event_key')
        or event.get('EventKey')
        or ''
    ).strip()
    task_id = str(
        card_event.get('task_id')
        or card_event.get('TaskId')
        or event.get('task_id')
        or event.get('TaskId')
        or ''
    ).strip()
    if not task_id and ':' in event_key:
        task_id = event_key.split(':', 1)[1]
    if not task_id:
        return

    action = (
        (
            await db.execute(
                select(MtActionItem).where(MtActionItem.wecom_card_task_id == task_id)
            )
        )
        .scalars()
        .first()
    )
    if action is None:
        logger.warning(f'企微卡片回调未找到对应待办 task_id={task_id}')
        return

    action_key = event_key.split(':', 1)[0] if ':' in event_key else event_key
    new_status = '2' if action_key == 'complete_action' or 'complete' in action_key else '1'
    action.status = new_status
    action.update_by = 'wecom:callback'
    action.update_time = TimezoneUtil.utc_now()
    if new_status == '2':
        action.completed_time = TimezoneUtil.utc_now()
    await db.commit()

    response_code = str(
        card_event.get('response_code')
        or card_event.get('ResponseCode')
        or event.get('response_code')
        or event.get('ResponseCode')
        or ''
    ).strip()
    if response_code:
        try:
            redis = getattr(getattr(request, 'app', None), 'state', None) and getattr(request.app.state, 'redis', None)
            await WeComMessageService.update_action_card(
                db, response_code=response_code, status=new_status, task_title=action.task_title, redis=redis
            )
        except Exception as exc:
            logger.warning(f'企微卡片原地更新失败（状态已回写）: {exc}')


@wecom_controller.get(
    '/jssdk-config',
    summary='获取 JSSDK 接入签名',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_wecom_jssdk_config(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    url: str = Query(..., description='当前页面完整 URL'),
) -> Response:
    config = await get_wecom_config(query_db)
    redis = getattr(getattr(request, 'app', None), 'state', None) and getattr(request.app.state, 'redis', None)
    client = WeComClient(config, redis=redis)
    try:
        signature = await client.build_jssdk_signature(url)
    except Exception as exc:
        logger.warning(f'企微 JSSDK 签名生成失败: {exc}')
        return ResponseUtil.failure(msg=str(exc) or '生成 JSSDK 签名失败')
    return ResponseUtil.success(data=signature)


@wecom_controller.get(
    '/users',
    summary='获取已绑定企微用户列表',
    response_model=DataResponseModel[list[dict[str, Any]]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def list_wecom_users(
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    keyword: str = Query(default='', description='关键字（userid/姓名）'),
) -> Response:
    users = await WeComAuthService.list_bound_users(query_db, keyword=keyword)
    return ResponseUtil.success(data=users)


@wecom_controller.post(
    '/users/bind',
    summary='手动绑定企微用户',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def bind_wecom_user(
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: dict[str, Any] = Body(...),
) -> Response:
    target_user_id = int(payload.get('user_id') or payload.get('userId') or current_user.user.user_id or 0)
    is_admin = bool(getattr(current_user.user, 'admin', False)) or '*:*:*' in (current_user.permissions or [])
    can_edit_config = 'meeting:config:edit' in (current_user.permissions or [])
    if target_user_id != int(current_user.user.user_id) and not (is_admin or can_edit_config):
        return ResponseUtil.failure(msg='无权为其他账号修改企微绑定')
    try:
        result = await WeComAuthService.bind_user(
            query_db,
            user_id=target_user_id,
            wecom_userid=str(payload.get('wecom_userid') or payload.get('wecomUserId') or '').strip(),
            corp_id=str(payload.get('corp_id') or payload.get('corpId') or '').strip(),
            wecom_name=str(payload.get('wecom_name') or payload.get('wecomName') or '').strip(),
            avatar_url=str(payload.get('avatar_url') or payload.get('avatarUrl') or '').strip(),
            dept_name=str(payload.get('dept_name') or payload.get('deptName') or '').strip(),
        )
    except Exception as exc:
        return ResponseUtil.failure(msg=str(exc) or '绑定失败')
    return ResponseUtil.success(msg='绑定成功', data=result)


@wecom_controller.post(
    '/test',
    summary='企微自建应用连通测试',
    description='调用企业微信 gettoken 与 ticket/get 验证自建应用凭证连通性；支持传入表单未保存的实时 corpId/agentId/secret',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:config:edit')],
)
async def test_wecom_app(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    payload: dict[str, Any] | None = Body(default=None),
) -> Response:
    config = await get_wecom_config(query_db)
    body = payload if isinstance(payload, dict) else {}

    def _pick_text(*keys: str) -> str:
        for key in keys:
            if key in body and body.get(key) is not None:
                text = str(body.get(key)).strip()
                if text:
                    return text
        return ''

    corp_override = _pick_text('corpId', 'corp_id')
    agent_override = _pick_text('agentId', 'agent_id')
    raw_secret = body.get('secret') if 'secret' in body else None
    secret_text = '' if raw_secret is None else str(raw_secret).strip()
    secret_override = secret_text if (secret_text and '******' not in secret_text) else ''

    merged_config = dict(config)
    if corp_override:
        merged_config[KEY_CORP_ID] = corp_override
    if agent_override:
        merged_config[KEY_AGENT_ID] = agent_override
    if secret_override:
        merged_config[KEY_SECRET] = secret_override

    if not str(merged_config.get(KEY_CORP_ID) or '').strip() or not str(merged_config.get(KEY_SECRET) or '').strip():
        message = '请先配置企业微信自建应用的 CorpID 和应用 Secret'
        return ResponseUtil.failure(
            msg=message,
            data={'ok': False, 'mode': 'real', 'latencyMs': 0, 'message': message},
        )

    # 传入实时表单参数时完全绕过缓存（redis 置空 + 清理内存缓存键），用合并后的凭证实测连通性
    bypass_cache = bool(body)
    redis = None if bypass_cache else (
        getattr(getattr(request, 'app', None), 'state', None) and getattr(request.app.state, 'redis', None)
    )
    client = WeComClient(merged_config, redis=redis)
    if bypass_cache:
        try:
            from module_wecom.client import (  # noqa: PLC0415
                _ACCESS_TOKEN_CACHE_KEY,
                _JSAPI_TICKET_CACHE_KEY,
                _MEM_CACHE,
            )

            _MEM_CACHE.pop(client._cache_key(_ACCESS_TOKEN_CACHE_KEY), None)
            _MEM_CACHE.pop(client._cache_key(_JSAPI_TICKET_CACHE_KEY), None)
        except Exception as exc:
            logger.info(f'企微连通测试清理本地令牌缓存跳过: {exc}')
    start = time.perf_counter()
    try:
        token = await client.get_access_token()
        ticket = await client.get_jsapi_ticket()
    except Exception as exc:
        latency_ms = int((time.perf_counter() - start) * 1000)
        message = str(exc) or '企微连通测试失败'
        logger.warning(f'企微自建应用连通测试失败: {exc}')
        return ResponseUtil.failure(
            msg=message,
            data={
                'ok': False,
                'mode': 'real',
                'latencyMs': latency_ms,
                'message': message,
            },
        )
    latency_ms = int((time.perf_counter() - start) * 1000)
    return ResponseUtil.success(
        data={
            'ok': True,
            'mode': 'real',
            'latencyMs': latency_ms,
            'message': '企微自建应用凭证连通正常（access_token 与 jsapi_ticket 获取成功）',
            'token': token[:16] + '...' if token else '',
            'jsapiTicket': ticket[:16] + '...' if ticket else '',
        }
    )
