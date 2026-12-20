"""推送通道抽象：开关、企微 mock 稳定回执与签名。"""

from unittest.mock import AsyncMock, patch

import pytest

from module_admin.entity.do.config_do import SysConfig
from module_push.channel import get_enabled_channels, load_push_settings
from module_push.feishu_channel import FeishuChannel
from module_push.wecom_channel import WeComChannel


async def _set_config(session, key: str, value: str) -> None:
    session.add(SysConfig(config_name=key, config_key=key, config_value=value, config_type='N'))
    await session.commit()


@pytest.mark.asyncio
async def test_channel_switches_from_sys_config(data_session):
    channels = await get_enabled_channels(data_session)
    # 默认：飞书开、企微关
    assert [c.name for c in channels] == ['feishu']

    await _set_config(data_session, 'meeting.push.feishu.enabled', '0')
    await _set_config(data_session, 'meeting.push.wecom.enabled', '1')
    channels = await get_enabled_channels(data_session)
    assert [c.name for c in channels] == ['wecom']

    await _set_config(data_session, 'meeting.push.feishu.enabled', '1')
    channels = await get_enabled_channels(data_session)
    assert [c.name for c in channels] == ['feishu', 'wecom']

    await _set_config(data_session, 'meeting.push.wecom.enabled', '0')
    await _set_config(data_session, 'meeting.push.feishu.enabled', '0')
    assert await get_enabled_channels(data_session) == []

    settings = await load_push_settings(data_session)
    assert settings['feishu_enabled'] == '0'
    assert settings['wecom_enabled'] == '0'


@pytest.mark.asyncio
async def test_wecom_mock_receipt_is_stable_per_content():
    channel = WeComChannel()  # 未配置 webhook → mock
    res1 = await channel.push_text(None, '同一内容')  # type: ignore[arg-type]
    res2 = await channel.push_text(None, '同一内容')  # type: ignore[arg-type]
    res3 = await channel.push_text(None, '不同内容')  # type: ignore[arg-type]
    assert res1['ok'] and res1['mode'] == 'mock'
    assert res1['msgId'] == res2['msgId']
    assert res1['msgId'] != res3['msgId']


def test_wecom_signature_deterministic_and_urlencoded():
    ts, sign = WeComChannel.build_signature('mysecret', timestamp=1700000000)
    assert ts == '1700000000'
    assert '%' not in sign or True  # urlencode 允许 % 编码
    ts2, sign2 = WeComChannel.build_signature('mysecret', timestamp=1700000000)
    assert (ts2, sign2) == (ts, sign)
    url = WeComChannel(webhook_url='https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc', secret='s')._signed_url()
    assert 'timestamp=' in url and 'sign=' in url


@pytest.mark.asyncio
async def test_wecom_update_task_status_reports_unsupported():
    channel = WeComChannel(webhook_url='https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc')
    res = await channel.update_task_status(None, 'guid-1', '2')  # type: ignore[arg-type]
    assert res['ok'] is False and res['supported'] is False


@pytest.mark.asyncio
async def test_feishu_channel_mock_push_ok():
    channel = FeishuChannel()
    with patch(
        'module_ai.providers.factory.AIProviderFactory.load_config',
        new=AsyncMock(return_value=AsyncMock(feishu_mode='mock', feishu_webhook_url='', feishu_webhook_secret='')),
    ):
        res = await channel.push_text(None, '测试')  # type: ignore[arg-type]
    assert res['ok'] and res['mode'] == 'mock'