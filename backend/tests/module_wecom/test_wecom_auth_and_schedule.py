"""企微 OAuth 登录/绑定与日程同步（mock 双模式）测试。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from module_meeting.entity.do.meeting_do import MtWeComUserBind
from module_wecom.auth_service import WeComAuthService
from module_wecom.config import get_wecom_config
from module_wecom.schedule_service import WeComScheduleService


def _fake_request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)))


@pytest.mark.asyncio
async def test_build_oauth_url_mock(data_session):
    url = await WeComAuthService.build_oauth_url(data_session, redirect_uri='https://example.com/cb', state='s1')
    assert url.startswith('https://open.weixin.qq.com/connect/oauth2/authorize?')
    assert 'redirect_uri=' in url and 'state=s1' in url


@pytest.mark.asyncio
async def test_config_defaults_mock(data_session):
    config = await get_wecom_config(data_session)
    assert config['meeting.wecom.mode'] == 'mock'
    assert config['meeting.wecom.doc_export_enabled'] == '0'


@pytest.mark.asyncio
async def test_login_by_code_mock_creates_user_and_token(data_session):
    result = await WeComAuthService.login_by_code(
        data_session,
        _fake_request(),
        code='',
        mock_userid='zhangsan',
        mock_name='张三',
    )
    assert result['token']
    assert result['wecom_userid'] == 'zhangsan'
    assert result['display_name'] == '张三'
    assert result['user_id'] > 0

    binds = (await data_session.execute(MtWeComUserBind.__table__.select())).all()
    assert len(binds) == 1
    assert binds[0].wecom_userid == 'zhangsan'


@pytest.mark.asyncio
async def test_login_by_code_mock_idempotent(data_session):
    first = await WeComAuthService.login_by_code(
        data_session, _fake_request(), mock_userid='lisi', mock_name='李四'
    )
    second = await WeComAuthService.login_by_code(
        data_session, _fake_request(), mock_userid='lisi', mock_name='李四'
    )
    assert first['user_id'] == second['user_id']
    binds = (await data_session.execute(MtWeComUserBind.__table__.select())).all()
    assert len(binds) == 1


@pytest.mark.asyncio
async def test_bind_and_list_users(data_session):
    result = await WeComAuthService.bind_user(
        data_session, user_id=100, wecom_userid='wangwu', wecom_name='王五', corp_id='ww_demo'
    )
    assert result['wecom_userid'] == 'wangwu'
    users = await WeComAuthService.list_bound_users(data_session, keyword='wang')
    assert len(users) == 1
    assert users[0]['wecom_name'] == '王五'


@pytest.mark.asyncio
async def test_schedule_mock_deterministic(data_session):
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    res = await WeComScheduleService.create_schedule(
        data_session,
        meeting_id=42,
        title='评审会',
        start_time=now,
        end_time=now + timedelta(hours=1),
        location='会议室A',
        attendees=[{'wecom_userid': 'zhangsan'}],
    )
    assert res['ok'] is True
    assert res['mode'] == 'mock'
    assert res['schedule_id'] == WeComScheduleService.mock_schedule_id(42)

    upd = await WeComScheduleService.update_schedule(
        data_session, schedule_id=res['schedule_id'], meeting_id=42, title='评审会', start_time=now
    )
    assert upd['schedule_id'] == res['schedule_id']

    deleted = await WeComScheduleService.delete_schedule(
        data_session, schedule_id=res['schedule_id'], meeting_id=42
    )
    assert deleted['ok'] is True


@pytest.mark.asyncio
async def test_client_mock_token_cached(data_session):
    from module_wecom.client import WeComClient

    config = await get_wecom_config(data_session)
    client = WeComClient(config)
    t1 = await client.get_access_token()
    t2 = await client.get_access_token()
    assert t1 == t2
    assert t1.startswith('mock_access_token_')

    sig = await client.build_jssdk_signature('https://example.com/meeting')
    assert sig['mode'] == 'mock'
    assert len(sig['signature']) == 40
