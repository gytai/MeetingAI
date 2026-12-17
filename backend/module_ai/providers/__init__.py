"""可插拔 AI 能力供应商（标准插座与各厂商适配器）。"""

from module_ai.providers.base import (
    AIConfigBundle,
    BaseASRProvider,
    BaseLLMProvider,
    BaseTTSProvider,
    TranscriptChunk,
    TTSChunk,
)

__all__ = [
    'AIConfigBundle',
    'BaseASRProvider',
    'BaseLLMProvider',
    'BaseTTSProvider',
    'TTSChunk',
    'TranscriptChunk',
]
