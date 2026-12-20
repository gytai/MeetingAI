"""会议待办闭环调度 job（DB 驱动 sys_job 调用目标）。

- `module_meeting.jobs.sync_feishu_action_status`：轮询对账飞书任务状态回写 mt_action_item（幂等）；
- `module_meeting.jobs.remind_overdue_actions`：每日扫描逾期未完成待办并按已启用通道催办。

业务逻辑放在 `run_*` 函数中便于单测；job 包装仅负责开数据库会话。
"""

from datetime import date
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


async def run_remind_overdue_actions(db: AsyncSession, today: date | None = None) -> dict[str, int]:
    """
    扫描 status≠2 且 due_date 已过的待办，按已启用通道推送催办并记录 mt_action_reminder。

    责任人不明（无 assignee_name 且无 assignee_user_id）时在文案中标注「责任人待确认」，
    不自动指派，仅提醒会议组织者（host_user_name）。
    """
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
    if not channels:
        logger.info('逾期催办：无已启用推送通道，跳过本轮')
        return {'overdue': len(rows), 'sent': 0, 'failed': 0}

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
        for channel in channels:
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
    await db.commit()
    logger.info(f'逾期催办完成：逾期{len(rows)}条，发送{sent}次，失败{failed}次')
    return {'overdue': len(rows), 'sent': sent, 'failed': failed}


async def sync_feishu_action_status(*args: Any, **kwargs: Any) -> None:
    """sys_job 调用目标：飞书待办状态轮询对账。"""
    async with DataSourceRegistry.session() as db:
        await run_sync_feishu_action_status(db)


async def remind_overdue_actions(*args: Any, **kwargs: Any) -> None:
    """sys_job 调用目标：逾期待办催办。"""
    async with DataSourceRegistry.session() as db:
        await run_remind_overdue_actions(db)