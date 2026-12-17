"""
通用 OpenAI 兼容协议大模型适配器。

支持阿里云百炼 Qwen / DeepSeek / 火山方舟 / OpenAI / 本地 vLLM & Ollama，
内置主模型异常自动降级到 `fallback_model` 与 JSON 容错提取。
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from module_ai.providers.base import BaseLLMProvider
from utils.log_util import logger

_JSON_FENCE_RE = re.compile(r'```(?:json)?\s*([\s\S]*?)```', re.IGNORECASE)


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """
    从大模型原始输出中容错提取并解析 JSON 对象。

    支持：
    1. 纯合法 JSON 字符串；
    2. 包裹在 ```json ... ``` 中的 JSON；
    3. 前后夹杂少量说明文字时截取最外层 `{ ... }`。

    :param raw_text: 模型原始输出文本
    :return: 解析后的字典
    :raises ValueError: 无法解析出合法 JSON 字典
    """
    text = (raw_text or '').strip()
    if not text:
        raise ValueError('大模型返回空内容，无法解析 JSON')

    # 1. 直接尝试解析
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. 尝试提取 markdown 代码块
    fence_match = _JSON_FENCE_RE.search(text)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # 3. 截取首尾大括号区间
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end > start:
        candidate = text[start : end + 1]
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            raise ValueError(f'JSON 解析失败: {exc}') from exc

    raise ValueError(f'响应中未找到有效 JSON 对象: {text[:160]}')


class OpenAICompatLLMProvider(BaseLLMProvider):
    """基于 `openai.AsyncOpenAI` 的通用兼容协议大模型客户端。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        fallback_model: str = '',
        timeout_seconds: float = 45.0,
    ) -> None:
        self.base_url = base_url.strip() or 'https://dashscope.aliyuncs.com/compatible-mode/v1'
        self.api_key = api_key.strip()
        self.model = model.strip() or 'qwen-turbo'
        self.fallback_model = (fallback_model or '').strip()
        self.timeout_seconds = timeout_seconds
        self._client = AsyncOpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=self.timeout_seconds,
            max_retries=1,
        )

    async def _request_json_with_model(
        self,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> dict[str, Any]:
        messages = [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ]
        kwargs: dict[str, Any] = {
            'model': model_name,
            'messages': messages,
            'response_format': {'type': 'json_object'},
        }
        # 部分路由/推理模型（如 auto / o1 / deepseek-reasoner）不支持 temperature 参数
        if model_name.strip().lower() not in {'auto', 'deepseek-reasoner'}:
            kwargs['temperature'] = temperature

        try:
            resp = await self._client.chat.completions.create(**kwargs)  # type: ignore[arg-type]
        except Exception as exc:
            err_msg = str(exc).lower()
            retried_kwargs = dict(kwargs)
            changed = False
            if 'temperature' in err_msg and 'temperature' in retried_kwargs:
                retried_kwargs.pop('temperature', None)
                changed = True
            if ('response_format' in err_msg or 'json_object' in err_msg) and 'response_format' in retried_kwargs:
                retried_kwargs.pop('response_format', None)
                changed = True
            if changed:
                resp = await self._client.chat.completions.create(**retried_kwargs)  # type: ignore[arg-type]
            else:
                raise

        content = ''
        if resp.choices and resp.choices[0].message:
            content = resp.choices[0].message.content or ''
        return extract_json_object(content)

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        try:
            return await self._request_json_with_model(self.model, system_prompt, user_prompt, temperature)
        except asyncio.CancelledError:
            raise
        except Exception as primary_exc:
            if self.fallback_model and self.fallback_model != self.model:
                logger.warning(
                    f'主模型 {self.model} JSON 调用异常({type(primary_exc).__name__}: {primary_exc})，'
                    f'自动降级至备用模型 {self.fallback_model}'
                )
                return await self._request_json_with_model(
                    self.fallback_model, system_prompt, user_prompt, temperature
                )
            raise

    async def _stream_with_model(
        self,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> AsyncIterator[str]:
        messages = [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ]
        kwargs: dict[str, Any] = {
            'model': model_name,
            'messages': messages,
            'stream': True,
        }
        if model_name.strip().lower() not in {'auto', 'deepseek-reasoner'}:
            kwargs['temperature'] = temperature

        try:
            stream = await self._client.chat.completions.create(**kwargs)  # type: ignore[arg-type]
        except Exception as exc:
            if 'temperature' in str(exc).lower() and 'temperature' in kwargs:
                kwargs.pop('temperature', None)
                stream = await self._client.chat.completions.create(**kwargs)  # type: ignore[arg-type]
            else:
                raise
        try:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta and delta.content:
                    yield delta.content
        finally:
            close_fn = getattr(stream, 'close', None)
            if callable(close_fn):
                try:
                    maybe_coro = close_fn()
                    if asyncio.iscoroutine(maybe_coro):
                        await maybe_coro
                except Exception:
                    pass

    async def chat_stream(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
    ) -> AsyncIterator[str]:
        emitted_any = False
        try:
            async for piece in self._stream_with_model(self.model, system_prompt, user_prompt, temperature):
                emitted_any = True
                yield piece
        except asyncio.CancelledError:
            raise
        except Exception as primary_exc:
            if not emitted_any and self.fallback_model and self.fallback_model != self.model:
                logger.warning(
                    f'主模型 {self.model} 流式调用异常({type(primary_exc).__name__}: {primary_exc})，'
                    f'自动降级至备用模型 {self.fallback_model}'
                )
                async for piece in self._stream_with_model(
                    self.fallback_model, system_prompt, user_prompt, temperature
                ):
                    yield piece
            else:
                raise
