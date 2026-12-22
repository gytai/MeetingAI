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
