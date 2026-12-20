"""纪要推送：按开关多通道下发、内容等价、失败隔离。"""

from unittest.mock import AsyncMock, patch

import pytest

from module_admin.entity.do.config_do import SysConfig
from module_meeting.entity.do.meeting_do import MtMeeting, MtMinutes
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


async def _seed(session):
    meeting = MtMeeting(title='部门周会', status='2')
    session.add(meeting)
    await session.flush()
    minutes = MtMinutes(
        meeting_id=meeting.meeting_id,
        version=1,
        summary_md='## 纪要摘要\n- 结论一\n- 结论二',
        push_status='1',
    )
    session.add(minutes)
    await session.commit()
    return minutes


async def _set_config(session, key: str, value: str):
    session.add(SysConfig(config_key=key, config_value=value))
    await session.commit()


@pytest.mark.asyncio
async def test_minutes_push_both_enabled_channels(data_session):
    minutes = await _seed(data_session)
    with (
        patch(
            'module_feishu.feishu_service.FeishuService.push_minutes_bundle',
            new=AsyncMock(return_value=dict(_BUNDLE_OK)),
        ) as bundle,
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as card,
    ):
        await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
        res = await MinutesService.push_minutes_to_feishu_services(
            data_session, minutes.minutes_id, PushFeishuRequestModel()
        )
    assert bundle.await_count == 1
    assert card.await_count == 1
    assert card.await_args.kwargs['title'] == '会议纪要：部门周会（v1）'
    assert '结论一' in card.await_args.kwargs['markdown']
    assert res['channelResults']['wecom']['ok'] is True


@pytest.mark.asyncio
async def test_minutes_push_wecom_failure_does_not_break_feishu(data_session):
    minutes = await _seed(data_session)
    with (
        patch(
            'module_feishu.feishu_service.FeishuService.push_minutes_bundle',
            new=AsyncMock(return_value=dict(_BUNDLE_OK)),
        ) as bundle,
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(side_effect=RuntimeError('webhook 超时')),
        ),
    ):
        await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
        res = await MinutesService.push_minutes_to_feishu_services(
            data_session, minutes.minutes_id, PushFeishuRequestModel()
        )
    assert bundle.await_count == 1
    assert res['pushStatus'] == '1'
    assert res['channelResults']['wecom']['ok'] is False


@pytest.mark.asyncio
async def test_minutes_push_feishu_disabled_skips_bundle(data_session):
    minutes = await _seed(data_session)
    with (
        patch(
            'module_feishu.feishu_service.FeishuService.push_minutes_bundle',
            new=AsyncMock(return_value=dict(_BUNDLE_OK)),
        ) as bundle,
        patch(
            'module_push.wecom_channel.WeComChannel.push_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'mock'}),
        ) as card,
    ):
        await _set_config(data_session, 'meeting.push.feishu.enabled', '0')
        await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
        res = await MinutesService.push_minutes_to_feishu_services(
            data_session, minutes.minutes_id, PushFeishuRequestModel()
        )
    assert bundle.await_count == 0
    assert card.await_count == 1
    assert res['mode'] == 'disabled'
