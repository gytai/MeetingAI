from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import select

from common.enums import RedisInitKeyConfig
from common.router import APIRouterPro
from config.database import DataSourceRegistry
from config.env import AppConfig
from exceptions.exception import AuthException
from module_admin.entity.do.user_do import SysUser
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.service.meeting_access import (
    can_manage_meeting,
    can_view_meeting,
    resolve_actor_from_user_id,
)
from utils.jwt_util import JwtUtil
from utils.log_util import logger
from utils.time_util import TimezoneUtil

# WebSocket 路由不使用 PreAuthDependency（其依赖 HTTP Request）
ws_controller = APIRouterPro(
    prefix='/ws/meeting',
    order_num=26,
    tags=['智能会议-实时会议室WebSocket'],
)


def _extract_ws_token(websocket: WebSocket) -> str:
    """
    从 WebSocket 握手请求中提取 JWT Token。

    优先读取 Query 参数 `token`，其次兼容 `Authorization` 请求头与 `Sec-WebSocket-Protocol`。

    :param websocket: WebSocket 连接对象
    :return: 归一化后的裸 JWT 字符串，未提供时返回空串
    """
    token = (websocket.query_params.get('token') or '').strip()
    if not token:
        token = (websocket.headers.get('authorization') or '').strip()
    if not token:
        protocol_header = (websocket.headers.get('sec-websocket-protocol') or '').strip()
        if protocol_header:
            token = protocol_header.split(',')[0].strip()
    if token.startswith('Bearer '):
        token = token.removeprefix('Bearer ').strip()
    return token


async def _authenticate_ws_token(websocket: WebSocket) -> dict[str, Any] | None:
    """
    校验 WebSocket 握手 JWT 与 Redis 登录会话。

    :param websocket: WebSocket 连接对象
    :return: 鉴权通过返回用户信息字典，失败返回 None
    """
    token = _extract_ws_token(websocket)
    if not token:
        return None

    try:
        payload = JwtUtil.decode(token)
        user_id = payload.get('user_id')
        session_id = payload.get('session_id')
        if not user_id or (AppConfig.app_same_time_login and not session_id):
            return None
        authenticated_user_id = int(user_id)
    except (AuthException, TypeError, ValueError):
        return None

    redis = getattr(websocket.app.state, 'redis', None)
    if redis is None:
        logger.error('WebSocket 鉴权失败：Redis 客户端未初始化')
        return None

    token_key = (
        f'{RedisInitKeyConfig.ACCESS_TOKEN.key}:'
        f'{session_id if AppConfig.app_same_time_login else authenticated_user_id}'
    )
    redis_token = await redis.get(token_key)
    if token != redis_token:
        return None

    return {
        'user_id': authenticated_user_id,
        'session_id': session_id,
        'user_name': str(payload.get('user_name') or ''),
        'nick_name': str(payload.get('nick_name') or payload.get('user_name') or ''),
    }


@ws_controller.websocket('/{meeting_id}')
async def meeting_room_websocket(websocket: WebSocket, meeting_id: int) -> None:
    """
    实时会议室双向 WebSocket 端点。

    握手校验流程：
    1. 从 Query 参数 `token` 或 `Authorization` 头解析 JWT，并校验 Redis 会话（失败关闭 code=4001）。
    2. 校验 `meeting_id` 存在且未逻辑删除（不存在关闭 code=4004）；若状态为未开始(0)则自动切为进行中(1)。
    3. 释放短期数据库会话后 `accept()` 连接，交由 `meeting_session_manager.handle_websocket` 接管。
    """
    from module_ai.session_manager import meeting_session_manager  # noqa: PLC0415

    user_info = await _authenticate_ws_token(websocket)
    if user_info is None:
        logger.warning(f'WebSocket 鉴权失败: meeting_id={meeting_id}')
        await websocket.close(code=4001, reason='Unauthorized')
        return

    async with DataSourceRegistry.session() as db:
        meeting = await MeetingDao.get_meeting_by_id(db, meeting_id)
        if meeting is None:
            logger.warning(f'WebSocket 连接拒绝，会议不存在: meeting_id={meeting_id}')
            await websocket.close(code=4004, reason='Meeting not found')
            return

        db_user = (
            await db.execute(
                select(SysUser).where(
                    SysUser.user_id == user_info['user_id'],
                    SysUser.del_flag == '0',
                    SysUser.status == '0',
                )
            )
        ).scalars().first()
        actor = await resolve_actor_from_user_id(db, int(user_info['user_id']))
        if db_user is None or actor is None:
            logger.warning(f'WebSocket 连接拒绝，账号不存在或已停用: user_id={user_info["user_id"]}')
            await websocket.close(code=4001, reason='Unauthorized')
            return

        user_info['user_name'] = db_user.user_name or user_info['user_name']
        user_info['nick_name'] = db_user.nick_name or db_user.user_name or user_info['nick_name']
        user_info['dept_id'] = db_user.dept_id

        if not await can_view_meeting(db, meeting, actor):
            logger.warning(
                f'WebSocket 连接拒绝，无权进入该会议: meeting_id={meeting_id}, user={actor.user_name}'
            )
            await websocket.close(code=4003, reason='Forbidden')
            return

        can_manage = can_manage_meeting(meeting, actor)
        user_info['can_manage'] = can_manage

        # 会议尚未开始时，仅发起人/主持人/管理员首次进入实时会议室自动切换为进行中(1)
        if meeting.status == '0' and can_manage:
            await MeetingDao.update_meeting_status_dao(
                db,
                meeting_id,
                '1',
                start_time=meeting.start_time or TimezoneUtil.utc_now(),
                update_by=user_info['user_name'],
            )
            await db.commit()

    await websocket.accept()
    logger.info(f'WebSocket 已连接: meeting_id={meeting_id}, user={user_info.get("user_name")}')
    try:
        await meeting_session_manager.handle_websocket(
            meeting_id=meeting_id,
            websocket=websocket,
            user_info=user_info,
            redis=websocket.app.state.redis,
        )
    except WebSocketDisconnect:
        logger.info(f'WebSocket 客户端主动断开: meeting_id={meeting_id}')
    except Exception as exc:
        logger.exception(f'WebSocket 会话处理异常(meeting_id={meeting_id}): {exc}')
