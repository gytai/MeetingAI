"""
AI 能力可插拔抽象基类与统一数据结构定义。

核心业务层（fast_brain / slow_brain / minutes_generator / session_manager）
仅依赖此处的抽象接口，可零改动切换阿里云百炼、DeepSeek、火山方舟、OpenAI、本地模型或 Mock 演示引擎。
"""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class AIConfigBundle:
    """从 `sys_config` 加载并解析后的 AI 引擎与飞书联动配置包。"""

    mode: str = 'auto'  # auto | mock | cloud
    effective_mode: str = 'mock'  # mock | cloud
    llm_provider: str = 'openai_compat'
    llm_base_url: str = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    llm_api_key: str = ''
    llm_fast_model: str = 'qwen-turbo'
    llm_strong_model: str = 'qwen-plus'
    llm_fallback_model: str = 'qwen-turbo'
    asr_provider: str = 'aliyun_paraformer'
    asr_model: str = 'paraformer-realtime-v2'
    tts_provider: str = 'aliyun_cosyvoice'
    tts_voice: str = 'cosyvoice-v3-flash:longxiaochun'
    slow_brain_interval: int = 8
    slow_brain_threshold: int = 8
    slow_brain_cooldown: int = 180
    followup_window: int = 10
    feishu_mode: str = 'mock'  # mock | real | webhook
    feishu_app_id: str = ''
    feishu_app_secret: str = ''
    feishu_default_chat_id: str = 'oc_demo_product_group'
    feishu_webhook_url: str = ''
    feishu_webhook_secret: str = ''


@dataclass(slots=True)
class TranscriptChunk:
    """流式语音识别产出的单条字幕片段（支持临时句与定稿句）。"""

    speaker_label: str = 'Speaker_1'
    content: str = ''
    start_ms: int = 0
    end_ms: int = 0
    is_final: bool = True
    confidence: float = 0.98
    source_type: str = 'realtime'
    # 内部标记：本片段拥有独立的 VAD 语音起点（speech_started）边界。
    # 实时入库时用于阻止“已句号结束的完整句”被下一条定稿再次合并，
    # 保证每个独立发言各自持久化与广播；无此标记的碎片仍按原规则拼接。
    has_speech_start: bool = False


@dataclass(slots=True)
class TTSChunk:
    """流式语音合成产出的单个播报切片（含口型振幅与字符偏移区间）。"""

    turn_id: str
    seq: int
    text: str
    audio_base64: str = ''
    audio_format: str = 'browser_tts'  # mp3 | pcm | browser_tts
    duration_ms: int = 0
    lip_sync_levels: list[float] = field(default_factory=list)
    char_start: int = 0
    char_end: int = 0
    is_end: bool = False

    def to_ws_payload(self) -> dict[str, Any]:
        """转换为 WebSocket 下行 `TTS_AUDIO` 协议载荷（camelCase）。"""
        return {
            'turnId': self.turn_id,
            'seq': self.seq,
            'text': self.text,
            'audioBase64': self.audio_base64,
            'audioFormat': self.audio_format,
            'durationMs': self.duration_ms,
            'lipSyncLevels': self.lip_sync_levels,
            'charStart': self.char_start,
            'charEnd': self.char_end,
            'isEnd': self.is_end,
        }


class BaseASRProvider(ABC):
    """流式实时语音识别抽象基类。"""

    @abstractmethod
    async def stream_transcribe(
        self,
        audio_queue: asyncio.Queue[bytes | None],
        sample_rate: int = 16000,
        known_speakers: list[Any] | None = None,
        *,
        origin_wall_ms: int | None = None,
    ) -> AsyncIterator[TranscriptChunk]:
        """
        持续消费 16kHz PCM 音频队列并异步产出转写片段；收到 None 哨兵时结束。

        :param audio_queue: 原始 PCM 字节流队列（None 表示流结束）
        :param sample_rate: 采样率（默认 16000）
        :param known_speakers: 本场参会人声纹锚点（KnownSpeakerProfile 列表，可选）
        :param origin_wall_ms: 相对时间基准的墙钟毫秒时间戳（通常为会议真实开始时刻）；
            为 None 时由实现回退到建流时刻，晚开麦与重连会导致相对时间漂移
        """
        if False:  # pragma: no cover - 声明异步生成器签名
            yield TranscriptChunk()


class BaseLLMProvider(ABC):
    """大语言模型统一抽象基类（支持 JSON 结构化输出与流式对话输出）。"""

    @abstractmethod
    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """
        调用大模型并返回解析后的 JSON 字典。

        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 采样温度
        :return: 解析后的 JSON 对象
        """

    @abstractmethod
    async def chat_stream(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
    ) -> AsyncIterator[str]:
        """
        流式调用大模型，逐段产出纯文本增量。

        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 采样温度
        """
        if False:  # pragma: no cover - 声明异步生成器签名
            yield ''


class BaseTTSProvider(ABC):
    """流式语音合成抽象基类。"""

    @abstractmethod
    async def synthesize_stream(
        self,
        text_stream: AsyncIterator[str],
        turn_id: str,
    ) -> AsyncIterator[TTSChunk]:
        """
        消费大模型流式文本，按句切分并流式产出音频切片与口型参数。

        :param text_stream: 文本增量异步迭代器
        :param turn_id: 本轮对话唯一标识
        """
        if False:  # pragma: no cover - 声明异步生成器签名
            yield TTSChunk(turn_id=turn_id, seq=0, text='')
