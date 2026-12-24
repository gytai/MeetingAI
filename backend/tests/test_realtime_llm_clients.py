"""仅在本地构造客户端，不向外部服务发送请求。"""

from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from module_ai.providers.base import AIConfigBundle
from module_ai.providers.factory import AIProviderFactory, RealtimeLLMClients
from module_ai.providers.llm_openai_compat import OpenAICompatLLMProvider
from module_ai.providers.mock_providers import MockLLMProvider


def _cloud_config() -> AIConfigBundle:
    return AIConfigBundle(effective_mode='cloud', llm_base_url='https://test.invalid/v1', llm_api_key='dummy')


@pytest.mark.asyncio
async def test_reuse_is_scoped_to_meeting_and_role() -> None:
    cfg = _cloud_config()
    room = RealtimeLLMClients()
    other_room = RealtimeLLMClients()
    async with room.acquire(cfg, 'fast') as fast:
        assert isinstance(fast, OpenAICompatLLMProvider)
        assert (fast.model, fast.timeout_seconds) == (cfg.llm_fast_model, 30.0)
    async with room.acquire(replace(cfg, tts_voice='other')) as reused:
        assert reused is fast
    async with room.acquire(cfg, 'strong') as strong:
        assert isinstance(strong, OpenAICompatLLMProvider)
        assert (strong.model, strong.timeout_seconds) == (cfg.llm_strong_model, 300.0)
        assert strong is not fast
    async with other_room.acquire(cfg) as separate:
        assert isinstance(separate, OpenAICompatLLMProvider)
        assert separate is not fast

    await room.aclose()
    assert fast._client.is_closed()
    assert strong._client.is_closed()
    assert not separate._client.is_closed()
    await other_room.aclose()


@pytest.mark.asyncio
async def test_config_change_does_not_close_an_active_stream() -> None:
    cfg = _cloud_config()
    room = RealtimeLLMClients()
    async with room.acquire(cfg) as original:
        assert isinstance(original, OpenAICompatLLMProvider)
        cfg.llm_api_key = 'rotated-dummy'
        async with room.acquire(cfg) as rotated:
            assert isinstance(rotated, OpenAICompatLLMProvider)
            assert rotated is not original
        assert not original._client.is_closed()
    assert original._client.is_closed()

    cfg.llm_fast_model = 'updated'
    async with room.acquire(cfg) as updated:
        assert isinstance(updated, OpenAICompatLLMProvider)
        assert rotated._client.is_closed()
        assert updated.model == cfg.llm_fast_model
    async with room.acquire(AIConfigBundle()) as offline:
        assert isinstance(offline, MockLLMProvider)
        assert updated._client.is_closed()
    await room.aclose()


@pytest.mark.asyncio
async def test_disconnect_and_reconnect_while_an_old_turn_is_finishing() -> None:
    cfg = _cloud_config()
    room = RealtimeLLMClients()
    async with room.acquire(cfg) as old:
        assert isinstance(old, OpenAICompatLLMProvider)
        await room.aclose()
        async with room.acquire(cfg) as new:
            assert isinstance(new, OpenAICompatLLMProvider)
            assert new is not old
            assert not old._client.is_closed()
    assert old._client.is_closed()
    assert not new._client.is_closed()
    await room.aclose()
    await room.aclose()
    assert new._client.is_closed()


@pytest.mark.asyncio
@pytest.mark.parametrize(('stored', 'effective'), [(None, 8), ('25', 8), ('invalid', 8), ('6', 6), ('1', 5)])
async def test_slow_inspection_interval_preserves_shorter_settings(stored: str | None, effective: int) -> None:
    db = AsyncMock(spec=AsyncSession)
    rows = [] if stored is None else [('meeting.ai.slow_brain.interval', stored)]
    db.execute.return_value = Mock(all=Mock(return_value=rows))
    cfg = await AIProviderFactory.load_config(db)
    assert cfg.slow_brain_interval == effective
