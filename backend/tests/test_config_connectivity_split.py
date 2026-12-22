"""大模型 / 语音 / 飞书 / 企业微信独立连通性测试单元测试。"""

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from module_ai.providers.base import AIConfigBundle
from module_ai.providers.factory import AIProviderFactory
from module_meeting.entity.vo.meeting_vo import MeetingAIConfigModel
from module_meeting.service.config_service import MeetingConfigService
from module_wecom.controller.wecom_controller import test_wecom_app as wecom_test_handler


def _fake_db() -> MagicMock:
    return MagicMock()


@pytest.mark.asyncio
async def test_llm_connectivity_independent_and_masked_key_fallback():
    cfg = AIConfigBundle(mode='cloud', effective_mode='cloud', llm_api_key='sk-real-secret')
    fake_llm = MagicMock()
    fake_llm.chat_json = AsyncMock(return_value={'status': 'ok'})

    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch.object(AIProviderFactory, 'get_llm', MagicMock(return_value=fake_llm)) as mock_get_llm,
        patch.object(AIProviderFactory, '_probe_feishu', AsyncMock()) as mock_probe_feishu,
    ):
        result = await AIProviderFactory.test_llm_connectivity(
            _fake_db(),
            overrides={
                'llm_api_key': 'sk-******cret',
                'llm_fast_model': 'qwen-flash',
                'feishu_app_id': 'cli_should_not_probe',
            },
        )

    assert result['ok'] is True
    assert result['llmOk'] is True
    assert result['effectiveMode'] == 'cloud'
    assert result['model'] == 'qwen-flash'
    assert result['latencyMs'] >= 0
    assert '连通正常' in result['message']
    used_cfg = mock_get_llm.call_args.args[0]
    assert used_cfg.llm_api_key == 'sk-real-secret'
    assert used_cfg.llm_fast_model == 'qwen-flash'
    assert mock_probe_feishu.await_count == 0


@pytest.mark.asyncio
async def test_speech_connectivity_independent():
    cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        llm_api_key='sk-real-secret',
        llm_base_url='https://dashscope.aliyuncs.com/compatible-mode/v1',
        asr_provider='aliyun_paraformer',
        asr_model='paraformer-realtime-v2',
    )
    mock_probe = AsyncMock(return_value=(True, 27, '云端语音服务连通正常'))
    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch('module_ai.providers.factory.probe_realtime_asr', mock_probe),
    ):
        result = await AIProviderFactory.test_asr_connectivity(
            _fake_db(),
            overrides={
                'llm_api_key': '',
                'asr_provider': 'aliyun_realtime',
                'asr_model': 'qwen-audio-3.0-realtime-plus',
            },
        )

    assert result['ok'] is True
    assert result['asrOk'] is True
    assert result['asrLatencyMs'] == 27
    assert result['latencyMs'] == 27
    assert result['asrMessage'] == '云端语音服务连通正常'
    mock_probe.assert_awaited_once_with(
        'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'qwen-audio-3.0-realtime-plus',
        'sk-real-secret',
        timeout=4.0,
    )


@pytest.mark.asyncio
async def test_feishu_webhook_connectivity_uses_live_url_and_fallback_secret():
    cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        llm_api_key='sk-real-secret',
        feishu_mode='webhook',
        feishu_webhook_url='https://open.feishu.cn/open-apis/bot/v2/hook/saved',
        feishu_webhook_secret='saved-sign-secret',
    )
    live_url = 'https://open.feishu.cn/open-apis/bot/v2/hook/live-hook'
    mock_send = AsyncMock(return_value={'ok': True, 'latencyMs': 18, 'message': '测试卡片已发送到飞书群'})

    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch('module_feishu.feishu_service.FeishuService.send_webhook_test_card', mock_send),
        patch.object(AIProviderFactory, 'get_llm', MagicMock()) as mock_get_llm,
    ):
        result = await AIProviderFactory.test_feishu_connectivity(
            _fake_db(),
            overrides={
                'feishu_mode': 'webhook',
                'feishu_webhook_url': live_url,
                'feishu_webhook_secret': 'abc******xyz',
                'llm_base_url': 'https://should-not-be-probed.example/v1',
            },
        )

    assert result['ok'] is True
    assert result['mode'] == 'webhook'
    assert result['latencyMs'] == 18
    assert '测试卡片' in result['message']
    mock_send.assert_awaited_once_with(live_url, 'saved-sign-secret')
    assert mock_get_llm.call_count == 0


@pytest.mark.asyncio
async def test_feishu_real_connectivity_uses_live_credentials():
    cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        llm_api_key='sk-real-secret',
        feishu_mode='real',
        feishu_app_id='cli_saved',
        feishu_app_secret='saved-app-secret',
    )
    captured: dict[str, Any] = {}

    async def _fake_probe(probe_cfg: AIConfigBundle) -> dict[str, Any]:
        captured['app_id'] = probe_cfg.feishu_app_id
        captured['app_secret'] = probe_cfg.feishu_app_secret
        return {
            'feishuMode': 'real',
            'feishuOk': True,
            'feishuLatencyMs': 14,
            'feishuMessage': '飞书开放平台凭证鉴权成功',
        }

    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch.object(AIProviderFactory, '_probe_feishu', AsyncMock(side_effect=_fake_probe)),
    ):
        result = await AIProviderFactory.test_feishu_connectivity(
            _fake_db(),
            overrides={
                'feishu_mode': 'real',
                'feishu_app_id': 'cli_live',
                'feishu_app_secret': 'sec******cret',
            },
        )

    assert result['ok'] is True
    assert result['mode'] == 'real'
    assert result['latencyMs'] == 14
    assert captured == {'app_id': 'cli_live', 'app_secret': 'saved-app-secret'}


@pytest.mark.asyncio
async def test_feishu_mock_returns_clear_demo_message():
    cfg = AIConfigBundle(mode='auto', effective_mode='mock', feishu_mode='mock')
    with patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)):
        result = await AIProviderFactory.test_feishu_connectivity(_fake_db())

    assert result['ok'] is True
    assert result['mode'] == 'mock'
    assert result['latencyMs'] == 0
    assert '演示' in result['message'] or 'Mock' in result['message']


def test_build_test_overrides_drops_masked_secrets_and_keeps_explicit_fields():
    model = MeetingAIConfigModel(
        llmApiKey='sk-******abcd',
        llmBaseUrl='https://api.example.com/v1',
        feishuWebhookSecret='sign******cret',
    )
    overrides = MeetingConfigService._build_test_overrides(model)
    assert overrides == {'llm_base_url': 'https://api.example.com/v1'}


@pytest.mark.asyncio
async def test_wecom_webhook_requires_url_and_returns_latency():
    with patch.object(MeetingConfigService, '_fetch_meeting_configs', AsyncMock(return_value={})):
        missing = await MeetingConfigService.test_wecom_webhook_services(_fake_db())
    assert missing['ok'] is False
    assert missing['latencyMs'] == 0
    assert 'Webhook' in missing['message']

    async def _fake_test_connection(self, db):
        _ = self, db
        return {'ok': True, 'mode': 'real', 'msgId': 'm1', 'channel': 'wecom', 'message': '企微群机器人测试消息已发送'}

    with (
        patch.object(MeetingConfigService, '_fetch_meeting_configs', AsyncMock(return_value={})),
        patch('module_push.wecom_channel.WeComChannel.test_connection', _fake_test_connection),
    ):
        result = await MeetingConfigService.test_wecom_webhook_services(
            _fake_db(),
            webhook_url='https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc',
            webhook_secret='secret',
        )

    assert result['ok'] is True
    assert result['latencyMs'] >= 0
    assert result['message'] == '企微群机器人测试消息已发送'


@pytest.mark.asyncio
async def test_wecom_app_accepts_live_payload_and_falls_back_saved_secret():
    saved = {
        'meeting.wecom.mode': 'real',
        'meeting.wecom.corp_id': 'ww_saved',
        'meeting.wecom.agent_id': '1000002',
        'meeting.wecom.secret': 'saved-secret',
        'meeting.wecom.callback_token': '',
        'meeting.wecom.callback_aes_key': '',
        'meeting.wecom.app_base_url': '',
        'meeting.wecom.doc_export_enabled': '0',
        'meeting.push.wecom.delivery_mode': 'webhook',
        'meeting.remind.upcoming.enabled': '1',
        'meeting.remind.upcoming.lead_minutes': '10',
        'meeting.remind.overdue.enabled': '1',
    }
    fake_client = MagicMock()
    fake_client._cache_key = MagicMock(side_effect=lambda key: f'{key}:ww_live')
    fake_client._fetch_access_token = AsyncMock(return_value='fresh-token')
    fake_client._fetch_jsapi_ticket = AsyncMock(return_value='fresh-ticket')
    fake_client.get_access_token = AsyncMock(return_value='fresh-token')
    fake_client.get_jsapi_ticket = AsyncMock(return_value='fresh-ticket')
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)))

    with (
        patch('module_wecom.controller.wecom_controller.get_wecom_config', AsyncMock(return_value=saved)),
        patch('module_wecom.controller.wecom_controller.WeComClient', MagicMock(return_value=fake_client)) as mock_cls,
    ):
        response = await wecom_test_handler(
            request,
            _fake_db(),
            payload={
                'corpId': 'ww_live',
                'agentId': '',
                'secret': 'new******cret',
            },
        )

    body = json.loads(response.body)
    assert body['data']['ok'] is True
    assert body['data']['mode'] == 'real'
    assert body['data']['latencyMs'] >= 0
    assert '连通正常' in body['data']['message']
    merged_config = mock_cls.call_args.args[0]
    assert merged_config['meeting.wecom.corp_id'] == 'ww_live'
    assert merged_config['meeting.wecom.agent_id'] == '1000002'
    assert merged_config['meeting.wecom.secret'] == 'saved-secret'
    assert mock_cls.call_args.kwargs['redis'] is None
    fake_client.get_access_token.assert_awaited_once()
    fake_client.get_jsapi_ticket.assert_awaited_once()


@pytest.mark.asyncio
async def test_wecom_app_without_payload_keeps_cached_client_path():
    saved = {
        'meeting.wecom.mode': 'real',
        'meeting.wecom.corp_id': 'ww_saved',
        'meeting.wecom.agent_id': '1000002',
        'meeting.wecom.secret': 'saved-secret',
        'meeting.wecom.callback_token': '',
        'meeting.wecom.callback_aes_key': '',
        'meeting.wecom.app_base_url': '',
        'meeting.wecom.doc_export_enabled': '0',
        'meeting.push.wecom.delivery_mode': 'webhook',
        'meeting.remind.upcoming.enabled': '1',
        'meeting.remind.upcoming.lead_minutes': '10',
        'meeting.remind.overdue.enabled': '1',
    }
    fake_client = MagicMock()
    fake_client._cache_key = MagicMock(side_effect=lambda key: f'{key}:ww_saved')
    fake_client.get_access_token = AsyncMock(return_value='cached-token')
    fake_client.get_jsapi_ticket = AsyncMock(return_value='cached-ticket')
    fake_client._fetch_access_token = AsyncMock(return_value='fresh-token')
    fake_client._fetch_jsapi_ticket = AsyncMock(return_value='fresh-ticket')
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)))

    with (
        patch('module_wecom.controller.wecom_controller.get_wecom_config', AsyncMock(return_value=saved)),
        patch('module_wecom.controller.wecom_controller.WeComClient', MagicMock(return_value=fake_client)),
    ):
        response = await wecom_test_handler(request, _fake_db())

    body = json.loads(response.body)
    assert body['data']['ok'] is True
    fake_client.get_access_token.assert_awaited_once()
    fake_client.get_jsapi_ticket.assert_awaited_once()
    fake_client._fetch_access_token.assert_not_awaited()
    fake_client._fetch_jsapi_ticket.assert_not_awaited()

