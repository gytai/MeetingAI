"""会议待办闭环调度 job（DB 驱动 sys_job 调用目标）。

- `module_meeting.jobs.sync_feishu_action_status`：轮询对账飞书任务状态回写 mt_action_item（幂等）；
- `module_meeting.jobs.remind_overdue_actions`：每日扫描逾期未完成待办并按已启用通道催办。

业务逻辑放在 `run_*` 函数中便于单测；job 包装仅负责开数据库会话。
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import DataSourceRegistry
from module_meeting.entity.do.meeting_do import MtActionItem, MtActionReminder, MtMeeting
from module_push.channel import get_enabled_channels
from utils.log_util import logger
from utils.time_util import TimezoneUtil

UNFINISHED_STATUSES = ('0', '1')


async def run_sync_feishu_action_status(db: AsyncSession) -> dict[str, int]:
    """
    拉取 feishu_task_guid 非空且未完成的待办，对账飞书任务状态并回写。

    幂等：按 feishu_task_guid 逐条处理，仅当远端状态与本地不同才更新；
    单条失败仅记日志，下一轮重试。mock/webhook 模式远端返回 None 时跳过。
    """
    from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

    rows = (
        (
            await db.execute(
                select(MtActionItem).where(
                    MtActionItem.feishu_task_guid.isnot(None),
                    MtActionItem.feishu_task_guid != '',
                    MtActionItem.status.in_(UNFINISHED_STATUSES),
                )
            )
        )
        .scalars()
        .all()
    )
    checked = updated = failed = 0
    for action in rows:
        try:
            remote_status = await FeishuService.fetch_task_status(db, str(action.feishu_task_guid))
        except Exception as exc:
            failed += 1
            logger.warning(f'飞书任务状态对账失败（下轮重试）action={action.action_id} guid={action.feishu_task_guid}: {exc}')
            continue
        checked += 1
        if remote_status is None or remote_status == action.status:
            continue
        action.status = remote_status
        action.update_by = 'system:feishu-sync'
        action.update_time = TimezoneUtil.utc_now()
        updated += 1
    if rows:
        await db.commit()
    logger.info(f'飞书待办状态对账完成：检查{checked}条，回写{updated}条，失败{failed}条')
    return {'checked': checked, 'updated': updated, 'failed': failed}


async def _safe_load_push_settings(db: AsyncSession) -> dict[str, str]:
    """读取推送通道配置；无 sys_config 表的单测环境回退安全默认值。"""
    defaults = {
        'feishu_enabled': '1',
        'wecom_enabled': '0',
        'wecom_webhook_url': '',
        'wecom_secret': '',
        'wecom_delivery_mode': 'webhook',
        'remind_upcoming_enabled': '1',
        'remind_upcoming_lead_minutes': '10',
        'remind_overdue_enabled': '1',
    }
    try:
        from module_push.channel import load_push_settings  # noqa: PLC0415

        settings = await load_push_settings(db)
    except Exception:
        return defaults
    if not isinstance(settings, dict):
        return defaults
    merged = dict(defaults)
    for key, value in settings.items():
        if value is not None:
            merged[key] = str(value)
    return merged


async def run_remind_overdue_actions(db: AsyncSession, today: date | None = None) -> dict[str, Any]:
    """
    扫描 status≠2 且 due_date 已过的待办，按已启用通道与统一 delivery_mode 催办并记录 mt_action_reminder。

    - 逾期待办催办总开关 meeting.remind.overdue.enabled='0' 时直接跳过；
    - webhook：仅群机器人；app：仅自建应用私信（跳过企微群机器人）；both：双路合并；
    - 责任人未绑定 wecom_userid 时回退提醒会议主持人（若主持人已绑定）；
    - 责任人不明（无 assignee_name 且无 assignee_user_id）时在文案中标注「责任人待确认」，
      不自动指派，仅提醒会议组织者（host_user_name）。
    """
    from module_wecom.config import (  # noqa: PLC0415
        KEY_DELIVERY_MODE,
        KEY_REMIND_OVERDUE_ENABLED,
        get_wecom_config,
        is_app_configured,
        normalize_delivery_mode,
    )

    config = await get_wecom_config(db)
    if str(config.get(KEY_REMIND_OVERDUE_ENABLED) or '1').strip() == '0':
        logger.info('逾期催办：总开关已关闭，跳过本轮')
        return {'overdue': 0, 'sent': 0, 'failed': 0, 'skipped': True}

    today = today or date.today()
    rows = (
        (
            await db.execute(
                select(MtActionItem, MtMeeting)
                .join(MtMeeting, MtMeeting.meeting_id == MtActionItem.meeting_id)
                .where(
                    MtActionItem.status.in_(UNFINISHED_STATUSES),
                    MtActionItem.due_date.isnot(None),
                    MtActionItem.due_date < today,
                    MtMeeting.del_flag == '0',
                )
            )
        )
        .all()
    )
    channels = await get_enabled_channels(db)
    delivery_mode = normalize_delivery_mode(config.get(KEY_DELIVERY_MODE) or 'webhook')
    wecom_channel_enabled = any(channel.name == 'wecom' for channel in channels)
    # app 模式跳过企微群机器人；webhook/both 保留群机器人（飞书通道独立保持原行为）
    group_channels = [channel for channel in channels if channel.name != 'wecom'] if delivery_mode == 'app' else channels
    # 企微自建应用是否已配置（用于无企微通道时的老配置兼容）
    wecom_app_configured = is_app_configured(config)
    send_app_private = delivery_mode in ('app', 'both') or (
        not wecom_channel_enabled and wecom_app_configured
    )

    if not group_channels and not send_app_private:
        logger.info('逾期催办：无已启用推送通道，跳过本轮')
        return {'overdue': len(rows), 'sent': 0, 'failed': 0}

    from module_meeting.dao.meeting_dao import MeetingDao  # noqa: PLC0415
    from module_wecom.message_service import WeComMessageService  # noqa: PLC0415

    base_url = str(config.get('meeting.wecom.app_base_url') or '').strip().rstrip('/')
    todos_url = f'{base_url}/m/todos' if base_url else ''
    sent = failed = 0
    now = TimezoneUtil.utc_now()

    for action, meeting in rows:
        assignee = (action.assignee_name or '').strip()
        assignee_text = assignee if assignee or action.assignee_user_id else '责任人待确认'
        host = (meeting.host_user_name or '').strip()
        lines = [
            f'⏰ 待办催办：{action.task_title}',
            f'所属会议：{meeting.title}',
            f'负责人：{assignee_text}',
            f'截止日期：{action.due_date.isoformat()}（已逾期）',
        ]
        if host:
            lines.append(f'请组织者 {host} 关注跟进')
        text = '\n'.join(lines)
        for channel in group_channels:
            try:
                res = await channel.push_text(db, text)
                db.add(
                    MtActionReminder(
                        action_id=action.action_id,
                        channel=channel.name,
                        target=str(res.get('msgId') or res.get('mode') or ''),
                        remind_status='1' if res.get('ok') else '2',
                        error_msg='' if res.get('ok') else str(res.get('message') or ''),
                        create_time=now,
                    )
                )
                sent += 1
            except Exception as exc:
                failed += 1
                db.add(
                    MtActionReminder(
                        action_id=action.action_id,
                        channel=channel.name,
                        target='',
                        remind_status='2',
                        error_msg=str(exc)[:500],
                        create_time=now,
                    )
                )
                logger.warning(f'逾期催办推送失败 action={action.action_id} channel={channel.name}: {exc}')

        # 企微自建应用私信催办：按 delivery_mode 精准私发责任人（未绑定则回退主持人）
        if send_app_private:
            wecom_userid = (action.wecom_userid or '').strip()
            if not wecom_userid and action.assignee_user_id:
                bind = await MeetingDao.get_bind_by_user_id(db, action.assignee_user_id)
                wecom_userid = (bind.wecom_userid if bind else '') or ''
            if not wecom_userid and meeting.host_user_id:
                bind = await MeetingDao.get_bind_by_user_id(db, meeting.host_user_id)
                wecom_userid = (bind.wecom_userid if bind else '') or ''
            if wecom_userid:
                try:
                    app_res = await WeComMessageService.send_overdue_reminder_to_user(
                        db,
                        userid=wecom_userid,
                        task_title=action.task_title or '',
                        meeting_title=meeting.title or '',
                        due_date=action.due_date.isoformat() if action.due_date else '',
                        todos_url=todos_url,
                    )
                    db.add(
                        MtActionReminder(
                            action_id=action.action_id,
                            channel='wecom_app',
                            target=str(app_res.get('msgId') or app_res.get('mode') or ''),
                            remind_status='1' if app_res.get('ok') else '2',
                            error_msg='' if app_res.get('ok') else str(app_res.get('error') or ''),
                            create_time=now,
                        )
                    )
                    sent += 1
                except Exception as exc:
                    failed += 1
                    db.add(
                        MtActionReminder(
                            action_id=action.action_id,
                            channel='wecom_app',
                            target='',
                            remind_status='2',
                            error_msg=str(exc)[:500],
                            create_time=now,
                        )
                    )
                    logger.warning(f'企微私信催办失败 action={action.action_id}: {exc}')
    await db.commit()
    logger.info(f'逾期催办完成：逾期{len(rows)}条，发送{sent}次，失败{failed}次')
    return {'overdue': len(rows), 'sent': sent, 'failed': failed}


async def run_remind_upcoming_meetings(
    db: AsyncSession, now: datetime | None = None, *, window_minutes: int | None = None
) -> dict[str, Any]:
    """
    扫描 [now, now+window] 内即将开始、未提醒、未删除的会议，
    按统一 delivery_mode 发送企微会前提醒卡片/群通知（含同系列未完成待办预览），
    并置 pre_remind_sent='1'（幂等）。

    - meeting.remind.upcoming.enabled='0' 时直接跳过；
    - window_minutes 未显式传入时读取 meeting.remind.upcoming.lead_minutes（默认 10，clamp 1~120）；
    - app/both：自建应用私发参会人提醒卡片；webhook/both 且企微推送开启时同步群机器人通知。

    :param db: 异步数据库会话
    :param now: 当前 UTC 时刻（便于单测注入）
    :param window_minutes: 提前扫描窗口（分钟）
    :return: {'upcoming': 会议数, 'sent': 已提醒会议数}
    """
    from datetime import UTC

    from module_meeting.dao.meeting_dao import MeetingDao  # noqa: PLC0415
    from module_wecom.config import (  # noqa: PLC0415
        KEY_DELIVERY_MODE,
        KEY_REMIND_UPCOMING_ENABLED,
        KEY_REMIND_UPCOMING_LEAD_MINUTES,
        get_wecom_config,
        normalize_delivery_mode,
    )
    from module_wecom.message_service import WeComMessageService  # noqa: PLC0415

    config = await get_wecom_config(db)
    if str(config.get(KEY_REMIND_UPCOMING_ENABLED) or '1').strip() == '0':
        logger.info('会前提醒：总开关已关闭，跳过本轮')
        return {'upcoming': 0, 'sent': 0, 'skipped': True}

    if window_minutes is None:
        try:
            window_minutes = int(str(config.get(KEY_REMIND_UPCOMING_LEAD_MINUTES) or '10').strip() or '10')
        except (TypeError, ValueError):
            window_minutes = 10
        window_minutes = max(1, min(120, window_minutes))
    settings = await _safe_load_push_settings(db)
    delivery_mode = normalize_delivery_mode(
        config.get(KEY_DELIVERY_MODE) or settings.get('wecom_delivery_mode') or 'webhook'
    )
    wecom_enabled = str(settings.get('wecom_enabled') or '0').strip() in ('1', 'true', 'True')
    send_app = delivery_mode in ('app', 'both') or not wecom_enabled
    send_group = delivery_mode in ('webhook', 'both') and wecom_enabled

    now = now or TimezoneUtil.utc_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    meetings = await MeetingDao.get_upcoming_meetings(db, now, window_minutes=window_minutes)
    app_base_url = str(config.get('meeting.wecom.app_base_url') or '').strip().rstrip('/')

    webhook_channel = None
    if send_group:
        from module_push.wecom_channel import WeComChannel  # noqa: PLC0415

        webhook_channel = WeComChannel(
            webhook_url=str(settings.get('wecom_webhook_url') or ''),
            secret=str(settings.get('wecom_secret') or ''),
        )

    from module_meeting.service.meeting_access import MeetingActor  # noqa: PLC0415

    sent = 0
    for meeting in meetings:
        attendees = await MeetingDao.get_attendees_by_meeting(db, meeting.meeting_id)
        userids = [a.wecom_userid for a in attendees if (a.wecom_userid or '').strip()]
        # 仅在当前会议发起人/主持人可见范围内检索同系列上期待办，避免不同团队同名系列串场泄露
        owner_uid = int(meeting.host_user_id) if meeting.host_user_id is not None else None
        owner_name = str(meeting.create_by or '').strip()
        if meeting.series_key and (owner_uid is not None or owner_name):
            owner_wecom = ''
            if owner_uid is not None:
                bind = await MeetingDao.get_bind_by_user_id(db, owner_uid)
                owner_wecom = (bind.wecom_userid or '').strip() if bind else ''
            series_actor = MeetingActor(
                user_id=owner_uid,
                user_name=owner_name,
                is_admin=False,
                wecom_userid=owner_wecom,
            )
            pending = await MeetingDao.get_series_pending_actions(
                db, meeting.series_key or '', exclude_meeting_id=meeting.meeting_id, actor=series_actor
            )
        else:
            pending = []
        meeting_url = f'{app_base_url}/m/room/{meeting.meeting_id}' if app_base_url else ''
        start_str = meeting.planned_start_time.strftime('%Y-%m-%d %H:%M') if meeting.planned_start_time else ''
        delivered = False

        if send_app:
            try:
                app_res = await WeComMessageService.send_meeting_reminder_card(
                    db,
                    userids=userids,
                    meeting_title=meeting.title or '',
                    start_time=start_str,
                    meeting_url=meeting_url,
                    pending_actions=pending,
                )
                if app_res is None or app_res.get('ok', True):
                    delivered = True
            except Exception as exc:
                logger.warning(f'会前提醒 app 私信失败（下轮重试）meeting={meeting.meeting_id}: {exc}')

        if send_group and webhook_channel is not None:
            try:
                group_lines = [
                    f'📅 会前提醒：{meeting.title or ""}',
                    f'开始时间：{start_str}',
                ]
                if pending:
                    group_lines.append(f'上次同系列未完成待办：{len(pending)} 项')
                if meeting_url:
                    group_lines.append(f'[点击进入会议室]({meeting_url})')
                group_res = await webhook_channel.push_text(db, '\n'.join(group_lines))
                if group_res is None or group_res.get('ok', True):
                    delivered = True
            except Exception as exc:
                logger.warning(f'会前提醒群机器人通知失败（下轮重试）meeting={meeting.meeting_id}: {exc}')

        if not delivered:
            continue
        try:
            await MeetingDao.mark_pre_remind_sent(db, meeting.meeting_id)
            await db.commit()
            sent += 1
        except Exception as exc:
            logger.warning(f'会前提醒状态回写失败（下轮重试）meeting={meeting.meeting_id}: {exc}')
    logger.info(f'会前提醒完成：待提醒{len(meetings)}场，已提醒{sent}场')
    return {'upcoming': len(meetings), 'sent': sent}


async def remind_upcoming_meetings(*args: Any, **kwargs: Any) -> None:
    """sys_job 调用目标：会前提醒推送。"""
    async with DataSourceRegistry.session() as db:
        await run_remind_upcoming_meetings(db)


async def sync_feishu_action_status(*args: Any, **kwargs: Any) -> None:
    """sys_job 调用目标：飞书待办状态轮询对账。"""
    async with DataSourceRegistry.session() as db:
        await run_sync_feishu_action_status(db)


async def remind_overdue_actions(*args: Any, **kwargs: Any) -> None:
    """sys_job 调用目标：逾期待办催办。"""
    async with DataSourceRegistry.session() as db:
        await run_remind_overdue_actions(db)