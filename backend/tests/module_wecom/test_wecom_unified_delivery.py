"""企微统一投递方式（webhook/app/both）在纪要推送与一键分发中的合并行为测试。"""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from module_admin.entity.do.config_do import SysConfig
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtActionItem, MtMeeting, MtMinutes
from module_meeting.entity.vo.meeting_vo import PushFeishuRequestModel
from module_meeting.service.minutes_service import MinutesService

_BUNDLE_OK = {
    'mode': 'mock',
    'feishuDocToken': 'doc_token_1',
    'feishuDocUrl': 'https://feishu.example/doc_token_1',
    'feishuMsgId': 'msg_1',
    'pushStatus': '1',
    'syncedActionCount': 0,
}


async def _set_config(session, key: str, value: str) -> None:
    session.add(SysConfig(config_name=key, config_key=key, config_value=value, config_type='N'))
    await session.commit()


async def _seed(session):
    meeting = MtMeeting(title='项目周会', status='3', host_user_name='主持人')
    session.add(meeting)
    await session.flush()
    minutes = MtMinutes(
        meeting_id=meeting.meeting_id,
        version=1,
        summary_md='# 纪要\n结论：按计划推进',
        push_status='0',
    )
    session.add(minutes)
    await session.flush()
    await MeetingDao.replace_attendees(
        session,
        meeting.meeting_id,
        [
            {'wecom_userid': 'zhangsan', 'display_name': '张三', 'role': 'host'},
            {'wecom_userid': 'lisi', 'display_name': '李四', 'role': 'attendee'},
        ],
    )
    action = MtActionItem(
        meeting_id=meeting.meeting_id,
        minutes_id=minutes.minutes_id,
        task_title='完成方案评审',
        assignee_name='张三',
        wecom_userid='zhangsan',
        due_date=date(2026, 12, 25),
        status='0',
    )
    session.add(action)
    await session.commit()
    return meeting, minutes, action


@pytest.mark.asyncio
async def test_push_minutes_delivery_mode_webhook_only(data_session):
    _, minutes, _ = await _seed(data_session)
    await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
    await _set_config(data_session, 'meeting.push.wecom.delivery_mode', 'webhook')

    with (
        patch(
            'module_feishu.feishu_service.FeishuService.push_minutes_bundle',
            new=AsyncMock(return_value=dict(_BUNDLE_OK)),
        ),
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as webhook_card,
        patch(
            'module_wecom.message_service.WeComMessageService.send_minutes_card_to_users',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'sent': 2}),
        ) as app_minutes,
        patch(
            'module_wecom.message_service.WeComMessageService.send_action_interactive_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as app_action,
    ):
        res = await MinutesService.push_minutes_to_feishu_services(
            data_session, minutes.minutes_id, PushFeishuRequestModel()
        )

    assert webhook_card.await_count == 1
    assert app_minutes.await_count == 0
    assert app_action.await_count == 0
    assert res['channelResults']['wecom']['ok'] is True


@pytest.mark.asyncio
async def test_push_minutes_delivery_mode_app_only_and_history_links(data_session):
    _, minutes, action = await _seed(data_session)
    await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
    await _set_config(data_session, 'meeting.push.wecom.delivery_mode', 'app')
    await _set_config(data_session, 'meeting.wecom.app_base_url', 'https://h5.example')

    with (
        patch(
            'module_feishu.feishu_service.FeishuService.push_minutes_bundle',
            new=AsyncMock(return_value=dict(_BUNDLE_OK)),
        ),
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as webhook_card,
        patch(
            'module_wecom.message_service.WeComMessageService.send_minutes_card_to_users',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'sent': 2}),
        ) as app_minutes,
        patch(
            'module_wecom.message_service.WeComMessageService.send_action_interactive_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'sent': 1}),
        ) as app_action,
    ):
        res = await MinutesService.push_minutes_to_feishu_services(
            data_session, minutes.minutes_id, PushFeishuRequestModel()
        )

    assert webhook_card.await_count == 0
    assert app_minutes.await_count == 1
    assert app_minutes.await_args.kwargs['minutes_url'] == (
        f'https://h5.example/m/minutes/{minutes.minutes_id}'
    )
    assert app_action.await_count == 1
    assert app_action.await_args.kwargs['url'] == 'https://h5.example/m/todos'
    assert app_action.await_args.kwargs['task_id'] == f'action_{action.action_id}'

    wecom_receipt = res['channelResults']['wecom']
    assert wecom_receipt['deliveryMode'] == 'app'
    assert wecom_receipt['webhook'] is None
    assert wecom_receipt['app']['ok'] is True
    assert wecom_receipt['sentMinutesCount'] == 2
    assert wecom_receipt['sentActionCardCount'] == 1
    assert wecom_receipt['ok'] is True

    await data_session.refresh(action)
    assert action.wecom_card_task_id == f'action_{action.action_id}'
    await data_session.refresh(minutes)
    assert minutes.wecom_push_status == '1'


@pytest.mark.asyncio
async def test_push_minutes_delivery_mode_both_failure_isolation(data_session):
    _, minutes, _ = await _seed(data_session)
    await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
    await _set_config(data_session, 'meeting.push.wecom.delivery_mode', 'both')

    with (
        patch(
            'module_feishu.feishu_service.FeishuService.push_minutes_bundle',
            new=AsyncMock(return_value=dict(_BUNDLE_OK)),
        ),
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(side_effect=RuntimeError('webhook 超时')),
        ) as webhook_card,
        patch(
            'module_wecom.message_service.WeComMessageService.send_minutes_card_to_users',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'sent': 2}),
        ) as app_minutes,
        patch(
            'module_wecom.message_service.WeComMessageService.send_action_interactive_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as app_action,
    ):
        res = await MinutesService.push_minutes_to_feishu_services(
            data_session, minutes.minutes_id, PushFeishuRequestModel()
        )

    assert webhook_card.await_count == 1
    assert app_minutes.await_count == 1
    assert app_action.await_count == 1
    receipt = res['channelResults']['wecom']
    assert receipt['deliveryMode'] == 'both'
    assert receipt['webhook']['ok'] is False
    assert receipt['app']['ok'] is True
    assert receipt['sentMinutesCount'] == 2
    assert receipt['ok'] is True


@pytest.mark.asyncio
async def test_dispatch_wecom_respects_configured_both_mode(data_session):
    _, minutes, action = await _seed(data_session)
    await _set_config(data_session, 'meeting.push.wecom.delivery_mode', 'both')
    await _set_config(data_session, 'meeting.wecom.app_base_url', 'https://h5.example')

    with (
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as webhook_card,
        patch(
            'module_wecom.message_service.WeComMessageService.send_minutes_card_to_users',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock', 'sent': 2}),
        ) as app_minutes,
        patch(
            'module_wecom.message_service.WeComMessageService.send_action_interactive_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as app_action,
    ):
        res = await MinutesService.dispatch_wecom_services(data_session, minutes.minutes_id)

    assert res['deliveryMode'] == 'both'
    assert res['ok'] is True
    assert res['pushStatus'] == '1'
    assert webhook_card.await_count == 1
    assert app_minutes.await_count == 1
    assert app_action.await_count == 1
    await data_session.refresh(minutes)
    assert minutes.wecom_push_status == '1'
    assert 'deliveryMode=both' in (minutes.wecom_push_message or '')
    await data_session.refresh(action)
    assert action.wecom_card_task_id == f'action_{action.action_id}'
