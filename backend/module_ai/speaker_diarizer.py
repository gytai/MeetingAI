"""
实时流式声纹说话人区分器（RealtimeSpeakerDiarizer）。

采用双引擎设计：
1. **主力引擎（CAM++ 神经声纹，`campplus`）**：
   使用 `sherpa-onnx` 加载阿里达摩院 3D-Speaker 中文声纹模型
   `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`（192 维文本无关声纹向量）。
   无论同一个人在说「你好」「Hello」还是长句，声纹向量保持高度一致，真正按“谁在说”而不是“说了什么词”区分说话人。
2. **兜底引擎（纯 NumPy 声学特征，`mfcc`）**：
   若运行环境未安装 `sherpa-onnx` 或未下载模型文件，自动平滑降级到 MFCC + 基频 F0 声学特征，零崩溃运行。

并内置会议场景抗误切策略：
- 静音裁剪 + 有效人声时长门限（短促单字/词绝不乱建新说话人）；
- 冷启动保护（首个说话人未积累足够语音前不轻易分裂）；
- 滞回双门槛（匹配门槛与新建门槛分离）+ EMA 声纹中心平滑更新。
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from utils.log_util import logger

_DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parents[1]
    / 'assets'
    / 'models'
    / '3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx'
)

_NEURAL_EXTRACTOR_INIT_DONE = False
_NEURAL_EXTRACTOR_SINGLETON: Any = None


def _get_neural_extractor() -> Any | None:
    """进程级懒加载并缓存 CAM++ ONNX 声纹提取器（单次加载、全会议复用）。"""
    global _NEURAL_EXTRACTOR_INIT_DONE, _NEURAL_EXTRACTOR_SINGLETON  # noqa: PLW0603
    if _NEURAL_EXTRACTOR_INIT_DONE:
        return _NEURAL_EXTRACTOR_SINGLETON
    _NEURAL_EXTRACTOR_INIT_DONE = True

    model_env = os.getenv('MEETING_SPEAKER_MODEL_PATH', '').strip()
    model_path = Path(model_env) if model_env else _DEFAULT_MODEL_PATH
    if not model_path.is_file() or model_path.stat().st_size < 1_000_000:
        logger.warning(f'未找到有效 CAM++ 声纹模型文件 ({model_path})，说话人区分将降级使用基础声学特征')
        return None

    try:
        import sherpa_onnx  # noqa: PLC0415

        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(model_path),
            num_threads=2,
            debug=False,
            provider='cpu',
        )
        extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        _NEURAL_EXTRACTOR_SINGLETON = extractor
        logger.info(f'✅ CAM++ 实时神经声纹模型加载成功 (dim={extractor.dim}, model={model_path.name})')
        return extractor
    except Exception as exc:
        logger.warning(f'加载 sherpa-onnx CAM++ 声纹模型失败，降级使用基础声学特征: {type(exc).__name__}: {exc}')
        return None


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * math.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: float) -> float:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _build_mel_filterbank(
    sample_rate: int,
    n_fft: int,
    n_mels: int = 26,
    fmin: float = 80.0,
    fmax: float = 7600.0,
) -> np.ndarray:
    """构造三角形 Mel 滤波器组，形状为 (n_mels, n_fft // 2 + 1)。"""
    high = min(fmax, sample_rate * 0.5 - 50.0)
    mel_points = np.linspace(_hz_to_mel(fmin), _hz_to_mel(high), n_mels + 2)
    hz_points = np.array([_mel_to_hz(float(m)) for m in mel_points], dtype=np.float64)
    bins = np.floor((n_fft + 1) * hz_points / sample_rate).astype(np.int32)

    n_freq = n_fft // 2 + 1
    fb = np.zeros((n_mels, n_freq), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = int(bins[m - 1]), int(bins[m]), int(bins[m + 1])
        if center <= left:
            center = left + 1
        if right <= center:
            right = center + 1
        for k in range(max(0, left), min(center, n_freq)):
            fb[m - 1, k] = (k - left) / float(center - left)
        for k in range(max(0, center), min(right, n_freq)):
            fb[m - 1, k] = (right - k) / float(right - center)
    return fb


def _build_dct_matrix(n_mfcc: int, n_mels: int) -> np.ndarray:
    """构造正交 DCT-II 变换矩阵（跳过受音量影响的 C0）。"""
    n = np.arange(n_mels, dtype=np.float32)
    k = np.arange(1, n_mfcc + 1, dtype=np.float32)[:, None]
    mat = np.cos(math.pi * k * (n + 0.5) / n_mels) * math.sqrt(2.0 / n_mels)
    return mat.astype(np.float32)


@dataclass
class _SpeakerProfile:
    speaker_id: int
    centroid: np.ndarray
    pitch_med: float | None
    count: int = 1
    total_voiced_sec: float = 0.0

    @property
    def label(self) -> str:
        return f'说话人 {self.speaker_id}'


@dataclass
class KnownSpeakerProfile:
    """本场参会人声纹锚点（听声辨人：命中直接返回真实姓名与工号）。"""

    user_id: int | None
    wecom_userid: str | None
    display_name: str
    embedding: np.ndarray


def format_known_speaker_label(
    display_name: str = '',
    wecom_userid: str = '',
    fallback_user_id: int | None = None,
) -> str:
    """将姓名与工号（企微 userid）格式化为清晰的说话人标签，如“张三 (00123)”。"""
    name = (display_name or '').strip()
    code = (wecom_userid or '').strip()
    if name and code:
        if name.lower() == code.lower():
            return name
        if f'({code})' in name or f'（{code}）' in name:
            return name
        return f'{name} ({code})'
    if name:
        return name
    if code:
        return code
    if fallback_user_id is not None:
        return f'用户{fallback_user_id}'
    return '已知参会人'


def extract_voiceprint_embedding(pcm_bytes: bytes, sample_rate: int = 16000) -> np.ndarray:
    """公共声纹提取：优先 CAM++ 192 维归一化向量，无模型时降级固定维度声学向量。

    零模型依赖也能稳定运行，返回维度恒定的 L2 归一化向量（供建档/比对持久化）。
    """
    diarizer = RealtimeSpeakerDiarizer(sample_rate=sample_rate, use_neural=True)
    vad_out = diarizer._extract_voiced_audio(pcm_bytes)
    if vad_out is None:
        # 无有效人声：返回固定维度零向量（L2 归一化后仍为零向量，调用方据维度判断）
        dim = 192 if diarizer._is_neural else (diarizer._n_mfcc * 2 + 3)
        return np.zeros(dim, dtype=np.float32)
    trimmed, raw_frames, voiced_indices, _voiced_sec = vad_out
    if diarizer._is_neural:
        vec = diarizer._extract_neural_embedding(trimmed)
        if vec is not None:
            return vec
    mfcc_out = diarizer._extract_mfcc_embedding(raw_frames, voiced_indices)
    if mfcc_out is not None:
        return mfcc_out[0]
    dim = 192 if diarizer._is_neural else (diarizer._n_mfcc * 2 + 3)
    return np.zeros(dim, dtype=np.float32)


class RealtimeSpeakerDiarizer:
    """
    在线声纹说话人区分器（优先 CAM++ 神经声纹，自动降级 MFCC）。

    - `identify(pcm_bytes, is_final=True)`：定稿句识别并按需更新/新建说话人档案；
    - `peek(pcm_bytes)`：实时临时字幕预测，不修改内部档案。
    """

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        max_speakers: int = 8,
        use_neural: bool = True,
        match_threshold: float | None = None,
        new_speaker_threshold: float | None = None,
        min_new_speaker_voiced_sec: float | None = None,
        known_speakers: list[KnownSpeakerProfile] | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.max_speakers = max(1, max_speakers)
        self._extractor = _get_neural_extractor() if use_neural else None
        self._is_neural = self._extractor is not None

        if self._is_neural:
            # CAM++ 192 维文本无关中文声纹的推荐在线聚类双门槛：
            # 同人不同词通常 >= 0.48~0.85；不同人通常 < 0.35；
            # 已知声纹锚点跨设备/短句场景适当放宽到 0.38 提升听声辨人召回率
            self.match_threshold = 0.45 if match_threshold is None else match_threshold
            self.known_match_threshold = 0.38 if match_threshold is None else match_threshold
            self.new_speaker_threshold = 0.36 if new_speaker_threshold is None else new_speaker_threshold
            self.min_new_speaker_voiced_sec = 0.90 if min_new_speaker_voiced_sec is None else min_new_speaker_voiced_sec
            self._cold_start_min_sec = 1.40
            self._cold_start_split_threshold = 0.28
        else:
            # MFCC 兜底模式使用更保守门槛，防止同一人换词被误拆
            self.match_threshold = 0.68 if match_threshold is None else match_threshold
            self.known_match_threshold = 0.62 if match_threshold is None else match_threshold
            self.new_speaker_threshold = 0.55 if new_speaker_threshold is None else new_speaker_threshold
            self.min_new_speaker_voiced_sec = 1.20 if min_new_speaker_voiced_sec is None else min_new_speaker_voiced_sec
            self._cold_start_min_sec = 2.00
            self._cold_start_split_threshold = 0.42

        self._frame_len = max(160, int(sample_rate * 0.025))
        self._hop_len = max(80, int(sample_rate * 0.010))
        self._n_fft = 512
        self._n_mels = 26
        self._n_mfcc = 18
        self._window = np.hamming(self._frame_len).astype(np.float32)
        self._mel_fb = _build_mel_filterbank(sample_rate, self._n_fft, self._n_mels)
        self._dct = _build_dct_matrix(self._n_mfcc, self._n_mels)
        self._freqs = np.fft.rfftfreq(self._n_fft, d=1.0 / sample_rate).astype(np.float32)

        self._profiles: list[_SpeakerProfile] = []
        self._last_speaker: str = '说话人 1'
        self.last_debug_info: str = ''
        # 本场参会人声纹锚点（听声辨人优先匹配，命中直接返回真实姓名）
        self._known_speakers: list[KnownSpeakerProfile] = []
        for known in known_speakers or []:
            emb = np.asarray(known.embedding, dtype=np.float32)
            if emb.size and np.isfinite(emb).all():
                norm = float(np.linalg.norm(emb))
                if norm > 1e-8:
                    self._known_speakers.append(
                        KnownSpeakerProfile(
                            user_id=known.user_id,
                            wecom_userid=known.wecom_userid,
                            display_name=known.display_name,
                            embedding=emb / norm,
                        )
                    )

    @property
    def engine_name(self) -> str:
        return 'campplus' if self._is_neural else 'mfcc'

    @property
    def current_speaker(self) -> str:
        return self._last_speaker

    @property
    def speaker_count(self) -> int:
        return len(self._profiles)

    def _extract_voiced_audio(self, pcm_bytes: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray, float] | None:
        """
        对 PCM16 做去直流与能量 VAD，返回：
        (去首尾静音的连续有效语音波形, 原始切帧矩阵, 有效人声帧索引, 有效人声时长秒数)。
        """
        n_samples = len(pcm_bytes) // 2
        if n_samples < self._frame_len * 4:
            return None

        raw = np.frombuffer(pcm_bytes[: n_samples * 2], dtype='<i2').astype(np.float32) / 32768.0
        raw = raw - float(np.mean(raw))

        n_frames = 1 + (n_samples - self._frame_len) // self._hop_len
        if n_frames < 12:
            return None

        idx = np.arange(self._frame_len)[None, :] + np.arange(n_frames)[:, None] * self._hop_len
        raw_frames = raw[idx]

        frame_rms = np.sqrt(np.mean(raw_frames * raw_frames, axis=1) + 1e-12)
        p90 = float(np.percentile(frame_rms, 90))
        if p90 < 0.008:
            return None
        energy_thr = max(0.010, p90 * 0.22)
        voiced_indices = np.nonzero(frame_rms >= energy_thr)[0]
        if len(voiced_indices) < 16:
            return None

        voiced_sec = len(voiced_indices) * (self._hop_len / float(self.sample_rate))

        # 裁剪首尾静音，保留前后各 80ms 过渡，使神经声纹模型看到干净连续人声
        pad_frames = 8
        first_f = max(0, int(voiced_indices[0]) - pad_frames)
        last_f = min(n_frames - 1, int(voiced_indices[-1]) + pad_frames)
        start_s = first_f * self._hop_len
        end_s = min(n_samples, last_f * self._hop_len + self._frame_len)
        trimmed = raw[start_s:end_s]
        return trimmed, raw_frames, voiced_indices, voiced_sec

    def _extract_neural_embedding(self, trimmed_audio: np.ndarray) -> np.ndarray | None:
        """使用 CAM++ ONNX 提取 192 维 L2 归一化声纹向量。"""
        if self._extractor is None or len(trimmed_audio) < int(self.sample_rate * 0.25):
            return None
        try:
            stream = self._extractor.create_stream()
            stream.accept_waveform(self.sample_rate, trimmed_audio.astype(np.float32, copy=False))
            stream.input_finished()
            if not self._extractor.is_ready(stream):
                return None
            vec = np.asarray(self._extractor.compute(stream), dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            if norm < 1e-8 or not np.isfinite(norm):
                return None
            return vec / norm
        except Exception as exc:
            logger.debug(f'CAM++ 提取声纹异常: {exc}')
            return None

    def _extract_mfcc_embedding(
        self,
        raw_frames: np.ndarray,
        voiced_indices: np.ndarray,
    ) -> tuple[np.ndarray, float | None] | None:
        """纯 NumPy 兜底声学特征提取（MFCC + 频谱质心/滚降 + 基频 F0）。"""
        voiced_raw = raw_frames[voiced_indices]
        emph = np.empty_like(voiced_raw)
        emph[:, 0] = voiced_raw[:, 0]
        emph[:, 1:] = voiced_raw[:, 1:] - 0.97 * voiced_raw[:, :-1]
        emph = emph * self._window[None, :]

        spec = np.fft.rfft(emph, n=self._n_fft, axis=1)
        power = (spec.real * spec.real + spec.imag * spec.imag) / float(self._n_fft)

        mel_energy = np.matmul(power, self._mel_fb.T)
        log_mel = np.log(mel_energy + 1e-9)
        mfcc = np.matmul(log_mel, self._dct.T)

        mfcc_mean = np.mean(mfcc, axis=0)
        mfcc_std = np.std(mfcc, axis=0)

        mag = np.sqrt(power + 1e-12)
        mag_sum = np.sum(mag, axis=1) + 1e-9
        centroid_hz = np.sum(mag * self._freqs[None, :], axis=1) / mag_sum
        cum_mag = np.cumsum(mag, axis=1)
        rolloff_idx = np.argmax(cum_mag >= 0.85 * mag_sum[:, None], axis=1)
        rolloff_hz = self._freqs[rolloff_idx]

        centroid_feat = float(np.median(np.log2(np.clip(centroid_hz, 100.0, 7500.0) / 1000.0)))
        rolloff_feat = float(np.median(np.log2(np.clip(rolloff_hz, 200.0, 7800.0) / 2000.0)))
        pitch_med = self._estimate_log_pitch(voiced_raw)

        mfcc_mean_norm = mfcc_mean / (float(np.linalg.norm(mfcc_mean)) + 1e-8)
        mfcc_std_norm = mfcc_std / (float(np.linalg.norm(mfcc_std)) + 1e-8)
        pitch_val = pitch_med if pitch_med is not None else 0.0

        feature_vec = np.concatenate(
            [
                mfcc_mean_norm * 1.0,
                mfcc_std_norm * 0.25,
                np.array([pitch_val * 0.75, centroid_feat * 0.20, rolloff_feat * 0.15], dtype=np.float32),
            ]
        )
        norm = float(np.linalg.norm(feature_vec))
        if norm < 1e-8 or not np.isfinite(norm):
            return None
        return feature_vec / norm, pitch_med

    def _extract_embedding(self, pcm_bytes: bytes) -> tuple[np.ndarray, float | None, float] | None:
        vad_out = self._extract_voiced_audio(pcm_bytes)
        if vad_out is None:
            return None
        trimmed, raw_frames, voiced_indices, voiced_sec = vad_out

        if self._is_neural:
            vec = self._extract_neural_embedding(trimmed)
            if vec is None:
                return None
            return vec, None, voiced_sec

        mfcc_out = self._extract_mfcc_embedding(raw_frames, voiced_indices)
        if mfcc_out is None:
            return None
        vec, pitch_med = mfcc_out
        return vec, pitch_med, voiced_sec

    def _estimate_log_pitch(self, voiced_frames: np.ndarray) -> float | None:
        """在有声帧上用归一化自相关估计 log2(F0 / 150Hz) 中位数（仅用于 MFCC 兜底模式）。"""
        min_lag = max(2, int(self.sample_rate / 400.0))
        max_lag = min(self._frame_len - 2, int(self.sample_rate / 75.0))
        if max_lag <= min_lag:
            return None

        step = max(1, len(voiced_frames) // 40)
        sampled = voiced_frames[::step]
        f0_list: list[float] = []

        for frame in sampled:
            centered = frame - float(np.mean(frame))
            energy = float(np.dot(centered, centered))
            if energy < 1e-6:
                continue
            fft_len = 1024
            f_sig = np.fft.rfft(centered, n=fft_len)
            ac = np.fft.irfft(f_sig * np.conj(f_sig), n=fft_len)[: max_lag + 1]
            ac_norm = ac / (ac[0] + 1e-12)
            seg = ac_norm[min_lag : max_lag + 1]
            peak_rel = int(np.argmax(seg))
            peak_val = float(seg[peak_rel])
            if peak_val >= 0.42:
                lag = min_lag + peak_rel
                f0 = self.sample_rate / float(lag)
                if 75.0 <= f0 <= 400.0:
                    f0_list.append(math.log2(f0 / 150.0))

        if len(f0_list) < 3:
            return None
        return float(np.median(f0_list))

    def _score_profile(self, emb: np.ndarray, pitch_med: float | None, profile: _SpeakerProfile) -> float:
        cos_sim = float(np.dot(emb, profile.centroid))
        if not self._is_neural and pitch_med is not None and profile.pitch_med is not None:
            pitch_gap = abs(pitch_med - profile.pitch_med)
            if pitch_gap > 0.35:
                cos_sim -= min(0.28, (pitch_gap - 0.35) * 0.35)
        return cos_sim

    @staticmethod
    def _update_profile(
        profile: _SpeakerProfile,
        emb: np.ndarray,
        pitch_med: float | None,
        voiced_sec: float,
    ) -> None:
        alpha = max(0.08, min(0.30, 1.0 / (profile.count + 1)))
        updated = (1.0 - alpha) * profile.centroid + alpha * emb
        norm = float(np.linalg.norm(updated))
        if norm > 1e-8:
            profile.centroid = updated / norm
        if pitch_med is not None:
            profile.pitch_med = (
                pitch_med
                if profile.pitch_med is None
                else (1.0 - alpha) * profile.pitch_med + alpha * pitch_med
            )
        profile.count += 1
        profile.total_voiced_sec += voiced_sec

    def _match_known_speaker_with_score(self, emb: np.ndarray) -> tuple[KnownSpeakerProfile | None, float]:
        """与已知参会人声纹锚点比对，返回 (最佳候选, 余弦相似度)。"""
        if not self._known_speakers:
            return None, -1.0
        best: KnownSpeakerProfile | None = None
        best_score = -1.0
        for known in self._known_speakers:
            if known.embedding.shape != emb.shape:
                continue
            score = float(np.dot(emb, known.embedding))
            if score > best_score:
                best_score = score
                best = known
        return best, best_score

    def _match_known_speaker(self, emb: np.ndarray) -> KnownSpeakerProfile | None:
        """与已知参会人声纹锚点比对，超过门槛返回最佳命中。"""
        best, best_score = self._match_known_speaker_with_score(emb)
        return best if best is not None and best_score >= self.known_match_threshold else None

    def peek(self, pcm_bytes: bytes) -> str:
        """非侵入式预测当前说话人（用于实时字幕 delta，不新建或改动说话人档案）。"""
        extracted = self._extract_embedding(pcm_bytes)
        if extracted is None:
            return self._last_speaker
        emb, pitch_med, voiced_sec = extracted
        known_hit = self._match_known_speaker(emb)
        if known_hit is not None:
            return known_hit.display_name
        if not self._profiles:
            return self._last_speaker
        best_profile = max(self._profiles, key=lambda p: self._score_profile(emb, pitch_med, p))
        best_score = self._score_profile(emb, pitch_med, best_profile)
        if best_score >= self.new_speaker_threshold:
            return best_profile.label
        if voiced_sec >= self.min_new_speaker_voiced_sec and len(self._profiles) < self.max_speakers:
            return f'说话人 {len(self._profiles) + 1}'
        return self._last_speaker

    def identify(self, pcm_bytes: bytes, *, is_final: bool = True) -> str:
        """识别本句发言归属的说话人；定稿句会按双门槛更新或新建声纹档案。"""
        if not is_final:
            return self.peek(pcm_bytes)

        extracted = self._extract_embedding(pcm_bytes)
        if extracted is None:
            self.last_debug_info = f'{self.engine_name}:too_short'
            return self._last_speaker

        emb, pitch_med, voiced_sec = extracted

        # 0. 本场参会人/声纹库锚点优先匹配（听声辨人）：超过门槛直接返回真实姓名与工号
        known_best, known_score = self._match_known_speaker_with_score(emb)
        if known_best is not None and known_score >= self.known_match_threshold:
            self._last_speaker = known_best.display_name
            self.last_debug_info = f'{self.engine_name}:known={known_best.display_name}({known_score:.3f})'
            return known_best.display_name
        known_suffix = (
            f' best_known={known_best.display_name}({known_score:.3f})'
            if known_best is not None
            else ''
        )

        if not self._profiles:
            profile = _SpeakerProfile(
                speaker_id=1,
                centroid=emb.copy(),
                pitch_med=pitch_med,
                count=1,
                total_voiced_sec=voiced_sec,
            )
            self._profiles.append(profile)
            self._last_speaker = profile.label
            self.last_debug_info = f'{self.engine_name}:init voiced={voiced_sec:.2f}s{known_suffix}'
            return profile.label

        best_profile = self._profiles[0]
        best_score = self._score_profile(emb, pitch_med, best_profile)
        for profile in self._profiles[1:]:
            score = self._score_profile(emb, pitch_med, profile)
            if score > best_score:
                best_score = score
                best_profile = profile

        self.last_debug_info = (
            f'{self.engine_name}:best={best_profile.label} score={best_score:.3f} voiced={voiced_sec:.2f}s{known_suffix}'
        )

        # 1. 明确命中已有说话人
        if best_score >= self.match_threshold:
            if voiced_sec >= 0.55:
                self._update_profile(best_profile, emb, pitch_med, voiced_sec)
            self._last_speaker = best_profile.label
            return best_profile.label

        # 2. 冷启动保护：若当前仅有说话人 1 且其累计有效语音仍很短（例如只说过一句“你好”），
        #    除非新语音明显长且差异极大，否则优先归入说话人 1 帮助其声纹稳定收敛
        if len(self._profiles) == 1 and best_profile.total_voiced_sec < self._cold_start_min_sec:
            if best_score >= self._cold_start_split_threshold or voiced_sec < self.min_new_speaker_voiced_sec + 0.2:
                if voiced_sec >= 0.55:
                    self._update_profile(best_profile, emb, pitch_med, voiced_sec)
                self._last_speaker = best_profile.label
                return best_profile.label

        # 3. 明确低于新建门槛 + 有效语音够长 + 未达上限 -> 创建新说话人
        if (
            best_score < self.new_speaker_threshold
            and voiced_sec >= self.min_new_speaker_voiced_sec
            and len(self._profiles) < self.max_speakers
        ):
            new_profile = _SpeakerProfile(
                speaker_id=len(self._profiles) + 1,
                centroid=emb.copy(),
                pitch_med=pitch_med,
                count=1,
                total_voiced_sec=voiced_sec,
            )
            self._profiles.append(new_profile)
            self._last_speaker = new_profile.label
            self.last_debug_info += f' -> NEW({new_profile.label})'
            return new_profile.label

        # 4. 灰色区间或短句防抖：归入最相近的已有说话人（不污染中心），或沿用上一句说话人
        if best_score >= self.new_speaker_threshold:
            self._last_speaker = best_profile.label
            return best_profile.label
        return self._last_speaker
