"""飞书扫码一键绑定后端全链路单元测试。"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from module_feishu.feishu_service import FeishuService, _QR_SESSION_MEMORY_FALLBACK
from module_meeting.service.config_service import MeetingConfigService


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


@pytest.mark.asyncio
async def test_feishu_qr_bind_start_and_poll_lifecycle():
    _QR_SESSION_MEMORY_FALLBACK.clear()

    post_responses = [
        # 1. init
        _FakeResponse(200, {'supported_auth_methods': ['client_secret']}),
        # 2. begin
        _FakeResponse(
            200,
            {
                'device_code': 'secret_device_code_123',
                'user_code': 'ABCD-EFGH',
                'verification_uri_complete': 'https://open.feishu.cn/page/launcher?user_code=ABCD-EFGH',
                'expires_in': 600,
                'interval': 5,
            },
        ),
        # 3. poll -> pending
        _FakeResponse(400, {'error': 'authorization_pending'}),
        # 4. poll -> slow_down
        _FakeResponse(400, {'error': 'slow_down'}),
        # 5. poll -> completed
        _FakeResponse(
            200,
            {
                'client_id': 'cli_new_scanned_app',
                'client_secret': 'sec_new_scanned_secret',
                'user_info': {'open_id': 'ou_demo_user', 'tenant_brand': 'feishu'},
            },
        ),
    ]

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_client.post = AsyncMock(side_effect=post_responses)

    with patch('module_feishu.feishu_service.httpx.AsyncClient', return_value=mock_client):
        started = await FeishuService.start_qr_bind_session(
            redis=None,
            operator_user_id=101,
            brand='feishu',
        )
        assert started['sessionId']
        assert started['userCode'] == 'ABCD-EFGH'
        assert 'ABCD-EFGH' in started['verificationUri']
        assert 'device_code' not in started

        # 跨用户查询应被拒绝
        with pytest.raises(PermissionError):
            await FeishuService.poll_qr_bind_session(
                redis=None,
                session_id=started['sessionId'],
                operator_user_id=999,
            )

        # 等待中
        r_pending = await FeishuService.poll_qr_bind_session(
            redis=None,
            session_id=started['sessionId'],
            operator_user_id=101,
        )
        assert r_pending['status'] == 'pending'
        assert r_pending['interval'] == 5

        # slow_down 自动延长轮询间隔
        r_slow = await FeishuService.poll_qr_bind_session(
            redis=None,
            session_id=started['sessionId'],
            operator_user_id=101,
        )
        assert r_slow['status'] == 'pending'
        assert r_slow['interval'] == 8

        # 授权成功，拿到凭证并一次性销毁会话
        r_done = await FeishuService.poll_qr_bind_session(
            redis=None,
            session_id=started['sessionId'],
            operator_user_id=101,
        )
        assert r_done['status'] == 'completed'
        assert r_done['client_id'] == 'cli_new_scanned_app'
        assert r_done['client_secret'] == 'sec_new_scanned_secret'
        assert r_done['open_id'] == 'ou_demo_user'

        # 再次使用同一个 sessionId 应已失效
        r_replay = await FeishuService.poll_qr_bind_session(
            redis=None,
            session_id=started['sessionId'],
            operator_user_id=101,
        )
        assert r_replay['status'] == 'expired'


@pytest.mark.asyncio
async def test_poll_service_auto_saves_credentials_and_loads_chats():
    fake_db = MagicMock()
    poll_payload = {
        'status': 'completed',
        'message': '飞书扫码授权成功',
        'interval': 5,
        'client_id': 'cli_auto_saved',
        'client_secret': 'sec_auto_saved',
        'open_id': 'ou_123',
        'tenant_brand': 'feishu',
    }
    mock_upsert = AsyncMock()
    mock_bot_info = AsyncMock(
        return_value={'botName': '小美智能会议机器人', 'botAvatar': 'https://example.com/bot.png', 'botOpenId': 'ou_bot'}
    )
    mock_load_cfg = AsyncMock(return_value=MagicMock())
    mock_probe = AsyncMock(return_value={'feishuOk': True, 'feishuMessage': '飞书开放平台凭证鉴权成功'})
    mock_list_chats = AsyncMock(return_value=[{'chatId': 'oc_real_1', 'name': '核心研发群', 'memberCount': 12}])

    with (
        patch.object(FeishuService, 'poll_qr_bind_session', AsyncMock(return_value=poll_payload)),
        patch.object(FeishuService, 'fetch_bot_info', mock_bot_info),
        patch.object(MeetingConfigService, '_upsert_config_values', mock_upsert),
        patch('module_ai.providers.factory.AIProviderFactory.load_config', mock_load_cfg),
        patch('module_ai.providers.factory.AIProviderFactory._probe_feishu', mock_probe),
        patch.object(FeishuService, 'list_chats', mock_list_chats),
    ):
        result = await MeetingConfigService.poll_feishu_qr_bind_services(
            fake_db,
            redis=None,
            session_id='sid_ok',
            operator_user_id=1,
            operator_name='admin',
        )

    assert result['status'] == 'completed'
    assert result['appId'] == 'cli_auto_saved'
    assert result['botName'] == '小美智能会议机器人'
    assert result['botAvatar'] == 'https://example.com/bot.png'
    assert result['feishuOk'] is True
    assert len(result['chats']) == 1
    mock_upsert.assert_awaited_once()
    written_updates = mock_upsert.call_args.kwargs['updates']
    assert written_updates['meeting.feishu.mode'][0] == 'real'
    assert written_updates['meeting.feishu.app_id'][0] == 'cli_auto_saved'
    assert written_updates['meeting.feishu.app_secret'][0] == 'sec_auto_saved'
    assert written_updates['meeting.feishu.bot_name'][0] == '小美智能会议机器人'


def test_feishu_webhook_signature_and_url_validation():
    assert FeishuService.is_valid_webhook_url('https://open.feishu.cn/open-apis/bot/v2/hook/abc-123')
    assert FeishuService.is_valid_webhook_url('https://open.larksuite.com/open-apis/bot/v2/hook/abc-123')
    assert not FeishuService.is_valid_webhook_url('https://evil.example.com/hook/123')

    ts, sign = FeishuService.build_webhook_signature('demo_secret', timestamp='1700000000')
    assert ts == '1700000000'
    assert len(sign) == 44  # base64 of 32-byte SHA-256 digest


@pytest.mark.asyncio
async def test_feishu_webhook_push_minutes_and_test_card():
    captured_payloads: list[dict[str, Any]] = []

    async def _fake_post(url: str, headers: dict[str, str] | None = None, json: dict[str, Any] | None = None):
        captured_payloads.append({'url': url, 'json': json})
        return _FakeResponse(200, {'code': 0, 'msg': 'success'})

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_client.post = AsyncMock(side_effect=_fake_post)

    hook_url = 'https://open.feishu.cn/open-apis/bot/v2/hook/test-token-001'
    with patch('module_feishu.feishu_service.httpx.AsyncClient', return_value=mock_client):
        test_res = await FeishuService.send_webhook_test_card(hook_url, 'my_sign_secret')
        assert test_res['ok'] is True
        assert 'sign' in captured_payloads[0]['json']
        assert 'timestamp' in captured_payloads[0]['json']

        with patch.object(
            FeishuService,
            '_resolve_mode_and_creds',
            AsyncMock(return_value=('webhook', '', '', '', hook_url, 'my_sign_secret')),
        ):
            bundle_res = await FeishuService.push_minutes_bundle(
                MagicMock(),
                meeting_id=88,
                meeting_title='Q2 产品评审会',
                version=2,
                minutes_md='会议决定本周五发布。',
                structured_json={'decisions': ['本周五正式上线'], 'open_questions': ['压测报告待补']},
                action_items=[
                    {'action_id': 1, 'task_title': '补齐压测报告', 'assignee_name': '张三', 'priority': '1', 'due_date': '2026-12-20'}
                ],
                feishu_chat_id='webhook_default',
            )
            assert bundle_res['mode'] == 'webhook'
            assert bundle_res['synced_action_count'] == 1
            card_json = captured_payloads[1]['json']['card']
            assert 'Q2 产品评审会' in card_json['header']['title']['content']
            assert any('行动待办清单' in str(el) for el in card_json['elements'])

