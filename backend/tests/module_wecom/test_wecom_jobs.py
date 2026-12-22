"""企微定时任务：会前提醒（幂等）与逾期催办私信测试。"""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from module_admin.entity.do.config_do import SysConfig
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtActionItem, MtActionReminder, MtMeeting
from module_meeting.jobs import run_remind_overdue_actions, run_remind_upcoming_meetings


async def _set_config(session, key: str, value: str) -> None:
    session.add(SysConfig(config_name=key, config_key=key, config_value=value, config_type='N'))
    await session.commit()


@pytest.mark.asyncio
async def test_upcoming_meetings_reminder_idempotent(data_session):
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    meeting = MtMeeting(
        title='即将开始的会',
        status='0',
        pre_remind_sent='0',
        del_flag='0',
        planned_start_time=now + timedelta(minutes=10),
        series_key='weekly',
    )
    data_session.add(meeting)
    await data_session.flush()
    await MeetingDao.replace_attendees(
        data_session, meeting.meeting_id, [{'wecom_userid': 'zhangsan', 'display_name': '张三'}]
    )
    await data_session.commit()

    with patch(
        'module_wecom.message_service.WeComMessageService.send_meeting_reminder_card',
        new=AsyncMock(return_value={'ok': True, 'sent': 1}),
    ) as send:
        res = await run_remind_upcoming_meetings(data_session, now=now)
    assert res['upcoming'] == 1 and res['sent'] == 1
    assert send.await_count == 1

    await data_session.refresh(meeting)
    assert meeting.pre_remind_sent == '1'

    # 第二轮不再重复发送
    with patch(
        'module_wecom.message_service.WeComMessageService.send_meeting_reminder_card',
        new=AsyncMock(return_value={'ok': True, 'sent': 1}),
    ) as send2:
        res2 = await run_remind_upcoming_meetings(data_session, now=now)
    assert res2['upcoming'] == 0 and res2['sent'] == 0
    assert send2.await_count == 0


@pytest.mark.asyncio
async def test_upcoming_meetings_outside_window_skipped(data_session):
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    meeting = MtMeeting(
        title='很久以后的会',
        status='0',
        pre_remind_sent='0',
        del_flag='0',
        planned_start_time=now + timedelta(hours=2),
    )
    data_session.add(meeting)
    await data_session.commit()
    res = await run_remind_upcoming_meetings(data_session, now=now)
    assert res['upcoming'] == 0


@pytest.mark.asyncio
async def test_upcoming_meetings_disabled_skips(data_session):
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    meeting = MtMeeting(
        title='即将开始的会',
        status='0',
        pre_remind_sent='0',
        del_flag='0',
        planned_start_time=now + timedelta(minutes=5),
    )
    data_session.add(meeting)
    await data_session.commit()
    await _set_config(data_session, 'meeting.remind.upcoming.enabled', '0')

    with patch(
        'module_wecom.message_service.WeComMessageService.send_meeting_reminder_card',
        new=AsyncMock(return_value={'ok': True, 'sent': 1}),
    ) as send:
        res = await run_remind_upcoming_meetings(data_session, now=now)
    assert res == {'upcoming': 0, 'sent': 0, 'skipped': True}
    assert send.await_count == 0
    await data_session.refresh(meeting)
    assert meeting.pre_remind_sent == '0'


@pytest.mark.asyncio
async def test_upcoming_meetings_custom_lead_minutes_and_history_link(data_session):
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    meeting = MtMeeting(
        title='半小时后开始的会',
        status='0',
        pre_remind_sent='0',
        del_flag='0',
        planned_start_time=now + timedelta(minutes=20),
    )
    data_session.add(meeting)
    await data_session.commit()
    await _set_config(data_session, 'meeting.remind.upcoming.lead_minutes', '30')
    await _set_config(data_session, 'meeting.wecom.app_base_url', 'https://h5.example')

    with patch(
        'module_wecom.message_service.WeComMessageService.send_meeting_reminder_card',
        new=AsyncMock(return_value={'ok': True, 'sent': 1}),
    ) as send:
        res = await run_remind_upcoming_meetings(data_session, now=now)
    assert res['upcoming'] == 1 and res['sent'] == 1
    assert send.await_count == 1
    assert send.await_args.kwargs['meeting_url'] == f'https://h5.example/m/room/{meeting.meeting_id}'
    await data_session.refresh(meeting)
    assert meeting.pre_remind_sent == '1'


@pytest.mark.asyncio
async def test_overdue_actions_disabled_skips(data_session):
    meeting = MtMeeting(title='周会', status='2', host_user_name='主持人')
    data_session.add(meeting)
    await data_session.flush()
    data_session.add(
        MtActionItem(
            meeting_id=meeting.meeting_id,
            task_title='逾期待办',
            assignee_name='张三',
            wecom_userid='zhangsan',
            due_date=date(2026, 12, 20),
            status='0',
        )
    )
    await data_session.commit()
    await _set_config(data_session, 'meeting.remind.overdue.enabled', '0')

    with patch(
        'module_wecom.message_service.WeComMessageService.send_overdue_reminder_to_user',
        new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
    ) as send:
        res = await run_remind_overdue_actions(data_session, today=date(2026, 12, 22))
    assert res == {'overdue': 0, 'sent': 0, 'failed': 0, 'skipped': True}
    assert send.await_count == 0


@pytest.mark.asyncio
async def test_overdue_action_wecom_app_private_reminder(data_session):
    meeting = MtMeeting(title='周会', status='2', host_user_name='主持人')
    data_session.add(meeting)
    await data_session.flush()
    action = MtActionItem(
        meeting_id=meeting.meeting_id,
        task_title='逾期待办',
        assignee_name='张三',
        wecom_userid='zhangsan',
        due_date=date(2026, 12, 20),
        status='0',
    )
    data_session.add(action)
    await data_session.commit()

    with (
        patch('module_push.channel.load_push_settings', new=AsyncMock(return_value={
            'feishu_enabled': '0', 'wecom_enabled': '0', 'wecom_webhook_url': '', 'wecom_secret': '',
        })),
        patch('module_wecom.config.get_wecom_config', new=AsyncMock(return_value={
            'meeting.wecom.corp_id': 'ww_demo',
            'meeting.wecom.agent_id': '1000002',
            'meeting.wecom.secret': 'secret',
            'meeting.push.wecom.delivery_mode': 'app',
            'meeting.wecom.app_base_url': 'https://h5.example',
        })),
        patch(
            'module_wecom.message_service.WeComMessageService.send_overdue_reminder_to_user',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'm1'}),
        ) as send,
    ):
        res = await run_remind_overdue_actions(data_session, today=date(2026, 12, 22))
    assert res['overdue'] == 1
    assert res['sent'] == 1
    assert send.await_count == 1
    assert send.await_args.kwargs['todos_url'] == 'https://h5.example/m/todos'

    reminders = (await data_session.execute(MtActionReminder.__table__.select())).all()
    assert len(reminders) == 1
    assert reminders[0].channel == 'wecom_app'
    assert reminders[0].remind_status == '1'


@pytest.mark.asyncio
async def test_overdue_action_app_mode_skips_webhook_only_private(data_session):
    meeting = MtMeeting(title='周会', status='2', host_user_name='主持人')
    data_session.add(meeting)
    await data_session.flush()
    data_session.add(
        MtActionItem(
            meeting_id=meeting.meeting_id,
            task_title='逾期待办',
            assignee_name='张三',
            wecom_userid='zhangsan',
            due_date=date(2026, 12, 20),
            status='0',
        )
    )
    await data_session.commit()

    with (
        patch('module_push.channel.load_push_settings', new=AsyncMock(return_value={
            'feishu_enabled': '0', 'wecom_enabled': '1', 'wecom_webhook_url': '', 'wecom_secret': '',
        })),
        patch('module_wecom.config.get_wecom_config', new=AsyncMock(return_value={
            'meeting.push.wecom.delivery_mode': 'app',
        })),
        patch(
            'module_push.wecom_channel.WeComChannel.push_text',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'g1'}),
        ) as webhook_push,
        patch(
            'module_wecom.message_service.WeComMessageService.send_overdue_reminder_to_user',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'm1'}),
        ) as send_app,
    ):
        res = await run_remind_overdue_actions(data_session, today=date(2026, 12, 22))
    assert res == {'overdue': 1, 'sent': 1, 'failed': 0}
    assert webhook_push.await_count == 0
    assert send_app.await_count == 1
    reminders = (await data_session.execute(MtActionReminder.__table__.select())).all()
    assert [row.channel for row in reminders] == ['wecom_app']


@pytest.mark.asyncio
async def test_overdue_action_both_mode_sends_webhook_and_app(data_session):
    meeting = MtMeeting(title='周会', status='2', host_user_name='主持人')
    data_session.add(meeting)
    await data_session.flush()
    data_session.add(
        MtActionItem(
            meeting_id=meeting.meeting_id,
            task_title='逾期待办',
            assignee_name='张三',
            wecom_userid='zhangsan',
            due_date=date(2026, 12, 20),
            status='0',
        )
    )
    await data_session.commit()

    with (
        patch('module_push.channel.load_push_settings', new=AsyncMock(return_value={
            'feishu_enabled': '0', 'wecom_enabled': '1', 'wecom_webhook_url': '', 'wecom_secret': '',
        })),
        patch('module_wecom.config.get_wecom_config', new=AsyncMock(return_value={
            'meeting.push.wecom.delivery_mode': 'both',
            'meeting.wecom.app_base_url': 'https://h5.example',
        })),
        patch(
            'module_push.wecom_channel.WeComChannel.push_text',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'g1'}),
        ) as webhook_push,
        patch(
            'module_wecom.message_service.WeComMessageService.send_overdue_reminder_to_user',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'm1'}),
        ) as send_app,
    ):
        res = await run_remind_overdue_actions(data_session, today=date(2026, 12, 22))
    assert res == {'overdue': 1, 'sent': 2, 'failed': 0}
    assert webhook_push.await_count == 1
    assert send_app.await_count == 1
    reminders = (await data_session.execute(MtActionReminder.__table__.select())).all()
    assert {row.channel for row in reminders} == {'wecom', 'wecom_app'}


@pytest.mark.asyncio
async def test_overdue_action_app_falls_back_to_host_binding(data_session):
    from module_meeting.entity.do.meeting_do import MtWeComUserBind

    meeting = MtMeeting(title='周会', status='2', host_user_id=9001, host_user_name='主持人')
    data_session.add(meeting)
    await data_session.flush()
    data_session.add(
        MtWeComUserBind(user_id=9001, corp_id='ww_demo', wecom_userid='host_user', wecom_name='主持人')
    )
    action = MtActionItem(
        meeting_id=meeting.meeting_id,
        task_title='无人认领待办',
        assignee_name='',
        due_date=date(2026, 12, 20),
        status='0',
    )
    data_session.add(action)
    await data_session.commit()

    with (
        patch('module_push.channel.load_push_settings', new=AsyncMock(return_value={
            'feishu_enabled': '0', 'wecom_enabled': '0', 'wecom_webhook_url': '', 'wecom_secret': '',
        })),
        patch('module_wecom.config.get_wecom_config', new=AsyncMock(return_value={
            'meeting.push.wecom.delivery_mode': 'app',
        })),
        patch(
            'module_wecom.message_service.WeComMessageService.send_overdue_reminder_to_user',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'msgId': 'm1'}),
        ) as send_app,
    ):
        res = await run_remind_overdue_actions(data_session, today=date(2026, 12, 22))
    assert res == {'overdue': 1, 'sent': 1, 'failed': 0}
    assert send_app.await_args.kwargs['userid'] == 'host_user'
