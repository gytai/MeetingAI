"""实时 ASR 非致命竞态错误过滤与转写自愈状态测试。"""

import asyncio
import json
from unittest.mock import patch

import pytest

from module_ai.providers.aliyun.paraformer_asr import (
    AliyunParaformerASRProvider,
    _is_benign_realtime_error,
)


def test_benign_realtime_asr_error_classification():
    assert (
        _is_benign_realtime_error(
            {'type': 'error', 'error': {'message': 'Conversation has no active response.'}}
        )
        is True
    )
    assert (
        _is_benign_realtime_error(
            {'type': 'error', 'error': {'code': 'response_cancel_not_active', 'message': 'cancel failed'}}
        )
        is True
    )
    assert (
        _is_benign_realtime_error(
            {'type': 'error', 'error': {'code': 'input_audio_buffer_commit_empty', 'message': 'buffer too small'}}
        )
        is True
    )
    assert (
        _is_benign_realtime_error(
            {'type': 'error', 'error': {'code': 'invalid_api_key', 'message': 'Invalid API key provided'}}
        )
        is False
    )


@pytest.mark.asyncio
async def test_realtime_asr_ignores_no_active_response_and_recovers_on_transcript():
    events = [
        json.dumps({'type': 'session.updated'}),
        json.dumps({'type': 'error', 'error': {'message': 'Conversation has no active response.'}}),
        json.dumps({'type': 'error', 'error': {'code': 'rate_limit', 'message': 'Transient overload'}}),
        json.dumps({'type': 'conversation.item.input_audio_transcription.delta', 'text': '你好'}),
        json.dumps({'type': 'conversation.item.input_audio_transcription.completed', 'transcript': '你好世界'}),
    ]

    class _FakeWs:
        def __init__(self) -> None:
            self._idx = 0
            self.sent: list[str] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def recv(self) -> str:
            return json.dumps({'type': 'session.created'})

        async def send(self, data: str) -> None:
            self.sent.append(data)

        def __aiter__(self):
            return self

        async def __anext__(self) -> str:
            if self._idx >= len(events):
                raise StopAsyncIteration
            val = events[self._idx]
            self._idx += 1
            return val

    statuses: list[tuple[bool, str]] = []

    async def _on_status(available: bool, reason: str) -> None:
        statuses.append((available, reason))

    provider = AliyunParaformerASRProvider(
        api_key='sk-test',
        on_status_change=_on_status,
    )
    audio_q: asyncio.Queue[bytes | None] = asyncio.Queue()
    await audio_q.put(b'\x00\x01' * 1600)
    await audio_q.put(None)

    chunks = []
    with patch('module_ai.providers.aliyun.paraformer_asr.websockets.connect', return_value=_FakeWs()):
        async for chunk in provider.stream_transcribe(audio_q, sample_rate=16000):
            chunks.append(chunk)

    assert [c.content for c in chunks] == ['你好', '你好世界']
    # 状态序列：建连成功 -> 忽略 no active response -> 真正错误降级 -> 收到实时字幕自动恢复
    assert [flag for flag, _ in statuses] == [True, False, True]
    assert 'Transient overload' in statuses[1][1]
