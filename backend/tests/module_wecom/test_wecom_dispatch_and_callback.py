"""企微纪要分发、交互卡片与回调状态回写测试。"""

from datetime import date

import pytest

from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtActionItem, MtMeeting, MtMinutes
from module_meeting.service.minutes_service import MinutesService
from module_wecom.message_service import WeComMessageService


async def _seed_minutes_with_attendees_and_actions(session):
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
    unassigned = MtActionItem(
        meeting_id=meeting.meeting_id,
        minutes_id=minutes.minutes_id,
        task_title='待认领事项',
        status='0',
    )
    session.add_all([action, unassigned])
    await session.commit()
    return meeting, minutes, action, unassigned


@pytest.mark.asyncio
async def test_message_service_requires_creds_and_sends_real(data_session):
    from unittest.mock import AsyncMock, MagicMock, patch

    from module_admin.entity.do.config_do import SysConfig
    from module_wecom.client import _MEM_CACHE

    _MEM_CACHE.clear()
    with pytest.raises(RuntimeError, match='CorpID'):
        await WeComMessageService.send_minutes_card_to_users(
            data_session, userids=['zhangsan'], meeting_title='周会', minutes_url='https://x/m/minutes/1'
        )

    data_session.add_all(
        [
            SysConfig(config_name='cid', config_key='meeting.wecom.corp_id', config_value='ww_real'),
            SysConfig(config_name='aid', config_key='meeting.wecom.agent_id', config_value='1000002'),
            SysConfig(config_name='sec', config_key='meeting.wecom.secret', config_value='sec_real'),
        ]
    )
    await data_session.commit()

    responses = [
        {'errcode': 0, 'access_token': 'tok_msg_1'},
        {'errcode': 0, 'msgid': 'real_msg_1'},
        {'errcode': 0, 'msgid': 'real_msg_2'},
    ]

    def _next(*_a, **_kw):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json = MagicMock(return_value=responses.pop(0))
        return resp

    http = MagicMock()
    http.__aenter__ = AsyncMock(return_value=http)
    http.__aexit__ = AsyncMock(return_value=None)
    http.get = AsyncMock(side_effect=_next)
    http.post = AsyncMock(side_effect=_next)

    with patch('httpx.AsyncClient', return_value=http):
        res = await WeComMessageService.send_minutes_card_to_users(
            data_session, userids=['zhangsan', 'lisi'], meeting_title='周会', minutes_url='https://x/m/minutes/1'
        )
        assert res['ok'] is True and res['mode'] == 'real' and res['sent'] == 2

        card = await WeComMessageService.send_action_interactive_card(
            data_session, userid='zhangsan', task_title='完成方案', task_id='action_1'
        )
        assert card['ok'] is True and card['mode'] == 'real'
        assert card['task_id'] == 'action_1'


@pytest.mark.asyncio
async def test_dispatch_wecom_full_receipt(data_session):
    from unittest.mock import AsyncMock, patch

    meeting, minutes, action, unassigned = await _seed_minutes_with_attendees_and_actions(data_session)
    with (
        patch(
            'module_wecom.message_service.WeComMessageService.send_minutes_card_to_users',
            new=AsyncMock(return_value={'ok': True, 'mode': 'real', 'sent': 2, 'msgId': 'm1'}),
        ),
        patch(
            'module_wecom.message_service.WeComMessageService.send_action_interactive_card',
            new=AsyncMock(return_value={'ok': True, 'mode': 'real', 'sent': 1, 'task_id': f'action_{action.action_id}'}),
        ),
    ):
        result = await MinutesService.dispatch_wecom_services(data_session, minutes.minutes_id)
    assert result['mode'] == 'real'
    assert result['attendeeCount'] == 2
    assert result['sentMinutesCount'] == 2
    assert result['sentActionCardCount'] == 1
    assert result['unassignedActionCount'] == 1
    assert result['pushStatus'] == '1'

    await data_session.refresh(minutes)
    assert minutes.wecom_push_status == '1'
    assert '纪要卡片2人' in minutes.wecom_push_message

    await data_session.refresh(action)
    assert action.wecom_card_task_id == f'action_{action.action_id}'


@pytest.mark.asyncio
async def test_card_callback_updates_action_status(data_session):
    meeting, minutes, action, unassigned = await _seed_minutes_with_attendees_and_actions(data_session)
    await MeetingDao.update_action_card_task_id(data_session, action.action_id, 'action_99')
    await data_session.commit()

    found = await MeetingDao.get_actions_by_card_task_id(data_session, 'action_99')
    assert found is not None and found.action_id == action.action_id

    await MeetingDao.update_action_status_by_card(data_session, action.action_id, '2')
    await data_session.commit()
    await data_session.refresh(action)
    assert action.status == '2'
    assert action.completed_time is not None


@pytest.mark.asyncio
async def test_update_action_card_real(data_session):
    from unittest.mock import AsyncMock, MagicMock, patch

    from module_admin.entity.do.config_do import SysConfig
    from module_wecom.client import _MEM_CACHE

    _MEM_CACHE.clear()
    data_session.add_all(
        [
            SysConfig(config_name='cid', config_key='meeting.wecom.corp_id', config_value='ww_real_u'),
            SysConfig(config_name='aid', config_key='meeting.wecom.agent_id', config_value='1000002'),
            SysConfig(config_name='sec', config_key='meeting.wecom.secret', config_value='sec_real_u'),
        ]
    )
    await data_session.commit()

    responses = [{'errcode': 0, 'access_token': 'tok_upd_1'}, {'errcode': 0}]

    def _next(*_a, **_kw):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json = MagicMock(return_value=responses.pop(0))
        return resp

    http = MagicMock()
    http.__aenter__ = AsyncMock(return_value=http)
    http.__aexit__ = AsyncMock(return_value=None)
    http.get = AsyncMock(side_effect=_next)
    http.post = AsyncMock(side_effect=_next)

    with patch('httpx.AsyncClient', return_value=http):
        res = await WeComMessageService.update_action_card(
            data_session, response_code='resp_1', status='2', task_title='任务'
        )
    assert res['ok'] is True and res['mode'] == 'real'


@pytest.mark.asyncio
async def test_callback_endpoint_encrypted_xml_and_plaintext_rejection(data_session):
    """验证真实企微加密 XML 回调（PascalCase 标签）与配置密钥后拒绝未签名明文伪造。"""
    import base64

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from common.aspect.db_session import get_db_session_provider
    from module_admin.entity.do.config_do import SysConfig
    from module_wecom.controller.wecom_controller import wecom_public_controller
    from module_wecom.crypto import _sha1, encrypt

    meeting, minutes, action, _ = await _seed_minutes_with_attendees_and_actions(data_session)
    await MeetingDao.update_action_card_task_id(data_session, action.action_id, 'action_xml_1')

    token = 'cb_token_secret'
    aes_key = base64.b64encode(b'12345678901234567890123456789012').decode('utf-8').rstrip('=')
    corp_id = 'ww_test_corp'
    data_session.add_all(
        [
            SysConfig(config_name='tok', config_key='meeting.wecom.callback_token', config_value=token),
            SysConfig(config_name='aes', config_key='meeting.wecom.callback_aes_key', config_value=aes_key),
            SysConfig(config_name='cid', config_key='meeting.wecom.corp_id', config_value=corp_id),
        ]
    )
    await data_session.commit()

    app = FastAPI()
    app.include_router(wecom_public_controller)
    app.dependency_overrides[get_db_session_provider(None)] = lambda: data_session

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        # 1. 配置回调密钥后，未加密明文伪造事件必须被拒绝（403）
        forged = await client.post(
            '/wecom/callback',
            json={'event': 'template_card_event', 'task_id': 'action_xml_1', 'event_key': 'complete_action'},
        )
        assert forged.status_code == 403

        # 2. 真实企微加密 XML 事件（含 PascalCase Event/EventKey/TaskId/ResponseCode，且 EventKey 无冒号）
        inner_xml = (
            '<xml>'
            '<ToUserName><![CDATA[ww_test_corp]]></ToUserName>'
            '<FromUserName><![CDATA[zhangsan]]></FromUserName>'
            '<MsgType><![CDATA[event]]></MsgType>'
            '<Event><![CDATA[template_card_event]]></Event>'
            '<EventKey><![CDATA[complete_action]]></EventKey>'
            '<TaskId><![CDATA[action_xml_1]]></TaskId>'
            '<ResponseCode><![CDATA[resp_xml_001]]></ResponseCode>'
            '</xml>'
        )
        msg_encrypt = encrypt(aes_key, corp_id, inner_xml)
        ts, nonce = '1735000000', 'nonce_xml'
        sig = _sha1(token, ts, nonce, msg_encrypt)
        envelope = f'<xml><ToUserName><![CDATA[{corp_id}]]></ToUserName><Encrypt><![CDATA[{msg_encrypt}]]></Encrypt></xml>'

        resp = await client.post(
            '/wecom/callback',
            params={'msg_signature': sig, 'timestamp': ts, 'nonce': nonce},
            content=envelope.encode('utf-8'),
            headers={'Content-Type': 'application/xml'},
        )
        assert resp.status_code == 200
        assert resp.text == 'success'

    await data_session.refresh(action)
    assert action.status == '2'
    assert action.completed_time is not None
