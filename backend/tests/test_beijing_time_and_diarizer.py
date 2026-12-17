from datetime import UTC, datetime, timedelta

import numpy as np

from module_ai.minutes_generator import _fmt_time
from module_ai.speaker_diarizer import RealtimeSpeakerDiarizer
from module_meeting.dao.meeting_dao import compute_minutes_sync_state


def _synth_voice_pcm(
    *,
    f0_hz: float,
    formants: list[tuple[float, float]],
    duration_sec: float = 1.6,
    gain: float = 0.45,
    sample_rate: int = 16000,
    seed: int = 0,
) -> bytes:
    """合成具有不同基频与共振峰包络的模拟人声 16kHz PCM16 字节流。"""
    rng = np.random.default_rng(seed)
    n = int(sample_rate * duration_sec)
    t = np.arange(n, dtype=np.float32) / float(sample_rate)

    # 模拟自然语调微颤
    f0_contour = f0_hz * (1.0 + 0.03 * np.sin(2.0 * np.pi * 2.2 * t))
    phase = np.cumsum(2.0 * np.pi * f0_contour / float(sample_rate))

    sig = np.zeros(n, dtype=np.float32)
    for k in range(1, 20):
        freq = k * f0_hz
        if freq >= sample_rate * 0.45:
            break
        # 共振峰加权塑造声道音色
        weight = 0.0
        for center, bw in formants:
            weight += np.exp(-0.5 * ((freq - center) / bw) ** 2)
        sig += float(weight) * np.sin(k * phase + float(rng.uniform(0, 2 * np.pi)))

    # 音节包络 + 少量环境底噪
    envelope = 0.65 + 0.35 * np.sin(2.0 * np.pi * 3.5 * t)
    sig = sig * envelope
    sig = sig / (float(np.max(np.abs(sig))) + 1e-6) * gain
    sig += rng.normal(0.0, 0.005, size=n).astype(np.float32)
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype('<i2')
    return pcm.tobytes()


def test_minutes_fmt_time_uses_beijing_timezone() -> None:
    utc_dt = datetime(2026, 12, 17, 12, 6, 20, tzinfo=UTC)
    assert _fmt_time(utc_dt) == '2026-12-17 20:06:20（北京时间）'

    naive_dt = datetime(2026, 12, 17, 12, 37, 15)
    assert _fmt_time(naive_dt) == '2026-12-17 20:37:15（北京时间）'

    assert _fmt_time('2026-12-17T12:06:20Z') == '2026-12-17 20:06:20（北京时间）'
    assert _fmt_time(None) == '-'


def test_realtime_speaker_diarizer_distinguishes_voices() -> None:
    diarizer = RealtimeSpeakerDiarizer(sample_rate=16000, use_neural=False)

    # 男声（低基频 + 低频共振峰）
    voice_a_1 = _synth_voice_pcm(
        f0_hz=120.0, formants=[(450.0, 140.0), (1100.0, 220.0), (2400.0, 300.0)], duration_sec=2.4, gain=0.5, seed=1
    )
    voice_a_quiet = _synth_voice_pcm(
        f0_hz=124.0, formants=[(460.0, 140.0), (1120.0, 220.0), (2420.0, 300.0)], duration_sec=1.6, gain=0.2, seed=2
    )
    # 女声（高基频 + 高频共振峰）
    voice_b_1 = _synth_voice_pcm(
        f0_hz=235.0, formants=[(750.0, 180.0), (2150.0, 280.0), (3200.0, 360.0)], duration_sec=1.8, gain=0.45, seed=3
    )
    voice_b_2 = _synth_voice_pcm(
        f0_hz=240.0, formants=[(770.0, 180.0), (2200.0, 280.0), (3250.0, 360.0)], duration_sec=1.8, gain=0.35, seed=4
    )

    assert diarizer.identify(voice_a_1) == '说话人 1'
    assert diarizer.identify(voice_a_quiet) == '说话人 1'
    assert diarizer.identify(voice_b_1) == '说话人 2'
    assert diarizer.speaker_count == 2

    # 交叉轮流发言仍能准确回认
    assert diarizer.identify(voice_a_quiet) == '说话人 1'
    assert diarizer.peek(voice_b_2) == '说话人 2'
    assert diarizer.speaker_count == 2
    assert diarizer.identify(voice_b_2) == '说话人 2'

    # 极短静音帧不应误创建新说话人
    short_silence = np.zeros(1600, dtype='<i2').tobytes()
    assert diarizer.identify(short_silence) == '说话人 2'
    assert diarizer.speaker_count == 2


def test_campplus_neural_diarizer_loads_when_model_present() -> None:
    diarizer = RealtimeSpeakerDiarizer(sample_rate=16000, use_neural=True)
    assert diarizer.engine_name in {'campplus', 'mfcc'}
    sample = _synth_voice_pcm(
        f0_hz=150.0, formants=[(500.0, 150.0), (1500.0, 240.0)], duration_sec=1.5, gain=0.4, seed=7
    )
    assert diarizer.identify(sample) == '说话人 1'


def test_minutes_sync_state_detection() -> None:
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(minutes=2)
    t2 = t0 + timedelta(minutes=5)

    # 1. 空会议（无聊天也无纪要）
    empty = compute_minutes_sync_state(
        transcript_rows=[],
        qa_rows=[],
        latest_minutes_version=0,
        latest_minutes_time=None,
        latest_minutes_structured_json=None,
    )
    assert empty['minutes_sync_status'] == 'empty'
    assert empty['needs_minutes_regenerate'] is False

    # 2. 有聊天记录但从未生成纪要（例如结束/刷新/退出未点生成）
    missing = compute_minutes_sync_state(
        transcript_rows=[(1, t0), (2, t1)],
        qa_rows=[],
        latest_minutes_version=0,
        latest_minutes_time=None,
        latest_minutes_structured_json=None,
    )
    assert missing['minutes_sync_status'] == 'missing'
    assert missing['needs_minutes_regenerate'] is True
    assert missing['pending_transcript_count'] == 2

    # 3. 已有 v1 纪要（基于 _source_meta），且无新增聊天记录 -> 已同步
    synced = compute_minutes_sync_state(
        transcript_rows=[(1, t0), (2, t1)],
        qa_rows=[(10, t1)],
        latest_minutes_version=1,
        latest_minutes_time=t1,
        latest_minutes_structured_json={'_source_meta': {'max_transcript_id': 2, 'max_qa_id': 10}},
    )
    assert synced['minutes_sync_status'] == 'synced'
    assert synced['needs_minutes_regenerate'] is False

    # 4. 已有 v1 纪要，后来又聊了 2 条新记录 -> 过期，需重新生成
    stale_meta = compute_minutes_sync_state(
        transcript_rows=[(1, t0), (2, t1), (3, t2), (4, t2)],
        qa_rows=[(10, t1)],
        latest_minutes_version=1,
        latest_minutes_time=t1,
        latest_minutes_structured_json={'_source_meta': {'max_transcript_id': 2, 'max_qa_id': 10}},
    )
    assert stale_meta['minutes_sync_status'] == 'stale'
    assert stale_meta['needs_minutes_regenerate'] is True
    assert stale_meta['pending_transcript_count'] == 2

    # 5. 历史旧纪要（无 _source_meta）通过时间比对也能识别有新发言
    stale_time = compute_minutes_sync_state(
        transcript_rows=[(1, t0), (2, t2)],
        qa_rows=[],
        latest_minutes_version=1,
        latest_minutes_time=t1,
        latest_minutes_structured_json={'topics': ['评审']},
    )
    assert stale_time['minutes_sync_status'] == 'stale'
    assert stale_time['needs_minutes_regenerate'] is True
    assert stale_time['pending_transcript_count'] == 1

    # 6. 正在后台生成中
    generating = compute_minutes_sync_state(
        transcript_rows=[(1, t0)],
        qa_rows=[],
        latest_minutes_version=0,
        latest_minutes_time=None,
        latest_minutes_structured_json=None,
        is_generating=True,
    )
    assert generating['minutes_sync_status'] == 'generating'
    assert generating['needs_minutes_regenerate'] is False
