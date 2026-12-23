"""企业微信 OAuth 免登与用户绑定服务。

流程：code → wecom_userid → 查询/自动创建 SysUser（分配普通角色 role_id=2）
→ 写入 MtWeComUserBind → 签发与 PreAuthDependency 兼容的 JWT Bearer Token，
并按项目现有登录方式写入 Redis session（兼容测试环境无 Redis）。
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import RedisInitKeyConfig
from config.env import AppConfig, JwtConfig
from module_admin.entity.do.user_do import SysUser, SysUserRole
from module_admin.service.login_service import LoginService
from module_identity.service.identity_service import IdentitySubjectService
from module_meeting.entity.do.meeting_do import MtUserVoiceprint, MtWeComUserBind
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
from utils.pwd_util import PwdUtil
from utils.time_util import TimezoneUtil

_OAUTH_AUTHORIZE_URL = 'https://open.weixin.qq.com/connect/oauth2/authorize'
WECOM_DEFAULT_PASSWORD = '002690'


class WeComAuthService:
    """企微 OAuth 登录与用户绑定服务。"""

    @staticmethod
    async def build_oauth_url(db: AsyncSession | None = None, redirect_uri: str = '', state: str = '') -> str:
        """构造企微 OAuth 授权 URL（需配置 CorpID 与 AgentID）。"""
        config = await get_wecom_config(db)
        corp_id = str(config.get(KEY_CORP_ID) or '').strip()
        agent_id = str(config.get(KEY_AGENT_ID) or '').strip()
        if not corp_id or not agent_id:
            raise RuntimeError('请先配置企业微信自建应用的 CorpID 和 AgentID')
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
        mock_userid: str | None = None,
        mock_name: str | None = None,
    ) -> dict[str, str]:
        """用 OAuth code 调企微接口换取 userid（已移除 mock 免登模式）。"""
        _ = mock_userid
        config = await get_wecom_config(db)
        code = (code or '').strip()
        if not code:
            raise RuntimeError('缺少企业微信 OAuth 授权 code，请通过企业微信授权登录')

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
        resolved_name = (mock_name or '').strip()
        avatar = ''
        if not resolved_name:
            # 尽力调用企微通讯录成员详情获取真实姓名与头像（无权限或未返回时静默回退 userid）
            try:
                async with httpx.AsyncClient(timeout=8.0) as http:
                    detail_resp = await http.get(
                        'https://qyapi.weixin.qq.com/cgi-bin/user/get',
                        params={'access_token': token, 'userid': userid},
                    )
                    detail_resp.raise_for_status()
                    detail_body = detail_resp.json()
                    if detail_body.get('errcode') in (0, None):
                        candidate = str(detail_body.get('name') or '').strip()
                        if candidate:
                            resolved_name = candidate
                        avatar = str(
                            detail_body.get('avatar') or detail_body.get('thumb_avatar') or ''
                        ).strip()
            except Exception as exc:
                logger.debug(f'企微拉取成员姓名失败（已回退 userid）: {exc}')
        return {
            'userid': userid,
            'name': resolved_name or userid,
            'avatar': avatar,
            'corp_id': str(config.get(KEY_CORP_ID) or ''),
        }

    @staticmethod
    async def _sync_voiceprint_profile(
        db: AsyncSession,
        *,
        user_id: int,
        wecom_userid: str,
        display_name: str,
    ) -> bool:
        """把企业微信真实姓名回写到已建档声纹档案（表缺失时优雅忽略）。"""
        try:
            async with db.begin_nested():
                vp = (
                    (
                        await db.execute(
                            select(MtUserVoiceprint).where(MtUserVoiceprint.user_id == user_id)
                        )
                    )
                    .scalars()
                    .first()
                )
                if vp is None:
                    return False
                current_name = (vp.display_name or '').strip()
                need_name_update = (
                    not current_name
                    or current_name.lower() == wecom_userid.lower()
                    or current_name.startswith('wecom_')
                )
                need_userid_update = bool(wecom_userid) and not (vp.wecom_userid or '').strip()
                if not need_name_update and not need_userid_update:
                    return False
                if need_name_update:
                    vp.display_name = display_name[:64]
                if need_userid_update or need_name_update:
                    vp.wecom_userid = wecom_userid[:128]
                vp.update_time = TimezoneUtil.utc_now()
                return True
        except (OperationalError, ProgrammingError):
            return False

    @staticmethod
    def _build_legacy_user_name(corp_id: str, wecom_userid: str) -> str:
        """构造旧版企微免登兜底账号名（当工号冲突或为空时使用）。"""
        suffix = hashlib.md5(f'{corp_id}:{wecom_userid}'.encode('utf-8')).hexdigest()[:10]
        return f'wecom_{suffix}'

    @classmethod
    async def _resolve_target_user_name(
        cls,
        db: AsyncSession,
        *,
        wecom_userid: str,
        corp_id: str,
        exclude_user_id: int | None = None,
    ) -> str:
        """优先使用企微工号（wecom_userid）作为系统登录账号名；若被其他在用账号占用则回退哈希账号名。"""
        candidate = (wecom_userid or '').strip()[:30]
        if candidate:
            stmt = select(SysUser.user_id).where(SysUser.user_name == candidate, SysUser.del_flag == '0')
            if exclude_user_id is not None:
                stmt = stmt.where(SysUser.user_id != exclude_user_id)
            occupied = (await db.execute(stmt)).scalars().first()
            if occupied is None:
                return candidate
        return cls._build_legacy_user_name(corp_id, wecom_userid)

    @classmethod
    async def sync_legacy_usernames(cls, db: AsyncSession) -> int:
        """幂等将历史企微免登自动创建的 wecom_* 账号名同步为对应企微工号（wecom_userid）。"""
        rows = (
            await db.execute(
                select(SysUser, MtWeComUserBind)
                .join(MtWeComUserBind, MtWeComUserBind.user_id == SysUser.user_id)
                .where(
                    SysUser.create_by == 'wecom:oauth',
                    SysUser.del_flag == '0',
                    SysUser.user_name.like('wecom_%'),
                )
            )
        ).all()
        updated = 0
        for user, bind in rows:
            wecom_uid = (bind.wecom_userid or '').strip()
            if not wecom_uid:
                continue
            target_name = await cls._resolve_target_user_name(
                db,
                wecom_userid=wecom_uid,
                corp_id=bind.corp_id or '',
                exclude_user_id=int(user.user_id),
            )
            if target_name and user.user_name != target_name:
                user.user_name = target_name
                updated += 1
        if updated:
            await db.flush()
        return updated

    @classmethod
    async def backfill_empty_passwords(cls, db: AsyncSession) -> int:
        """幂等为历史企微免登自动创建且密码为空的账号补齐默认密码（002690）。"""
        rows = (
            (
                await db.execute(
                    select(SysUser).where(
                        SysUser.create_by == 'wecom:oauth',
                        SysUser.del_flag == '0',
                        (SysUser.password.is_(None)) | (SysUser.password == ''),
                    )
                )
            )
            .scalars()
            .all()
        )
        updated = 0
        for user in rows:
            user.password = PwdUtil.get_password_hash(WECOM_DEFAULT_PASSWORD)
            if user.pwd_update_date is None:
                user.pwd_update_date = TimezoneUtil.utc_now()
            updated += 1
        if updated:
            await db.flush()
        return updated

    @classmethod
    async def _get_or_create_user(
        cls,
        db: AsyncSession,
        *,
        wecom_userid: str,
        display_name: str,
        corp_id: str,
        avatar_url: str = '',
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
                dirty = False
                if user.create_by == 'wecom:oauth' and not (user.password or '').strip():
                    user.password = PwdUtil.get_password_hash(WECOM_DEFAULT_PASSWORD)
                    if user.pwd_update_date is None:
                        user.pwd_update_date = TimezoneUtil.utc_now()
                    dirty = True
                elif user.create_by == 'wecom:oauth' and user.pwd_update_date is None:
                    user.pwd_update_date = TimezoneUtil.utc_now()
                    dirty = True
                if user.create_by == 'wecom:oauth' and (user.user_name or '').startswith('wecom_'):
                    target_name = await cls._resolve_target_user_name(
                        db,
                        wecom_userid=wecom_userid,
                        corp_id=corp_id,
                        exclude_user_id=int(user.user_id),
                    )
                    if target_name and user.user_name != target_name:
                        user.user_name = target_name
                        dirty = True
                avatar = (avatar_url or '').strip()
                if avatar and (bind.avatar_url or '') != avatar:
                    bind.avatar_url = avatar[:500]
                    bind.update_time = TimezoneUtil.utc_now()
                    dirty = True
                if display_name and display_name != wecom_userid:
                    if not bind.wecom_name or bind.wecom_name == wecom_userid:
                        bind.wecom_name = display_name[:64]
                        bind.update_time = TimezoneUtil.utc_now()
                        dirty = True
                    if not user.nick_name or user.nick_name == wecom_userid or user.nick_name.startswith('wecom_'):
                        user.nick_name = display_name[:30]
                        dirty = True
                    await cls._sync_voiceprint_profile(
                        db,
                        user_id=int(user.user_id),
                        wecom_userid=wecom_userid,
                        display_name=display_name,
                    )
                if dirty:
                    await db.flush()
                await IdentitySubjectService.repair_missing_subject(
                    db,
                    int(user.user_id),
                    create_by='wecom:oauth',
                )
                return user, bind

        # 自动创建系统账号：优先使用企微工号（wecom_userid，最长 30 位）；冲突时回退哈希账号名
        legacy_user_name = cls._build_legacy_user_name(corp_id, wecom_userid)
        user_name = await cls._resolve_target_user_name(
            db,
            wecom_userid=wecom_userid,
            corp_id=corp_id,
        )
        user = (
            (
                await db.execute(
                    select(SysUser).where(
                        SysUser.user_name.in_([user_name, legacy_user_name]),
                        SysUser.del_flag == '0',
                        SysUser.create_by == 'wecom:oauth',
                    )
                )
            )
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
                password=PwdUtil.get_password_hash(WECOM_DEFAULT_PASSWORD),
                pwd_update_date=TimezoneUtil.utc_now(),
                create_by='wecom:oauth',
                remark=f'企微免登自动创建（userid={wecom_userid}）',
            )
            db.add(user)
            await db.flush()
            # 分配普通用户角色 role_id=2，使其具备会议相关权限
            db.add(SysUserRole(user_id=int(user.user_id), role_id=2))
            await db.flush()
            await IdentitySubjectService.create_for_new_user(
                db,
                user_id=int(user.user_id),
                create_by='wecom:oauth',
            )
        else:
            if (user.user_name or '').startswith('wecom_'):
                upgraded_name = await cls._resolve_target_user_name(
                    db,
                    wecom_userid=wecom_userid,
                    corp_id=corp_id,
                    exclude_user_id=int(user.user_id),
                )
                if upgraded_name and user.user_name != upgraded_name:
                    user.user_name = upgraded_name
                    await db.flush()
            await IdentitySubjectService.repair_missing_subject(
                db,
                int(user.user_id),
                create_by='wecom:oauth',
            )

        if bind is None:
            bind = MtWeComUserBind(
                user_id=int(user.user_id),
                corp_id=corp_id,
                wecom_userid=wecom_userid,
                wecom_name=display_name[:64],
                avatar_url=(avatar_url or '').strip()[:500],
                create_time=TimezoneUtil.utc_now(),
                update_time=TimezoneUtil.utc_now(),
            )
            db.add(bind)
            await db.flush()
        else:
            bind.wecom_name = display_name[:64]
            if (avatar_url or '').strip():
                bind.avatar_url = avatar_url.strip()[:500]
            bind.update_time = TimezoneUtil.utc_now()
        if display_name and display_name != wecom_userid:
            await cls._sync_voiceprint_profile(
                db,
                user_id=int(user.user_id),
                wecom_userid=wecom_userid,
                display_name=display_name,
            )
        await db.flush()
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
            avatar_url=identity.get('avatar', ''),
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
