"""
会议数据权限中心（读权限 / 管理写权限 / 待办操作权限 / 列表 SQL 过滤口径）。

口径约定：
1. 超级管理员（admin / *:*:* / user_id==1）：
   - 拥有全部会议与待办的读/写管理权限；
   - 列表查询默认看全部，但传入 scope='mine'（如企微移动端首页、管理员切“只看我的”）时仅看与本人相关记录。
2. 普通用户（含企业微信 OAuth 自动建号的普通角色）：
   - 列表与单条可读（仅发起或参与）：
     - 会议创建者（mt_meeting.create_by == user_name，非空）
     - 会议主持人（mt_meeting.host_user_id == user_id，非空）
     - 会议参会人（mt_meeting_attendee 匹配 user_id 或已绑定的 wecom_userid）
     - 会议待办责任人（mt_action_item 匹配 assignee_user_id 或已绑定的 wecom_userid）
   - 会议管理写操作（编辑/删除/开始/结束/参会人/上传删录音/重转写/生成编辑推送纪要/新增删待办等）：
     - 仅会议创建者或主持人可做（普通参会人拒绝）。
   - 待办编辑（PUT /meeting/action）：
     - 会议管理者（创建者/主持人/超管）可编辑全部字段；
     - 待办责任人本人可更新状态（完成/进行中/重开），但不可篡改他人待办或把待办改派他人。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, exists, false, or_, select, true
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import aliased

from exceptions.exception import ServiceException
from module_admin.entity.do.role_do import SysRole
from module_admin.entity.do.user_do import SysUser, SysUserRole
from module_meeting.entity.do.meeting_do import (
    MtActionItem,
    MtMeeting,
    MtMeetingAttendee,
    MtWeComUserBind,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

_DENIED = 'MEETING_ACCESS_DENIED：无权向该会议上传录音'


@dataclass(frozen=True)
class MeetingActor:
    """当前请求操作者身份（供会议与待办权限校验及列表过滤共用）。"""

    user_id: int | None
    user_name: str
    is_admin: bool = False
    wecom_userid: str = ''

    @property
    def account(self) -> str:
        return (self.user_name or '').strip()

    @property
    def normalized_wecom_userid(self) -> str:
        return (self.wecom_userid or '').strip()


def is_admin_user(current_user: Any) -> bool:
    """判定 CurrentUserModel 是否为超级管理员。"""
    if current_user is None:
        return False
    user = getattr(current_user, 'user', None)
    permissions = getattr(current_user, 'permissions', None) or []
    if '*:*:*' in permissions:
        return True
    if user is None:
        return False
    if bool(getattr(user, 'admin', False)):
        return True
    user_id = getattr(user, 'user_id', None)
    return user_id == 1


async def _get_configured_corp_id(db: AsyncSession) -> str:
    """获取当前系统配置的可信企业微信 CorpID（未配置或测试缺表时返回空串）。"""
    try:
        from module_wecom.config import KEY_CORP_ID, get_wecom_config  # noqa: PLC0415

        async with db.begin_nested():
            config = await get_wecom_config(db)
            return str(config.get(KEY_CORP_ID) or '').strip()
    except Exception:
        return ''


async def _lookup_wecom_userid(db: AsyncSession, user_id: int | None) -> str:
    """按系统用户ID查询当前企业下已绑定的企微 userid（缺表或未绑定时返回空串）。"""
    if user_id is None:
        return ''
    corp_id = await _get_configured_corp_id(db)
    try:
        async with db.begin_nested():
            stmt = select(MtWeComUserBind.wecom_userid).where(MtWeComUserBind.user_id == user_id)
            if corp_id:
                stmt = stmt.where(MtWeComUserBind.corp_id == corp_id)
            row = (await db.execute(stmt)).scalar_one_or_none()
            return str(row or '').strip()
    except (OperationalError, ProgrammingError):
        return ''


async def resolve_meeting_actor(db: AsyncSession, current_user: Any) -> MeetingActor:
    """从 FastAPI CurrentUserModel 构建 MeetingActor（附带企微绑定 userid）。"""
    user = getattr(current_user, 'user', None)
    raw_user_id = getattr(user, 'user_id', None) if user is not None else None
    user_id = int(raw_user_id) if raw_user_id is not None else None
    user_name = str(getattr(user, 'user_name', '') or '').strip() if user is not None else ''
    admin = is_admin_user(current_user)
    wecom_userid = await _lookup_wecom_userid(db, user_id)
    return MeetingActor(
        user_id=user_id,
        user_name=user_name,
        is_admin=admin,
        wecom_userid=wecom_userid,
    )


async def resolve_actor_from_user_id(db: AsyncSession, user_id: int) -> MeetingActor | None:
    """
    从数据库解析指定 user_id 的完整 MeetingActor（供 WebSocket 握手与后台任务使用）。

    与 HTTP 鉴权保持一致：仅允许存在、未删除（del_flag='0'）且状态正常（status='0'）的账号。
    """
    db_user = (
        await db.execute(
            select(SysUser).where(
                SysUser.user_id == user_id,
                SysUser.del_flag == '0',
                SysUser.status == '0',
            )
        )
    ).scalars().first()
    if db_user is None:
        return None
    user_name = str(db_user.user_name or '').strip()

    admin = user_id == 1
    if not admin:
        try:
            async with db.begin_nested():
                admin_role = (
                    await db.execute(
                        select(SysRole.role_id)
                        .join(SysUserRole, SysUserRole.role_id == SysRole.role_id)
                        .where(
                            SysUserRole.user_id == user_id,
                            SysRole.del_flag == '0',
                            SysRole.status == '0',
                            or_(SysRole.role_id == 1, SysRole.role_key == 'admin'),
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                admin = admin_role is not None
        except (OperationalError, ProgrammingError):
            admin = user_id == 1

    wecom_userid = await _lookup_wecom_userid(db, user_id)
    return MeetingActor(
        user_id=user_id,
        user_name=user_name,
        is_admin=admin,
        wecom_userid=wecom_userid,
    )


def assert_meeting_writable(
    meeting: Any,
    *,
    operator_name: str,
    operator_user_id: int | None,
    is_admin: bool = False,
) -> None:
    """
    校验当前账号是否可向该会议写入录音：仅创建者、主持人或超级管理员可写。

    纵深防御：空账号一律拒绝；创建者匹配要求会议 create_by 非空；
    主持人匹配要求 operator_user_id 与 meeting.host_user_id 都非空且相等。
    """
    account = (operator_name or '').strip()
    if not account:
        raise ServiceException(message='MEETING_ACCESS_DENIED：缺少操作账号，拒绝写入')

    if is_admin:
        return

    creator = str(getattr(meeting, 'create_by', '') or '').strip()
    if creator and creator == account:
        return

    host_user_id = getattr(meeting, 'host_user_id', None)
    if operator_user_id is not None and host_user_id is not None and host_user_id == operator_user_id:
        return

    raise ServiceException(message=_DENIED)


def can_manage_meeting(meeting: Any, actor: MeetingActor) -> bool:
    """判定操作者是否具备该会议的管理写权限（创建者 / 主持人 / 超级管理员）。"""
    if actor.is_admin:
        return True
    account = actor.account
    creator = str(getattr(meeting, 'create_by', '') or '').strip()
    if account and creator and creator == account:
        return True
    host_user_id = getattr(meeting, 'host_user_id', None)
    return actor.user_id is not None and host_user_id is not None and int(host_user_id) == int(actor.user_id)


def assert_meeting_manageable(
    meeting: Any, actor: MeetingActor | None, *, action_label: str = '管理该会议'
) -> None:
    """校验当前操作者具备会议管理权限，否则抛出 MEETING_ACCESS_DENIED。"""
    if actor is None:
        return
    if can_manage_meeting(meeting, actor):
        return
    raise ServiceException(message=f'MEETING_ACCESS_DENIED：仅会议发起人、主持人或管理员可{action_label}')


def is_action_assignee(action: Any, actor: MeetingActor) -> bool:
    """判定操作者是否为该待办的指派责任人（匹配系统 user_id 或企微 wecom_userid）。"""
    assignee_uid = getattr(action, 'assignee_user_id', None)
    if actor.user_id is not None and assignee_uid is not None and int(assignee_uid) == int(actor.user_id):
        return True
    wecom_uid = actor.normalized_wecom_userid
    action_wecom = str(getattr(action, 'wecom_userid', '') or '').strip()
    return bool(wecom_uid and action_wecom and action_wecom == wecom_uid)


async def can_view_meeting(db: AsyncSession, meeting: Any, actor: MeetingActor) -> bool:
    """判定操作者是否可见该会议（管理者 / 参会人 / 该会议待办责任人）。"""
    if can_manage_meeting(meeting, actor):
        return True

    meeting_id = getattr(meeting, 'meeting_id', None)
    if meeting_id is None:
        return False

    wecom_uid = actor.normalized_wecom_userid

    # 1. 参会人名册匹配（user_id 或企微 wecom_userid）
    attendee_conds: list[ColumnElement[bool]] = []
    if actor.user_id is not None:
        attendee_conds.append(MtMeetingAttendee.user_id == actor.user_id)
    if wecom_uid:
        attendee_conds.append(MtMeetingAttendee.wecom_userid == wecom_uid)
    if attendee_conds:
        try:
            async with db.begin_nested():
                hit = (
                    await db.execute(
                        select(MtMeetingAttendee.attendee_id)
                        .where(MtMeetingAttendee.meeting_id == meeting_id, or_(*attendee_conds))
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if hit is not None:
                    return True
        except (OperationalError, ProgrammingError):
            pass

    # 2. 该会议待办责任人匹配（assignee_user_id 或企微 wecom_userid）
    action_conds: list[ColumnElement[bool]] = []
    if actor.user_id is not None:
        action_conds.append(MtActionItem.assignee_user_id == actor.user_id)
    if wecom_uid:
        action_conds.append(MtActionItem.wecom_userid == wecom_uid)
    if action_conds:
        try:
            async with db.begin_nested():
                hit = (
                    await db.execute(
                        select(MtActionItem.action_id)
                        .where(MtActionItem.meeting_id == meeting_id, or_(*action_conds))
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if hit is not None:
                    return True
        except (OperationalError, ProgrammingError):
            pass

    return False


async def assert_meeting_readable(db: AsyncSession, meeting: Any, actor: MeetingActor | None) -> None:
    """校验当前操作者可查看该会议，否则抛出 MEETING_ACCESS_DENIED。"""
    if actor is None:
        return
    if await can_view_meeting(db, meeting, actor):
        return
    raise ServiceException(message='MEETING_ACCESS_DENIED：无权查看该会议')


def build_meeting_visibility_clause(
    actor: MeetingActor | None,
    *,
    scope: str | None = None,
    include_attendees: bool = True,
) -> ColumnElement[bool]:
    """
    构建 mt_meeting 列表查询的 SQL 可见性过滤条件。

    - actor 为 None（内部调度/单测直调）：不过滤；
    - 超级管理员且 scope != 'mine'：返回 true()（可看全库）；
    - 普通用户（无视 scope）或管理员传 scope='mine'：仅返回本人发起、主持、参会或被指派待办的会议。
    """
    if actor is None:
        return true()

    normalized_scope = (scope or '').strip().lower()
    if actor.is_admin and normalized_scope != 'mine':
        return true()

    conds: list[ColumnElement[bool]] = []
    account = actor.account
    if account:
        conds.append(MtMeeting.create_by == account)
    if actor.user_id is not None:
        conds.append(MtMeeting.host_user_id == actor.user_id)

    wecom_uid = actor.normalized_wecom_userid
    if include_attendees:
        attendee_alias = aliased(MtMeetingAttendee)
        attendee_conds: list[ColumnElement[bool]] = []
        if actor.user_id is not None:
            attendee_conds.append(attendee_alias.user_id == actor.user_id)
        if wecom_uid:
            attendee_conds.append(attendee_alias.wecom_userid == wecom_uid)
        if attendee_conds:
            conds.append(
                exists(
                    select(1).where(
                        attendee_alias.meeting_id == MtMeeting.meeting_id,
                        or_(*attendee_conds),
                    )
                )
            )

    action_alias = aliased(MtActionItem)
    action_conds: list[ColumnElement[bool]] = []
    if actor.user_id is not None:
        action_conds.append(action_alias.assignee_user_id == actor.user_id)
    if wecom_uid:
        action_conds.append(action_alias.wecom_userid == wecom_uid)
    if action_conds:
        conds.append(
            exists(
                select(1).where(
                    action_alias.meeting_id == MtMeeting.meeting_id,
                    or_(*action_conds),
                )
            )
        )

    if not conds:
        return false()
    return or_(*conds)


def build_action_visibility_clause(
    actor: MeetingActor | None,
    *,
    scope: str | None = None,
    include_attendees: bool = True,
) -> ColumnElement[bool]:
    """
    构建 mt_action_item（已 join mt_meeting）列表查询的 SQL 可见性过滤条件。

    - scope == 'mine'：仅返回指派给当前用户的待办（企微「我的待办」与角标使用）；
    - 超级管理员且 scope != 'mine'：返回 true()（PC 后台看全库）；
    - 普通用户默认：返回「本人可见会议里的待办」或「指派给本人的待办」。
    """
    if actor is None:
        return true()

    normalized_scope = (scope or '').strip().lower()
    wecom_uid = actor.normalized_wecom_userid
    my_action_conds: list[ColumnElement[bool]] = []
    if actor.user_id is not None:
        my_action_conds.append(MtActionItem.assignee_user_id == actor.user_id)
    if wecom_uid:
        my_action_conds.append(MtActionItem.wecom_userid == wecom_uid)

    if normalized_scope == 'mine':
        if not my_action_conds:
            return false()
        return or_(*my_action_conds)

    if actor.is_admin:
        return true()

    meeting_clause = build_meeting_visibility_clause(
        actor, scope='mine', include_attendees=include_attendees
    )
    if my_action_conds:
        return or_(meeting_clause, *my_action_conds)
    return meeting_clause
