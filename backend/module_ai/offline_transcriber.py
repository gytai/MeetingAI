"""
离线/留存录音存储工具与离线语音转写器（OfflineTranscriber）。

职责：
1. 统一管理会议录音段（在线留存 WAV & 离线导入音频）的落盘路径与安全路径校验；
2. 利用 WAV 原生解析或 `ffprobe` 提取音频时长；
3. 利用 `ffmpeg` 将常见音频格式（mp3/m4a/wav/webm/ogg/flac/aac/mp4 等）解码为 16kHz 16-bit mono PCM；
4. 调用当前已配置的云端 ASR（或 mock 演示引擎）完成离线分段转写与声纹说话人区分。
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import shutil
import uuid
import wave
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from config.env import UploadConfig
from module_ai.providers.aliyun.paraformer_asr import AliyunParaformerASRProvider
from module_ai.providers.base import TranscriptChunk
from module_ai.providers.factory import AIProviderFactory
from module_ai.speaker_diarizer import RealtimeSpeakerDiarizer
from module_ai.transcript_merger import merge_transcript_chunks
from utils.log_util import logger

ALLOWED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {'.wav', '.mp3', '.m4a', '.webm', '.ogg', '.flac', '.aac', '.mp4', '.amr', '.opus', '.wma'}
)

_EXT_MIME_MAP: dict[str, str] = {
    '.wav': 'audio/wav',
    '.mp3': 'audio/mpeg',
    '.m4a': 'audio/mp4',
    '.mp4': 'audio/mp4',
    '.webm': 'audio/webm',
    '.ogg': 'audio/ogg',
    '.opus': 'audio/ogg',
    '.flac': 'audio/flac',
    '.aac': 'audio/aac',
    '.amr': 'audio/amr',
    '.wma': 'audio/x-ms-wma',
}


def get_recordings_root_dir() -> Path:
    """获取并确保会议录音根目录存在（落于私有上传目录下）。"""
    root = Path(UploadConfig.PRIVATE_UPLOAD_PATH).resolve() / 'meeting_recordings'
    root.mkdir(parents=True, exist_ok=True)
    return root


def allocate_recording_path(meeting_id: int, ext: str = '.wav') -> tuple[str, Path]:
    """为指定会议分配唯一录音文件相对路径与绝对路径。"""
    norm_ext = (ext or '.wav').lower()
    if not norm_ext.startswith('.'):
        norm_ext = f'.{norm_ext}'
    if norm_ext not in ALLOWED_AUDIO_EXTENSIONS:
        norm_ext = '.wav'
    root = get_recordings_root_dir()
    meeting_dir = root / str(meeting_id)
    meeting_dir.mkdir(parents=True, exist_ok=True)
    filename = f'{uuid.uuid4().hex}{norm_ext}'
    abs_path = meeting_dir / filename
    rel_path = f'meeting_recordings/{meeting_id}/{filename}'
    return rel_path, abs_path


def resolve_recording_path(relative_path: str) -> Path:
    """将数据库中的相对路径安全解析为绝对路径，严格防止路径穿越。"""
    clean = (relative_path or '').strip().lstrip('/')
    if not clean:
        raise ValueError('录音文件路径为空')
    base = Path(UploadConfig.PRIVATE_UPLOAD_PATH).resolve()
    target = (base / clean).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError('非法录音文件路径') from exc
    return target


def guess_audio_mime(filename: str, fallback: str = 'audio/wav') -> str:
    ext = Path(filename or '').suffix.lower()
    if ext in _EXT_MIME_MAP:
        return _EXT_MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(filename or '')
    return guessed or fallback


def _probe_wav_duration_ms(file_path: Path) -> int | None:
    try:
        with wave.open(str(file_path), 'rb') as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate > 0:
                return int(frames * 1000 / rate)
    except Exception:
        return None
    return None


async def probe_audio_duration_ms(file_path: Path) -> int:
    """探测音频文件时长（毫秒），优先 WAV 头解析，其次调用 ffprobe。"""
    if not file_path.is_file():
        return 0
    if file_path.suffix.lower() == '.wav':
        wav_ms = _probe_wav_duration_ms(file_path)
        if wav_ms is not None:
            return max(0, wav_ms)

    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        return 0
    try:
        proc = await asyncio.create_subprocess_exec(
            ffprobe,
            '-v',
            'quiet',
            '-print_format',
            'json',
            '-show_format',
            str(file_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=15.0)
        if proc.returncode == 0 and stdout:
            info = json.loads(stdout.decode('utf-8', errors='ignore'))
            dur = float((info.get('format') or {}).get('duration') or 0.0)
            if dur > 0:
                return int(dur * 1000)
    except Exception as exc:
        logger.debug(f'ffprobe 读取音频时长失败 ({file_path.name}): {exc}')
    return 0


def _read_native_16k_wav(file_path: Path, sample_rate: int = 16000) -> bytes | None:
    try:
        with wave.open(str(file_path), 'rb') as wf:
            if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == sample_rate:
                return wf.readframes(wf.getnframes())
    except Exception:
        return None
    return None


async def decode_audio_to_pcm16(file_path: Path, sample_rate: int = 16000) -> bytes:
    """将音频文件解码为 16kHz 16-bit mono little-endian PCM 字节流。"""
    if not file_path.is_file():
        raise FileNotFoundError(f'录音文件不存在：{file_path.name}')

    if file_path.suffix.lower() == '.wav':
        native_pcm = _read_native_16k_wav(file_path, sample_rate=sample_rate)
        if native_pcm is not None:
            return native_pcm

    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('系统未安装 ffmpeg，无法解码非 16kHz WAV 音频文件')

    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        '-v',
        'error',
        '-i',
        str(file_path),
        '-f',
        's16le',
        '-acodec',
        'pcm_s16le',
        '-ac',
        '1',
        '-ar',
        str(sample_rate),
        'pipe:1',
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180.0)
    if proc.returncode != 0:
        err_detail = stderr.decode('utf-8', errors='ignore').strip()[:200]
        raise RuntimeError(f'音频转码失败（ffmpeg）：{err_detail or "文件格式不受支持或已损坏"}')
    return stdout


def _build_mock_offline_chunks(title: str, duration_ms: int, time_offset_ms: int) -> list[TranscriptChunk]:
    """在本地 mock 演示模式下为离线录音产出可验收的模拟逐字稿。"""
    label = Path(title or '会议录音').stem[:40]
    dur = max(6000, duration_ms or 12000)
    step = dur // 3
    samples = [
        ('说话人 1', f'【离线录音转写：{label}】我们先回顾一下本次会议的核心目标与当前进展。'),
        ('说话人 2', f'围绕「{label}」的关键事项，建议明确项目排期、预算控制和风险验收节点。'),
        ('说话人 1', '好的，那就按这个方案推进，请各位负责人在会后落实对应行动项并同步进展。'),
    ]
    result: list[TranscriptChunk] = []
    for idx, (speaker, text) in enumerate(samples):
        start = time_offset_ms + idx * step
        end = time_offset_ms + min(dur, (idx + 1) * step)
        result.append(
            TranscriptChunk(
                speaker_label=speaker,
                content=text,
                start_ms=start,
                end_ms=max(start + 500, end),
                is_final=True,
                confidence=0.95,
                source_type='offline',
            )
        )
    return result


class OfflineTranscriber:
    """离线/留存音频转写引擎。"""

    @classmethod
    async def transcribe_file(
        cls,
        db: AsyncSession,
        file_path: Path,
        *,
        title: str = '',
        duration_ms: int = 0,
        diarizer: RealtimeSpeakerDiarizer | None = None,
        time_offset_ms: int = 0,
    ) -> list[TranscriptChunk]:
        """
        将单个录音文件转写为定稿逐字稿片段列表。

        - `mock` 模式：返回基于录音名称和时长的演示逐字稿；
        - `cloud` 模式：通过 ffmpeg 解码并送入云端 ASR，云端不可达或失败时抛出 RuntimeError。
        """
        cfg = await AIProviderFactory.load_config(db)
        if cfg.effective_mode == 'mock' or cfg.asr_provider == 'mock':
            return _build_mock_offline_chunks(title or file_path.name, duration_ms, time_offset_ms)

        if not cfg.llm_api_key:
            raise RuntimeError('当前为云端模式但未配置语音识别 API Key，语音服务不可达')

        pcm_bytes = await decode_audio_to_pcm16(file_path, sample_rate=16000)
        if len(pcm_bytes) < 3200:
            return []

        provider = AliyunParaformerASRProvider(
            api_key=cfg.llm_api_key,
            model=cfg.asr_model,
            base_url=cfg.llm_base_url,
        )
        raw_chunks = await provider.transcribe_pcm_bytes(
            pcm_bytes,
            sample_rate=16000,
            diarizer=diarizer,
        )
        shifted: list[TranscriptChunk] = []
        for ch in raw_chunks:
            shifted.append(
                TranscriptChunk(
                    speaker_label=ch.speaker_label,
                    content=ch.content,
                    start_ms=max(0, ch.start_ms + time_offset_ms),
                    end_ms=max(ch.start_ms + time_offset_ms, ch.end_ms + time_offset_ms),
                    is_final=True,
                    confidence=ch.confidence,
                    source_type='offline',
                )
            )
        return merge_transcript_chunks(shifted)
