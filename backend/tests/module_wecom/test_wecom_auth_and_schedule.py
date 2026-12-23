"""企微 OAuth 登录/绑定、客户端缓存与日程同步测试（仅真实模式，通过 httpx stub 验证）。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from module_admin.entity.do.config_do import SysConfig
from module_meeting.entity.do.meeting_do import MtUserVoiceprint, MtWeComUserBind
from module_wecom.auth_service import WeComAuthService
from module_wecom.client import _MEM_CACHE, WeComClient
from module_wecom.config import get_wecom_config
from module_wecom.schedule_service import WeComScheduleService


def _fake_request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)))


async def _seed_wecom_creds(session) -> None:
    session.add_all(
        [
            SysConfig(config_name='cid', config_key='meeting.wecom.corp_id', config_value='ww_real_corp'),
            SysConfig(config_name='aid', config_key='meeting.wecom.agent_id', config_value='1000002'),
            SysConfig(config_name='sec', config_key='meeting.wecom.secret', config_value='sec_real_123'),
        ]
    )
    await session.commit()


def _mock_httpx_client(responses: list[dict]):
    queue = list(responses)

    def _next(*_args, **_kwargs):
        body = queue.pop(0) if queue else {'errcode': 0}
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json = MagicMock(return_value=body)
        return resp

    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(side_effect=_next)
    client.post = AsyncMock(side_effect=_next)
    return client


@pytest.mark.asyncio
async def test_build_oauth_url_requires_creds_and_formats(data_session):
    with pytest.raises(RuntimeError, match='CorpID'):
        await WeComAuthService.build_oauth_url(data_session, redirect_uri='https://example.com/cb', state='s1')

    await _seed_wecom_creds(data_session)
    url = await WeComAuthService.build_oauth_url(data_session, redirect_uri='https://example.com/cb', state='s1')
    assert url.startswith('https://open.weixin.qq.com/connect/oauth2/authorize?')
    assert 'appid=ww_real_corp' in url and 'state=s1' in url


@pytest.mark.asyncio
async def test_config_defaults_real(data_session):
    config = await get_wecom_config(data_session)
    assert config['meeting.wecom.mode'] == 'real'
    assert config['meeting.wecom.doc_export_enabled'] == '0'


@pytest.mark.asyncio
async def test_login_by_code_real_creates_user_and_token(data_session):
    _MEM_CACHE.clear()
    await _seed_wecom_creds(data_session)

    with pytest.raises(RuntimeError, match='code'):
        await WeComAuthService.login_by_code(data_session, _fake_request(), code='')

    http = _mock_httpx_client([
        {'errcode': 0, 'access_token': 'real_tok_1'},
        {'errcode': 0, 'UserId': 'zhangsan'},
    ])
    with patch('httpx.AsyncClient', return_value=http):
        result = await WeComAuthService.login_by_code(
            data_session,
            _fake_request(),
            code='oauth_code_1',
        )
    assert result['token']
    assert result['wecom_userid'] == 'zhangsan'
    assert result['user_name'] == 'zhangsan'
    assert result['user_id'] > 0

    binds = (await data_session.execute(MtWeComUserBind.__table__.select())).all()
    assert len(binds) == 1
    assert binds[0].wecom_userid == 'zhangsan'

    from module_admin.entity.do.user_do import SysUser
    from module_identity.entity.do.identity_subject_do import SysIdentitySubject
    from module_identity.service.identity_service import IdentitySecurityEventService
    from utils.pwd_util import PwdUtil

    created_user = (
        await data_session.execute(SysUser.__table__.select().where(SysUser.user_id == result['user_id']))
    ).first()
    assert created_user is not None and created_user.pwd_update_date is not None
    assert created_user.user_name == 'zhangsan'
    assert PwdUtil.verify_password('002690', created_user.password) is True

    subject_row = (
        await data_session.execute(
            SysIdentitySubject.__table__.select().where(SysIdentitySubject.user_id == result['user_id'])
        )
    ).first()
    assert subject_row is not None
    assert subject_row.create_by == 'wecom:oauth'

    # 修改普通角色（role_id=2）触发身份安全事件时，不得再因缺少主体映射报错
    event_res = await IdentitySecurityEventService.handle_role_event(
        data_session,
        2,
        'role_claim_changed',
        actor='admin',
    )
    assert result['user_id'] in event_res.affected_users
    await data_session.commit()

    # 二次登录幂等复用同一系统用户
    http2 = _mock_httpx_client([{'errcode': 0, 'UserId': 'zhangsan'}])
    with patch('httpx.AsyncClient', return_value=http2):
        second = await WeComAuthService.login_by_code(data_session, _fake_request(), code='oauth_code_2')
    assert second['user_id'] == result['user_id']


@pytest.mark.asyncio
async def test_login_by_code_pulls_real_name_and_syncs_wecom_profile(data_session):
    from module_admin.entity.do.user_do import SysUser

    _MEM_CACHE.clear()
    await _seed_wecom_creds(data_session)
    now = datetime.now(UTC)
    user = SysUser(
        user_name='wecom_existing01',
        nick_name='wecom_existing01',
        status='0',
        del_flag='0',
        password='',
        create_by='wecom:oauth',
    )
    data_session.add(user)
    await data_session.flush()
    uid = int(user.user_id)
    data_session.add_all(
        [
            MtWeComUserBind(
                user_id=uid,
                corp_id='ww_real_corp',
                wecom_userid='zhangsan',
                wecom_name='zhangsan',
                avatar_url='',
                create_time=now,
                update_time=now,
            ),
            MtUserVoiceprint(
                user_id=uid,
                wecom_userid='',
                display_name='zhangsan',
                embedding_json=[1.0] + [0.0] * 39,
                sample_count=1,
                engine_version='campplus-v1',
                create_time=now,
                update_time=now,
            ),
        ]
    )
    await data_session.commit()

    avatar_url = 'https://wx.qlogo.cn/zhangsan/avatar.png'
    http = _mock_httpx_client(
        [
            {'errcode': 0, 'access_token': 'real_tok_name'},
            {'errcode': 0, 'UserId': 'zhangsan'},
            {'errcode': 0, 'name': '张三', 'avatar': avatar_url},
        ]
    )
    with patch('httpx.AsyncClient', return_value=http):
        result = await WeComAuthService.login_by_code(
            data_session, _fake_request(), code='oauth_code_name'
        )
    assert result['user_id'] == uid
    assert result['display_name'] == '张三'

    bind_row = (await data_session.execute(MtWeComUserBind.__table__.select())).mappings().first()
    assert bind_row is not None
    assert bind_row['wecom_name'] == '张三'
    assert bind_row['avatar_url'] == avatar_url

    from utils.pwd_util import PwdUtil

    user_row = (
        await data_session.execute(SysUser.__table__.select().where(SysUser.user_id == uid))
    ).mappings().first()
    assert user_row is not None
    assert user_row['user_name'] == 'zhangsan'
    assert user_row['nick_name'] == '张三'
    assert PwdUtil.verify_password('002690', user_row['password']) is True

    vp_row = (await data_session.execute(MtUserVoiceprint.__table__.select())).mappings().first()
    assert vp_row is not None
    assert vp_row['display_name'] == '张三'
    assert vp_row['wecom_userid'] == 'zhangsan'

    from module_identity.entity.do.identity_subject_do import SysIdentitySubject

    subject_row = (
        await data_session.execute(SysIdentitySubject.__table__.select().where(SysIdentitySubject.user_id == uid))
    ).first()
    assert subject_row is not None


@pytest.mark.asyncio
async def test_login_by_code_uses_employee_id_and_avoids_hijacking_existing_local_user(data_session):
    from module_admin.entity.do.user_do import SysUser

    _MEM_CACHE.clear()
    await _seed_wecom_creds(data_session)
    # 预先存在同名的本地管理员账号，企微免登不得冒用该账号
    local_admin = SysUser(
        user_name='admin',
        nick_name='超级管理员',
        status='0',
        del_flag='0',
        password='hashed_password',
        create_by='admin',
    )
    data_session.add(local_admin)
    await data_session.commit()

    http = _mock_httpx_client([
        {'errcode': 0, 'access_token': 'real_tok_emp'},
        {'errcode': 0, 'UserId': '00123'},
        {'errcode': 0, 'name': '李四', 'avatar': ''},
    ])
    with patch('httpx.AsyncClient', return_value=http):
        res_emp = await WeComAuthService.login_by_code(data_session, _fake_request(), code='code_emp')
    assert res_emp['user_name'] == '00123'
    assert res_emp['wecom_userid'] == '00123'

    http_conflict = _mock_httpx_client([
        {'errcode': 0, 'UserId': 'admin'},
        {'errcode': 0, 'name': '同名员工', 'avatar': ''},
    ])
    with patch('httpx.AsyncClient', return_value=http_conflict):
        res_conflict = await WeComAuthService.login_by_code(data_session, _fake_request(), code='code_admin')
    assert res_conflict['user_id'] != int(local_admin.user_id)
    assert res_conflict['user_name'].startswith('wecom_')


@pytest.mark.asyncio
async def test_sync_legacy_usernames_updates_existing_wecom_accounts(data_session):
    from module_admin.entity.do.user_do import SysUser

    now = datetime.now(UTC)
    legacy_user = SysUser(
        user_name='wecom_9309f01ef3',
        nick_name='邰广银',
        status='0',
        del_flag='0',
        password='',
        create_by='wecom:oauth',
    )
    data_session.add(legacy_user)
    await data_session.flush()
    data_session.add(
        MtWeComUserBind(
            user_id=int(legacy_user.user_id),
            corp_id='ww_real_corp',
            wecom_userid='GH10086',
            wecom_name='邰广银',
            avatar_url='',
            create_time=now,
            update_time=now,
        )
    )
    await data_session.commit()

    updated = await WeComAuthService.sync_legacy_usernames(data_session)
    pwd_updated = await WeComAuthService.backfill_empty_passwords(data_session)
    await data_session.commit()

    from utils.pwd_util import PwdUtil

    assert updated == 1
    assert pwd_updated == 1
    refreshed = (
        await data_session.execute(SysUser.__table__.select().where(SysUser.user_id == int(legacy_user.user_id)))
    ).mappings().first()
    assert refreshed is not None
    assert refreshed['user_name'] == 'GH10086'
    assert PwdUtil.verify_password('002690', refreshed['password']) is True
    # 已有密码的账号不会被重复覆盖
    assert await WeComAuthService.backfill_empty_passwords(data_session) == 0


@pytest.mark.asyncio
async def test_bind_and_list_users(data_session):
    result = await WeComAuthService.bind_user(
        data_session, user_id=100, wecom_userid='wangwu', wecom_name='王五', corp_id='ww_real_corp'
    )
    assert result['wecom_userid'] == 'wangwu'
    users = await WeComAuthService.list_bound_users(data_session, keyword='wang')
    assert len(users) == 1
    assert users[0]['wecom_name'] == '王五'


@pytest.mark.asyncio
async def test_schedule_requires_creds_and_calls_real_api(data_session):
    _MEM_CACHE.clear()
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    with pytest.raises(RuntimeError, match='CorpID'):
        await WeComScheduleService.create_schedule(data_session, meeting_id=42, title='评审会', start_time=now)

    await _seed_wecom_creds(data_session)
    http = _mock_httpx_client([
        {'errcode': 0, 'access_token': 'real_tok_sched'},
        {'errcode': 0, 'schedule_id': 'sched_real_42'},
        {'errcode': 0},
        {'errcode': 0},
    ])
    with patch('httpx.AsyncClient', return_value=http):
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
        assert res['mode'] == 'real'
        assert res['schedule_id'] == 'sched_real_42'

        upd = await WeComScheduleService.update_schedule(
            data_session, schedule_id='sched_real_42', meeting_id=42, title='评审会', start_time=now
        )
        assert upd['schedule_id'] == 'sched_real_42'

        deleted = await WeComScheduleService.delete_schedule(
            data_session, schedule_id='sched_real_42', meeting_id=42
        )
        assert deleted['ok'] is True


@pytest.mark.asyncio
async def test_client_real_token_and_ticket_cached(data_session):
    _MEM_CACHE.clear()
    with pytest.raises(RuntimeError, match='CorpID'):
        await WeComClient(await get_wecom_config(data_session)).get_access_token()

    await _seed_wecom_creds(data_session)
    config = await get_wecom_config(data_session)
    client = WeComClient(config)
    http = _mock_httpx_client([
        {'errcode': 0, 'access_token': 'tok_cached_1'},
        {'errcode': 0, 'ticket': 'ticket_cached_1'},
    ])
    with patch('httpx.AsyncClient', return_value=http):
        t1 = await client.get_access_token()
        t2 = await client.get_access_token()
        assert t1 == t2 == 'tok_cached_1'

        sig = await client.build_jssdk_signature('https://example.com/meeting')
        assert sig['mode'] == 'real'
        assert len(sig['signature']) == 40
