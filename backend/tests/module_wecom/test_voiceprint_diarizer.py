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
