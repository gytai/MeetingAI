"""小美 TTS 语音合成链路单元测试（Edge 神经语音 / CosyVoice 原生 WebSocket / 工厂路由）。"""

import base64
import json
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from module_ai.providers.aliyun.cosyvoice_tts import (
    AliyunCosyVoiceTTSProvider,
    _derive_inference_ws_url,
)
from module_ai.providers.base import AIConfigBundle
from module_ai.providers.edge_tts_provider import (
    DEFAULT_EDGE_VOICE,
    EDGE_TTS_VOICES,
    EdgeNeuralTTSProvider,
    clean_tts_text,
    split_tts_sentences,
)
from module_ai.providers.factory import AIProviderFactory
from module_ai.providers.mock_providers import MockTTSProvider


# ---------------------------------------------------------------------------
# 文本清洗与智能切句
# ---------------------------------------------------------------------------


def test_clean_tts_text_strips_markdown_and_whitespace() -> None:
    raw = '## 会议结论\n\n- **预算**：控制在 `10 万` 以内\n* 上线前完成 __压测__\n'
    cleaned = clean_tts_text(raw)
    assert '#' not in cleaned
    assert '*' not in cleaned
    assert '`' not in cleaned
    assert '__' not in cleaned
    assert '\n' not in cleaned
    assert '  ' not in cleaned
    assert cleaned == cleaned.strip()
    assert cleaned.startswith('会议结论')
    assert '预算' in cleaned
    assert '10 万' in cleaned
    assert '压测' in cleaned
    assert clean_tts_text('   \n  ') == ''


def test_split_tts_sentences_strong_punctuation_merges_short_fragment() -> None:
    sentences, rest = split_tts_sentences('好的。今天我们来核对一下项目预算。接下来看排期')
    assert sentences == ['好的。今天我们来核对一下项目预算。']
    assert rest == '接下来看排期'


def test_split_tts_sentences_short_sentence_not_cut() -> None:
    sentences, rest = split_tts_sentences('嗯。')
    assert sentences == []
    assert rest == '嗯。'


def test_split_tts_sentences_newline_and_soft_comma_split() -> None:
    sentences, rest = split_tts_sentences('大家好呀我是小美同学\n第二段内容')
    assert sentences == ['大家好呀我是小美同学']
    assert rest == '第二段内容'

    long_text = (
        '我们先把项目预算和采购明细逐项核对清楚，'
        '然后再确认上线前的安全合规与压测排期安排，'
        '最后同步负责人'
    )
    sentences, rest = split_tts_sentences(long_text)
    assert len(sentences) == 1
    assert len(sentences[0]) >= 35
    assert sentences[0].endswith('，')
    assert rest == '最后同步负责人'


# ---------------------------------------------------------------------------
# Edge 神经语音
# ---------------------------------------------------------------------------


def _build_fake_edge_module(audio_chunks: tuple[bytes, ...] = (b'mp3-audio',)):
    calls: list[dict[str, str]] = []

    class _FakeCommunicate:
        def __init__(self, text: str, *, voice: str, rate: str, pitch: str) -> None:
            calls.append({'text': text, 'voice': voice, 'rate': rate, 'pitch': pitch})

        def stream(self):
            async def _gen():
                for chunk in audio_chunks:
                    yield {'type': 'audio', 'data': chunk}
                yield {'type': 'WordBoundary', 'offset': 0}

            return _gen()

    return SimpleNamespace(Communicate=_FakeCommunicate), calls


def test_edge_provider_voice_normalization_and_defaults() -> None:
    assert DEFAULT_EDGE_VOICE == 'zh-CN-XiaoxiaoNeural'
    assert DEFAULT_EDGE_VOICE in EDGE_TTS_VOICES
    assert EdgeNeuralTTSProvider(voice='cosyvoice-v3-flash:longxiaochun').voice == DEFAULT_EDGE_VOICE
    assert EdgeNeuralTTSProvider(voice='').voice == DEFAULT_EDGE_VOICE
    assert EdgeNeuralTTSProvider().rate == '+2%'
    assert EdgeNeuralTTSProvider().pitch == '+0Hz'


@pytest.mark.asyncio
async def test_edge_stream_synthesizes_sentences_with_mocked_communicate() -> None:
    fake_edge, calls = _build_fake_edge_module(audio_chunks=(b'\xff\xfbmp3',))
    provider = EdgeNeuralTTSProvider(voice='zh-CN-YunxiNeural', rate='+0%', pitch='+0Hz')

    async def _text_stream():
        yield '大家好，今天'
        yield '我们讨论一下项目预算。'
        yield '接下来看排期。'

    chunks = []
    with patch('module_ai.providers.edge_tts_provider.edge_tts', fake_edge):
        async for chunk in provider.synthesize_stream(_text_stream(), 'turn-edge'):
            chunks.append(chunk)

    assert [c.text for c in chunks] == ['大家好，今天我们讨论一下项目预算。', '接下来看排期。']
    assert all(c.audio_format == 'mp3' for c in chunks)
    assert all(base64.b64decode(c.audio_base64) == b'\xff\xfbmp3' for c in chunks)
    assert [c.is_end for c in chunks] == [False, True]
    assert calls[0]['voice'] == 'zh-CN-YunxiNeural'
    assert calls[0]['rate'] == '+0%'
    assert calls[0]['pitch'] == '+0Hz'


@pytest.mark.asyncio
async def test_edge_synthesize_text_failure_returns_browser_fallback() -> None:
    class _BoomCommunicate:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def stream(self):
            async def _gen():
                raise RuntimeError('network down')
                yield {}  # pragma: no cover

            return _gen()

    fake_edge = SimpleNamespace(Communicate=_BoomCommunicate)
    with patch('module_ai.providers.edge_tts_provider.edge_tts', fake_edge):
        audio_b64, audio_fmt = await EdgeNeuralTTSProvider().synthesize_text('测试文本')
    assert audio_b64 == ''
    assert audio_fmt == 'browser_tts'


# ---------------------------------------------------------------------------
# CosyVoice 原生 WebSocket 协议与自动兜底
# ---------------------------------------------------------------------------


class _FakeCosyWs:
    def __init__(self, recv_items: list[object]) -> None:
        self._recv_items = deque(recv_items)
        self.sent: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def send(self, data: str) -> None:
        self.sent.append(data)

    async def recv(self):
        if not self._recv_items:
            raise AssertionError('recv 调用次数超出预期')
        return self._recv_items.popleft()


def test_derive_inference_ws_url() -> None:
    assert (
        _derive_inference_ws_url('https://dashscope.aliyuncs.com/compatible-mode/v1')
        == 'wss://dashscope.aliyuncs.com/api-ws/v1/inference'
    )
    assert (
        _derive_inference_ws_url('http://dashscope.aliyuncs.com/compatible-mode/v1')
        == 'ws://dashscope.aliyuncs.com/api-ws/v1/inference'
    )
    assert _derive_inference_ws_url('') == 'wss://dashscope.aliyuncs.com/api-ws/v1/inference'


@pytest.mark.asyncio
async def test_cosyvoice_native_ws_protocol_flow() -> None:
    fake_ws = _FakeCosyWs(
        [
            json.dumps({'header': {'event': 'task-started', 'task_id': 't'}}),
            b'\xff\xfb\x90\x00',
            b'ID3-more-audio',
            json.dumps({'header': {'event': 'task-finished', 'task_id': 't'}}),
        ]
    )
    connect_mock = MagicMock(return_value=fake_ws)
    provider = AliyunCosyVoiceTTSProvider(
        api_key='sk-test',
        voice_spec='cosyvoice-v3-flash:longxiaochun',
        base_url='https://dashscope.aliyuncs.com/compatible-mode/v1',
    )

    with patch('module_ai.providers.aliyun.cosyvoice_tts.websockets.connect', connect_mock):
        audio = await provider._synthesize_cosyvoice_ws('你好呀我是小美同学')

    assert audio == b'\xff\xfb\x90\x00ID3-more-audio'
    assert connect_mock.call_args.args[0] == 'wss://dashscope.aliyuncs.com/api-ws/v1/inference'
    assert connect_mock.call_args.kwargs['additional_headers'] == {'Authorization': 'Bearer sk-test'}

    assert len(fake_ws.sent) == 3
    run_task = json.loads(fake_ws.sent[0])
    assert run_task['header']['action'] == 'run-task'
    assert run_task['header']['streaming'] == 'duplex'
    assert run_task['header']['task_id']
    assert run_task['payload']['task_group'] == 'audio'
    assert run_task['payload']['task'] == 'tts'
    assert run_task['payload']['function'] == 'SpeechSynthesizer'
    assert run_task['payload']['model'] == 'cosyvoice-v3-flash'
    assert run_task['payload']['parameters'] == {
        'text_type': 'PlainText',
        'voice': 'longxiaochun',
        'format': 'mp3',
        'sample_rate': 22050,
        'volume': 50,
        'rate': 1.0,
        'pitch': 1.0,
    }
    assert run_task['payload']['input'] == {}

    continue_task = json.loads(fake_ws.sent[1])
    assert continue_task['header']['action'] == 'continue-task'
    assert continue_task['payload']['input']['text'] == '你好呀我是小美同学'

    finish_task = json.loads(fake_ws.sent[2])
    assert finish_task['header']['action'] == 'finish-task'
    assert finish_task['payload']['input'] == {}


@pytest.mark.asyncio
async def test_cosyvoice_ws_task_failed_raises_runtime_error() -> None:
    fake_ws = _FakeCosyWs(
        [
            json.dumps(
                {
                    'header': {
                        'event': 'task-failed',
                        'error_code': 'InvalidParameter',
                        'error_message': 'Invalid voice',
                    }
                }
            )
        ]
    )
    provider = AliyunCosyVoiceTTSProvider(api_key='sk-test')
    with (
        patch('module_ai.providers.aliyun.cosyvoice_tts.websockets.connect', MagicMock(return_value=fake_ws)),
        pytest.raises(RuntimeError, match='Invalid voice'),
    ):
        await provider._synthesize_cosyvoice_ws('你好')


@pytest.mark.asyncio
async def test_cosyvoice_failure_falls_back_to_edge_mp3() -> None:
    provider = AliyunCosyVoiceTTSProvider(
        api_key='sk-test',
        voice_spec='cosyvoice-v3-flash:longxiaochun',
        fallback_edge_voice='zh-CN-XiaoyiNeural',
    )
    fake_edge, calls = _build_fake_edge_module(audio_chunks=(b'mp3-from-edge',))

    with (
        patch.object(provider, '_synthesize_cosyvoice_ws', AsyncMock(side_effect=RuntimeError('ws timeout'))),
        patch('module_ai.providers.edge_tts_provider.edge_tts', fake_edge),
    ):
        audio_b64, audio_fmt, actual_provider, detail = await provider.synthesize_with_fallback(
            '**你好**，我是小美同学'
        )

    assert audio_fmt == 'mp3'
    assert actual_provider == 'edge_tts'
    assert base64.b64decode(audio_b64) == b'mp3-from-edge'
    assert 'Edge' in detail
    assert '兜底' in detail
    assert calls[0]['text'] == '你好，我是小美同学'
    assert calls[0]['voice'] == 'zh-CN-XiaoyiNeural'


@pytest.mark.asyncio
async def test_cosyvoice_missing_api_key_skips_ws_and_uses_edge() -> None:
    provider = AliyunCosyVoiceTTSProvider(api_key='')
    fake_edge, calls = _build_fake_edge_module(audio_chunks=(b'edge-only',))
    mock_ws = AsyncMock()
    with (
        patch.object(provider, '_synthesize_cosyvoice_ws', mock_ws),
        patch('module_ai.providers.edge_tts_provider.edge_tts', fake_edge),
    ):
        audio_b64, audio_fmt, actual_provider, detail = await provider.synthesize_with_fallback('试听一下')

    assert mock_ws.await_count == 0
    assert audio_fmt == 'mp3'
    assert actual_provider == 'edge_tts'
    assert base64.b64decode(audio_b64) == b'edge-only'
    assert '未配置' in detail
    assert calls[0]['text'] == '试听一下'


@pytest.mark.asyncio
async def test_cosyvoice_and_edge_both_fail_returns_browser_tts() -> None:
    provider = AliyunCosyVoiceTTSProvider(api_key='sk-test')
    with (
        patch.object(provider, '_synthesize_cosyvoice_ws', AsyncMock(side_effect=RuntimeError('down'))),
        patch('module_ai.providers.edge_tts_provider.edge_tts', None),
    ):
        audio_b64, audio_fmt, actual_provider, detail = await provider.synthesize_with_fallback('你好呀')
    assert audio_b64 == ''
    assert audio_fmt == 'browser_tts'
    assert actual_provider == 'browser_tts'
    assert '浏览器' in detail


@pytest.mark.asyncio
async def test_cosyvoice_stream_uses_edge_fallback_mp3_chunks() -> None:
    provider = AliyunCosyVoiceTTSProvider(api_key='sk-test')
    fake_edge, _ = _build_fake_edge_module(audio_chunks=(b'mp3-chunk',))

    async def _text_stream():
        yield '今天我们来核对一下预算。'
        yield '接下来看上线排期。'

    chunks = []
    with (
        patch.object(provider, '_synthesize_cosyvoice_ws', AsyncMock(side_effect=RuntimeError('down'))),
        patch('module_ai.providers.edge_tts_provider.edge_tts', fake_edge),
    ):
        async for chunk in provider.synthesize_stream(_text_stream(), 'turn-1'):
            chunks.append(chunk)

    spoken = [c for c in chunks if c.text]
    assert len(spoken) == 2
    assert all(c.audio_format == 'mp3' and c.audio_base64 for c in spoken)
    assert all(c.audio_format != 'browser_tts' for c in spoken)
    assert chunks[-1].is_end is True


# ---------------------------------------------------------------------------
# AIProviderFactory 路由与试听接口
# ---------------------------------------------------------------------------


def _fake_db() -> MagicMock:
    return MagicMock()


def test_get_tts_routes_edge_even_without_key_in_auto_mode() -> None:
    cfg = AIConfigBundle(
        mode='auto',
        effective_mode='mock',
        llm_api_key='',
        tts_provider='edge_tts',
        tts_voice='zh-CN-XiaoyiNeural',
    )
    provider = AIProviderFactory.get_tts(cfg)
    assert isinstance(provider, EdgeNeuralTTSProvider)
    assert provider.voice == 'zh-CN-XiaoyiNeural'


def test_get_tts_mock_browser_and_cosyvoice_routes() -> None:
    mock_cfg = AIConfigBundle(mode='mock', effective_mode='mock', tts_provider='edge_tts')
    assert isinstance(AIProviderFactory.get_tts(mock_cfg), MockTTSProvider)

    browser_cfg = AIConfigBundle(
        mode='cloud', effective_mode='cloud', llm_api_key='sk-test', tts_provider='browser_tts'
    )
    assert isinstance(AIProviderFactory.get_tts(browser_cfg), MockTTSProvider)

    cosy_cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        llm_api_key='sk-test',
        tts_provider='aliyun_cosyvoice',
        tts_voice='cosyvoice-v3-flash:longxiaochun',
        llm_base_url='http://dashscope.aliyuncs.com/compatible-mode/v1',
    )
    provider = AIProviderFactory.get_tts(cosy_cfg)
    assert isinstance(provider, AliyunCosyVoiceTTSProvider)
    assert provider.base_url == 'http://dashscope.aliyuncs.com/compatible-mode/v1'


@pytest.mark.asyncio
async def test_preview_tts_browser_branch_structure() -> None:
    cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        tts_provider='browser_tts',
        tts_voice='cosyvoice-v3-flash:longxiaochun',
    )
    with patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)):
        res = await AIProviderFactory.preview_tts(_fake_db())

    assert res['ok'] is True
    assert res['requestedProvider'] == 'browser_tts'
    assert res['actualProvider'] == 'browser_tts'
    assert res['audioFormat'] == 'browser_tts'
    assert res['audioBase64'] == ''
    assert res['voice'] == 'cosyvoice-v3-flash:longxiaochun'
    assert res['latencyMs'] == 0
    assert res['fallbackUsed'] is False
    assert '浏览器' in res['message']


@pytest.mark.asyncio
async def test_preview_tts_edge_branch_returns_mp3_and_truncates_sample() -> None:
    cfg = AIConfigBundle(
        mode='auto',
        effective_mode='mock',
        tts_provider='edge_tts',
        tts_voice='zh-CN-XiaoyiNeural',
    )
    mock_synth = AsyncMock(return_value=(base64.b64encode(b'mp3').decode(), 'mp3'))
    long_sample = '测' * 150
    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch('module_ai.providers.factory.EdgeNeuralTTSProvider.synthesize_text', mock_synth),
    ):
        res = await AIProviderFactory.preview_tts(_fake_db(), sample_text=long_sample)

    assert res['ok'] is True
    assert res['requestedProvider'] == 'edge_tts'
    assert res['actualProvider'] == 'edge_tts'
    assert res['audioFormat'] == 'mp3'
    assert base64.b64decode(res['audioBase64']) == b'mp3'
    assert res['fallbackUsed'] is False
    assert res['latencyMs'] >= 0
    assert mock_synth.await_args.args[0] == '测' * 120


@pytest.mark.asyncio
async def test_preview_tts_cosyvoice_fallback_marks_fallback_used() -> None:
    cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        llm_api_key='sk-test',
        tts_provider='aliyun_cosyvoice',
        tts_voice='cosyvoice-v3-flash:longxiaochun',
    )
    mock_fallback = AsyncMock(
        return_value=(
            base64.b64encode(b'edge-mp3').decode(),
            'mp3',
            'edge_tts',
            '云端 CosyVoice 不可用（timeout），已自动切换 Edge 神经语音兜底',
        )
    )
    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch(
            'module_ai.providers.factory.AliyunCosyVoiceTTSProvider.synthesize_with_fallback',
            mock_fallback,
        ),
    ):
        res = await AIProviderFactory.preview_tts(_fake_db())

    assert res['ok'] is True
    assert res['requestedProvider'] == 'aliyun_cosyvoice'
    assert res['actualProvider'] == 'edge_tts'
    assert res['fallbackUsed'] is True
    assert res['audioFormat'] == 'mp3'
    assert base64.b64decode(res['audioBase64']) == b'edge-mp3'
    assert 'Edge' in res['message']
    mock_fallback.assert_awaited_once_with(AIProviderFactory._DEFAULT_TTS_PREVIEW_TEXT)


@pytest.mark.asyncio
async def test_preview_tts_cosyvoice_success_not_fallback() -> None:
    cfg = AIConfigBundle(
        mode='cloud',
        effective_mode='cloud',
        llm_api_key='sk-test',
        tts_provider='aliyun_cosyvoice',
        tts_voice='cosyvoice-v3-flash:longxiaochun',
    )
    mock_fallback = AsyncMock(
        return_value=(
            base64.b64encode(b'cosy-mp3').decode(),
            'mp3',
            'aliyun_cosyvoice',
            '阿里云 CosyVoice 合成成功',
        )
    )
    with (
        patch.object(AIProviderFactory, 'load_config', AsyncMock(return_value=cfg)),
        patch(
            'module_ai.providers.factory.AliyunCosyVoiceTTSProvider.synthesize_with_fallback',
            mock_fallback,
        ),
    ):
        res = await AIProviderFactory.preview_tts(_fake_db())

    assert res['ok'] is True
    assert res['actualProvider'] == 'aliyun_cosyvoice'
    assert res['fallbackUsed'] is False
    assert res['audioFormat'] == 'mp3'
    assert base64.b64decode(res['audioBase64']) == b'cosy-mp3'
