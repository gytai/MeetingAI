"""阿里云百炼（DashScope）ASR / TTS 适配器。"""

from module_ai.providers.aliyun.cosyvoice_tts import AliyunCosyVoiceTTSProvider
from module_ai.providers.aliyun.paraformer_asr import AliyunParaformerASRProvider

__all__ = [
    'AliyunCosyVoiceTTSProvider',
    'AliyunParaformerASRProvider',
]
