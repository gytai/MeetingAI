"""企业微信 OAuth 免登与用户绑定服务。

流程：code → wecom_userid → 查询/自动创建 SysUser（分配普通角色 role_id=2）
→ 写入 MtWeComUserBind → 签发与 PreAuthDependency 兼容的 JWT Bearer Token，
并按项目现有登录方式写入 Redis session（兼容测试环境无 Redis）。
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import RedisInitKeyConfig
from config.env import AppConfig, JwtConfig
from module_admin.entity.do.user_do import SysUser, SysUserRole
from module_admin.service.login_service import LoginService
from module_meeting.entity.do.meeting_do import MtWeComUserBind
from module_wecom.client import WeComClient
from module_wecom.config import (
    KEY_AGENT_ID,
    KEY_APP_BASE_URL,
    KEY_CORP_ID,
    KEY_SECRET,
    get_wecom_config,
    is_real_mode,
)
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_OAUTH_AUTHORIZE_URL = 'https://open.weixin.qq.com/connect/oauth2/authorize'


class WeComAuthService:
    """企微 OAuth 登录与用户绑定服务。"""

    @staticmethod
    async def build_oauth_url(db: AsyncSession | None = None, redirect_uri: str = '', state: str = '') -> str:
        """构造企微 OAuth 授权 URL（real 用真实 corp_id，mock 用 demo corp）。"""
        config = await get_wecom_config(db)
        corp_id = str(config.get(KEY_CORP_ID) or '').strip() or 'demo_corp_id'
        agent_id = str(config.get(KEY_AGENT_ID) or '').strip() or '1000002'
        params = {
            'appid': corp_id,
            'redirect_uri': redirect_uri,
            'response_type': 'code',
            'scope': 'snsapi_base',
            'state': state or 'wecom_login',
            'agentid': agent_id,
        }
        return f'{_OAUTH_AUTHORIZE_URL}?{urlencode(params)}#wechat_redirect'

    @classmethod
    async def _resolve_wecom_user(
        cls,
        db: AsyncSession,
        *,
        code: str,
        request: Any,
        mock_userid: str | None,
        mock_name: str | None,
    ) -> dict[str, str]:
        """用 code 换取企微 userid（real 调 API；mock 用传入值或默认值）。"""
        config = await get_wecom_config(db)
        if not is_real_mode(config):
            userid = (mock_userid or '').strip() or 'wecom_demo_user'
            name = (mock_name or '').strip() or '企微演示用户'
            return {'userid': userid, 'name': name, 'corp_id': str(config.get(KEY_CORP_ID) or '')}

        client = WeComClient(config, redis=getattr(getattr(request, 'app', None), 'state', None) and getattr(request.app.state, 'redis', None))
        token = await client.get_access_token()
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.get(
                'https://qyapi.weixin.qq.com/cgi-bin/user/getuserinfo',
                params={'access_token': token, 'code': code},
            )
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None):
            raise RuntimeError(f'企微 OAuth 换取 userid 失败：{body}')
        userid = str(body.get('UserId') or body.get('userid') or '').strip()
        if not userid:
            raise RuntimeError('企微 OAuth 未返回 userid')
        return {
            'userid': userid,
            'name': (mock_name or '').strip() or userid,
            'corp_id': str(config.get(KEY_CORP_ID) or ''),
        }

    @classmethod
    async def _get_or_create_user(
        cls,
        db: AsyncSession,
        *,
        wecom_userid: str,
        display_name: str,
        corp_id: str,
    ) -> tuple[SysUser, MtWeComUserBind]:
        """按 (corp_id, wecom_userid) 查询绑定；不存在则自动创建系统用户与绑定。"""
        bind = (
            (
                await db.execute(
                    select(MtWeComUserBind).where(
                        MtWeComUserBind.wecom_userid == wecom_userid,
                        MtWeComUserBind.corp_id == corp_id,
                    )
                )
            )
            .scalars()
            .first()
        )
        if bind is not None:
            user = (
                (await db.execute(select(SysUser).where(SysUser.user_id == bind.user_id, SysUser.del_flag == '0')))
                .scalars()
                .first()
            )
            if user is not None:
                return user, bind

        # 自动创建系统账号（账号名用 corp+userid 保证唯一，长度受 sys_user.user_name(30) 限制）
        import hashlib

        suffix = hashlib.md5(f'{corp_id}:{wecom_userid}'.encode('utf-8')).hexdigest()[:10]
        user_name = f'wecom_{suffix}'
        user = (
            (await db.execute(select(SysUser).where(SysUser.user_name == user_name)))
            .scalars()
            .first()
        )
        if user is None:
            user = SysUser(
                user_name=user_name,
                nick_name=display_name[:30] or user_name,
                user_type='00',
                status='0',
                del_flag='0',
                password='',
                create_by='wecom:oauth',
                remark=f'企微免登自动创建（userid={wecom_userid}）',
            )
            db.add(user)
            await db.flush()
            # 分配普通用户角色 role_id=2，使其具备会议相关权限
            db.add(SysUserRole(user_id=int(user.user_id), role_id=2))
            await db.flush()

        if bind is None:
            bind = MtWeComUserBind(
                user_id=int(user.user_id),
                corp_id=corp_id,
                wecom_userid=wecom_userid,
                wecom_name=display_name[:64],
                create_time=TimezoneUtil.utc_now(),
                update_time=TimezoneUtil.utc_now(),
            )
            db.add(bind)
            await db.flush()
        else:
            bind.wecom_name = display_name[:64]
            bind.update_time = TimezoneUtil.utc_now()
        return user, bind

    @classmethod
    async def login_by_code(
        cls,
        db: AsyncSession,
        request: Any,
        code: str = '',
        mock_userid: str | None = None,
        mock_name: str | None = None,
    ) -> dict[str, Any]:
        """企微 OAuth 登录：换取 userid → 建账号/绑定 → 签发 JWT 并写 Redis session。"""
        identity = await cls._resolve_wecom_user(
            db, code=code, request=request, mock_userid=mock_userid, mock_name=mock_name
        )
        user, bind = await cls._get_or_create_user(
            db,
            wecom_userid=identity['userid'],
            display_name=identity['name'],
            corp_id=identity['corp_id'],
        )

        session_id = str(uuid.uuid4())
        token = await LoginService.create_access_token(
            data={
                'user_id': str(user.user_id),
                'user_name': user.user_name,
                'dept_name': '',
                'session_id': session_id,
                'login_info': 'wecom-oauth',
            },
            expires_delta=timedelta(minutes=JwtConfig.jwt_expire_minutes),
        )
        # 按项目登录方式写入 Redis session；测试环境无 Redis 时跳过
        redis = getattr(getattr(request, 'app', None), 'state', None) and getattr(request.app.state, 'redis', None)
        if redis is not None:
            try:
                token_key = (
                    f'{RedisInitKeyConfig.ACCESS_TOKEN.key}:{session_id}'
                    if AppConfig.app_same_time_login
                    else f'{RedisInitKeyConfig.ACCESS_TOKEN.key}:{user.user_id}'
                )
                await redis.set(token_key, token, ex=timedelta(minutes=JwtConfig.jwt_redis_expire_minutes))
            except Exception as exc:
                logger.warning(f'企微登录写入 Redis session 失败（已忽略）: {exc}')
        await db.commit()
        return {
            'token': token,
            'access_token': token,
            'token_type': 'Bearer',
            'user_id': int(user.user_id),
            'user_name': user.user_name,
            'wecom_userid': identity['userid'],
            'display_name': identity['name'],
            'bind_id': int(bind.bind_id),
        }

    @staticmethod
    async def list_bound_users(db: AsyncSession, keyword: str = '') -> list[dict[str, Any]]:
        """查询已绑定企微用户列表（支持关键字搜索 userid/姓名）。"""
        query = select(MtWeComUserBind)
        kw = (keyword or '').strip()
        if kw:
            query = query.where(
                MtWeComUserBind.wecom_userid.like(f'%{kw}%') | MtWeComUserBind.wecom_name.like(f'%{kw}%')
            )
        query = query.order_by(MtWeComUserBind.bind_id.desc())
        rows = (await db.execute(query)).scalars().all()
        return [
            {
                'bind_id': int(row.bind_id),
                'user_id': int(row.user_id),
                'corp_id': row.corp_id or '',
                'wecom_userid': row.wecom_userid,
                'wecom_name': row.wecom_name or '',
                'avatar_url': row.avatar_url or '',
                'dept_name': row.dept_name or '',
                'create_time': row.create_time,
            }
            for row in rows
        ]

    @classmethod
    async def bind_user(
        cls,
        db: AsyncSession,
        *,
        user_id: int,
        wecom_userid: str,
        corp_id: str = '',
        wecom_name: str = '',
        avatar_url: str = '',
        dept_name: str = '',
    ) -> dict[str, Any]:
        """手动绑定系统用户与企微 userid（同一用户/同一 corp+userid 幂等更新）。"""
        corp_id = (corp_id or '').strip()
        if not corp_id:
            config = await get_wecom_config(db)
            corp_id = str(config.get(KEY_CORP_ID) or '').strip()
        bind = (
            (
                await db.execute(
                    select(MtWeComUserBind).where(
                        MtWeComUserBind.wecom_userid == wecom_userid,
                        MtWeComUserBind.corp_id == corp_id,
                    )
                )
            )
            .scalars()
            .first()
        )
        if bind is None:
            bind = (
                (
                    await db.execute(
                        select(MtWeComUserBind).where(MtWeComUserBind.user_id == user_id)
                    )
                )
                .scalars()
                .first()
            )
        if bind is None:
            bind = MtWeComUserBind(
                user_id=int(user_id),
                corp_id=corp_id,
                wecom_userid=wecom_userid,
                wecom_name=(wecom_name or '')[:64],
                avatar_url=(avatar_url or '')[:500],
                dept_name=(dept_name or '')[:128],
                create_time=TimezoneUtil.utc_now(),
                update_time=TimezoneUtil.utc_now(),
            )
            db.add(bind)
        else:
            bind.user_id = int(user_id)
            bind.corp_id = corp_id
            bind.wecom_userid = wecom_userid
            bind.wecom_name = (wecom_name or bind.wecom_name or '')[:64]
            bind.avatar_url = (avatar_url or bind.avatar_url or '')[:500]
            bind.dept_name = (dept_name or bind.dept_name or '')[:128]
            bind.update_time = TimezoneUtil.utc_now()
        await db.commit()
        await db.refresh(bind)
        return {
            'bind_id': int(bind.bind_id),
            'user_id': int(bind.user_id),
            'wecom_userid': bind.wecom_userid,
            'corp_id': bind.corp_id or '',
            'wecom_name': bind.wecom_name or '',
        }
