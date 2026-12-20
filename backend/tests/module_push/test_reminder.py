"""逾期催办 job：筛选条件、通道推送与催办记录。"""

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from module_meeting.entity.do.meeting_do import MtActionItem, MtActionReminder, MtMeeting
from module_meeting.jobs import run_remind_overdue_actions

TODAY = date(2026, 12, 20)


async def _seed(session, *, due: date | None, status: str = '0', assignee: str = '', title: str = '事项'):
    meeting = MtMeeting(title='周例会', status='2', host_user_name='王组织')
    session.add(meeting)
    await session.flush()
    action = MtActionItem(
        meeting_id=meeting.meeting_id,
        task_title=title,
        assignee_name=assignee,
        due_date=due,
        status=status,
    )
    session.add(action)
    await session.commit()
    return action


@pytest.mark.asyncio
async def test_remind_filters_and_records(data_session):
    overdue = await _seed(data_session, due=TODAY - timedelta(days=2), assignee='李四')
    await _seed(data_session, due=TODAY + timedelta(days=1))  # 未逾期
    await _seed(data_session, due=TODAY - timedelta(days=1), status='2')  # 已完成
    await _seed(data_session, due=TODAY - timedelta(days=1), status='3')  # 已取消
    await _seed(data_session, due=None)  # 无截止日

    with patch(
        'module_push.feishu_channel.FeishuChannel.push_text',
        new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'm1'}),
    ) as push:
        res = await run_remind_overdue_actions(data_session, today=TODAY)

    assert res == {'overdue': 1, 'sent': 1, 'failed': 0}
    assert push.await_count == 1
    text = push.await_args.args[1]
    assert '李四' in text and '王组织' in text and '已逾期' in text

    reminders = (await data_session.execute(MtActionReminder.__table__.select())).all()
    assert len(reminders) == 1
    assert reminders[0].channel == 'feishu'
    assert reminders[0].remind_status == '1'
    assert reminders[0].action_id == overdue.action_id


@pytest.mark.asyncio
async def test_remind_unknown_assignee_marked_pending(data_session):
    await _seed(data_session, due=TODAY - timedelta(days=1), assignee='')

    with patch(
        'module_push.feishu_channel.FeishuChannel.push_text',
        new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
    ) as push:
        await run_remind_overdue_actions(data_session, today=TODAY)

    text = push.await_args.args[1]
    assert '责任人待确认' in text
    assert '王组织' in text  # 只提醒组织者，不自动指派


@pytest.mark.asyncio
async def test_remind_no_channels_skips(data_session):
    await _seed(data_session, due=TODAY - timedelta(days=1))
    with patch('module_push.channel.load_push_settings', new=AsyncMock(return_value={
        'feishu_enabled': '0', 'wecom_enabled': '0', 'wecom_webhook_url': '', 'wecom_secret': '',
    })):
        res = await run_remind_overdue_actions(data_session, today=TODAY)
    assert res == {'overdue': 1, 'sent': 0, 'failed': 0}


@pytest.mark.asyncio
async def test_remind_failure_recorded(data_session):
    await _seed(data_session, due=TODAY - timedelta(days=1))
    with patch(
        'module_push.feishu_channel.FeishuChannel.push_text',
        new=AsyncMock(side_effect=RuntimeError('通道挂了')),
    ):
        res = await run_remind_overdue_actions(data_session, today=TODAY)
    assert res['failed'] == 1
    rows = (await data_session.execute(MtActionReminder.__table__.select())).all()
    assert rows[0].remind_status == '2'
    assert '通道挂了' in (rows[0].error_msg or '')