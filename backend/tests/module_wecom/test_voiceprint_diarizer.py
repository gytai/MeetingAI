"""声纹建档提取与听声辨人（已知说话人锚点）测试。"""

import numpy as np
import pytest

from module_ai.speaker_diarizer import (
    KnownSpeakerProfile,
    RealtimeSpeakerDiarizer,
    extract_voiceprint_embedding,
)
from module_meeting.dao.meeting_dao import MeetingDao


def _sine_pcm(seconds=2.0, freq=200.0, sample_rate=16000) -> bytes:
    n = int(seconds * sample_rate)
    t = np.arange(n) / sample_rate
    samples = (0.35 * np.sin(2 * np.pi * freq * t) * 32767).astype('<i2')
    return samples.tobytes()


def test_extract_embedding_stable_dimension():
    pcm = _sine_pcm()
    emb = extract_voiceprint_embedding(pcm, sample_rate=16000)
    assert isinstance(emb, np.ndarray)
    assert emb.ndim == 1
    assert 0 < len(emb) <= 192
    # 二次提取同维度
    assert len(extract_voiceprint_embedding(pcm)) == len(emb)


def test_extract_embedding_too_short():
    emb = extract_voiceprint_embedding(b'\x00\x00' * 10)
    assert len(emb) > 0


def test_known_speaker_priority_match():
    pcm = _sine_pcm()
    # 用与识别器相同引擎提取锚点，保证维度一致
    probe = RealtimeSpeakerDiarizer(sample_rate=16000, use_neural=False)
    emb = extract_voiceprint_embedding(pcm)  # 公共方法：默认引擎
    # 以识别器引擎提取锚点向量（与 identify 内部分支一致）
    extracted = probe._extract_embedding(pcm)
    assert extracted is not None
    anchor = extracted[0]
    known = KnownSpeakerProfile(
        user_id=1, wecom_userid='zhangsan', display_name='张三', embedding=anchor.copy()
    )
    diarizer = RealtimeSpeakerDiarizer(sample_rate=16000, use_neural=False, known_speakers=[known])
    # 用完全相同的声音识别，应命中已知说话人姓名
    assert diarizer.identify(pcm) == '张三'
    assert len(emb) > 0


@pytest.mark.asyncio
async def test_upsert_voiceprint_ema(data_session):
    from module_admin.entity.do.user_do import SysUser

    user = SysUser(user_name='u1', nick_name='用户1', status='0', del_flag='0')
    data_session.add(user)
    await data_session.flush()
    uid = int(user.user_id)

    emb1 = [1.0] + [0.0] * 39
    row = await MeetingDao.upsert_voiceprint(data_session, user_id=uid, embedding=emb1, display_name='用户1')
    await data_session.commit()
    assert row.sample_count == 1

    emb2 = [0.0] + [1.0] + [0.0] * 38
    row2 = await MeetingDao.upsert_voiceprint(data_session, user_id=uid, embedding=emb2, display_name='用户1')
    await data_session.commit()
    assert row2.sample_count == 2
    assert len(row2.embedding_json) == 40

    got = await MeetingDao.get_voiceprint_by_user(data_session, uid)
    assert got is not None and got.sample_count == 2

    deleted = await MeetingDao.delete_voiceprint_by_user(data_session, uid)
    await data_session.commit()
    assert deleted == 1


def test_logged_wecom_and_voiceprint_endpoints_declare_request_param():
    """防止 @Log 装饰器因缺少 request: Request 抛出 IndexError 导致“服务暂时不可用”。"""
    from fastapi import Request

    from common.annotation.log_annotation import get_function_parameters_name_by_type
    from module_meeting.controller.meeting_controller import put_meeting_attendees
    from module_meeting.controller.minutes_controller import dispatch_minutes_to_wecom
    from module_meeting.controller.voiceprint_controller import bind_meeting_speaker, enroll_voiceprint

    for endpoint in (
        enroll_voiceprint,
        bind_meeting_speaker,
        put_meeting_attendees,
        dispatch_minutes_to_wecom,
    ):
        req_params = get_function_parameters_name_by_type(endpoint, Request)
        assert req_params, f'{endpoint.__name__} 缺少 request: Request 参数'


@pytest.mark.asyncio
async def test_wecom_oauth_url_returns_friendly_failure_when_unconfigured(data_session):
    import json

    from module_wecom.controller.wecom_controller import get_wecom_oauth_url

    resp = await get_wecom_oauth_url(query_db=data_session, redirect_uri='https://example.com/m/auth', state='s1')
    payload = json.loads(resp.body.decode('utf-8'))
    assert payload['code'] == 601
    assert 'CorpID' in payload['msg']


def test_format_known_speaker_label_combines_name_and_userid():
    from module_ai.speaker_diarizer import format_known_speaker_label

    assert format_known_speaker_label('张三', 'E10086') == '张三 (E10086)'
    assert format_known_speaker_label('E10086', 'E10086') == 'E10086'
    assert format_known_speaker_label('', 'E10086') == 'E10086'
    assert format_known_speaker_label('张三', '') == '张三'
    assert format_known_speaker_label('', '', fallback_user_id=7) == '用户7'


@pytest.mark.asyncio
async def test_list_all_voiceprints_returns_enrolled_profiles(data_session):
    from module_admin.entity.do.user_do import SysUser

    user = SysUser(user_name='vp_global_u1', nick_name='李四', status='0', del_flag='0')
    data_session.add(user)
    await data_session.flush()
    uid = int(user.user_id)

    await MeetingDao.upsert_voiceprint(
        data_session,
        user_id=uid,
        embedding=[1.0] + [0.0] * 39,
        wecom_userid='E20001',
        display_name='李四',
    )
    await data_session.commit()

    rows = await MeetingDao.list_all_voiceprints(data_session, limit=50)
    assert any(int(r.user_id) == uid and r.wecom_userid == 'E20001' for r in rows)


@pytest.mark.asyncio
async def test_load_known_speakers_without_attendees_formats_label(data_session, monkeypatch):
    from contextlib import asynccontextmanager

    from config.database import DataSourceRegistry
    from module_admin.entity.do.user_do import SysUser
    from module_ai.session_manager import MeetingSessionManager
    from module_meeting.entity.do.meeting_do import MtMeeting

    @asynccontextmanager
    async def _detached_session(*_args, **_kwargs):
        yield data_session

    monkeypatch.setattr(DataSourceRegistry, 'session', _detached_session)

    user = SysUser(user_name='vp_temp_chat_u1', nick_name='张三', status='0', del_flag='0')
    data_session.add(user)
    await data_session.flush()
    uid = int(user.user_id)
    data_session.add(MtMeeting(meeting_id=99, title='临时面聊'))
    await MeetingDao.upsert_voiceprint(
        data_session,
        user_id=uid,
        embedding=[1.0] + [0.0] * 39,
        wecom_userid='00123',
        display_name='',
    )
    await data_session.commit()

    profiles = await MeetingSessionManager._load_known_speakers(99)
    assert len(profiles) == 1
    assert profiles[0].user_id == uid
    assert profiles[0].display_name == '张三 (00123)'


@pytest.mark.asyncio
async def test_get_my_voiceprint_returns_wecom_userid_display_name_and_speaker_label(
    data_session,
):
    import json
    from datetime import UTC, datetime

    from module_admin.entity.do.user_do import SysUser
    from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
    from module_meeting.controller.voiceprint_controller import get_my_voiceprint
    from module_meeting.entity.do.meeting_do import MtWeComUserBind

    now = datetime.now(UTC)
    user = SysUser(user_name='vp_me_u1', nick_name='张三', status='0', del_flag='0')
    data_session.add(user)
    await data_session.flush()
    uid = int(user.user_id)
    data_session.add(
        MtWeComUserBind(
            user_id=uid,
            corp_id='ww_real_corp',
            wecom_userid='00123',
            wecom_name='张三',
            avatar_url='',
            create_time=now,
            update_time=now,
        )
    )
    await data_session.commit()

    current_user = CurrentUserModel(
        permissions=[],
        roles=[],
        user=UserInfoModel(user_id=uid, user_name='vp_me_u1', nick_name='张三'),
    )
    resp = await get_my_voiceprint(query_db=data_session, current_user=current_user)
    payload = json.loads(resp.body.decode('utf-8'))
    data = payload['data']
    assert data['wecomUserid'] == '00123'
    assert data['displayName'] == '张三'
    assert data['speakerLabel'] == '张三 (00123)'
