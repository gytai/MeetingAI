"""企业微信自建应用 API 客户端（access_token / jsapi_ticket 缓存 + JSSDK 签名）。

- 缓存：Redis 优先，进程内存兜底（测试环境无 Redis 也能稳定运行）。
- mock 模式：零密钥返回稳定模拟值，本地演示/单测无需真实企微凭证。
- real 模式：httpx.AsyncClient 调用企微开放平台 gettoken / ticket/get。
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

from module_wecom.config import KEY_AGENT_ID, KEY_CORP_ID, KEY_SECRET, is_real_mode

_ACCESS_TOKEN_CACHE_KEY = 'wecom:access_token'
_JSAPI_TICKET_CACHE_KEY = 'wecom:jsapi_ticket'
_TOKEN_TTL_SECONDS = 7000
_TICKET_TTL_SECONDS = 7000

# 进程内存兜底缓存
_MEM_CACHE: dict[str, tuple[str, float]] = {}


class WeComClient:
    """企微自建应用客户端：Token / jsapi_ticket 缓存与 JSSDK 签名。"""

    def __init__(self, config: dict[str, Any], redis: Any | None = None) -> None:
        self.config = config
        self.redis = redis
        self.corp_id = str(config.get(KEY_CORP_ID) or '').strip()
        self.agent_id = str(config.get(KEY_AGENT_ID) or '').strip()
        self.secret = str(config.get(KEY_SECRET) or '').strip()
        self.real = is_real_mode(config) and bool(self.corp_id and self.secret)

    def _cache_key(self, base: str) -> str:
        suffix = hashlib.md5(f'{self.corp_id}:{self.agent_id}'.encode('utf-8')).hexdigest()[:12]
        return f'{base}:{suffix}'

    async def _cache_get(self, key: str) -> str | None:
        cache_key = self._cache_key(key)
        if self.redis is not None:
            try:
                val = await self.redis.get(cache_key)
                if val:
                    return val.decode('utf-8') if isinstance(val, bytes) else str(val)
            except Exception:
                pass
        cached = _MEM_CACHE.get(cache_key)
        if cached and cached[1] > time.time():
            return cached[0]
        return None

    async def _cache_set(self, key: str, value: str, ttl: int) -> None:
        cache_key = self._cache_key(key)
        _MEM_CACHE[cache_key] = (value, time.time() + ttl)
        if self.redis is not None:
            try:
                await self.redis.set(cache_key, value, ex=ttl)
            except Exception:
                pass

    async def get_access_token(self) -> str:
        """获取 access_token（缓存优先）。"""
        cached = await self._cache_get(_ACCESS_TOKEN_CACHE_KEY)
        if cached:
            return cached
        if not self.real:
            token = f'mock_access_token_{self.corp_id or "demo"}_{int(time.time() // _TOKEN_TTL_SECONDS)}'
        else:
            token = await self._fetch_access_token()
        await self._cache_set(_ACCESS_TOKEN_CACHE_KEY, token, _TOKEN_TTL_SECONDS)
        return token

    async def _fetch_access_token(self) -> str:
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                'https://qyapi.weixin.qq.com/cgi-bin/gettoken',
                params={'corpid': self.corp_id, 'corpsecret': self.secret},
            )
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None) or not body.get('access_token'):
            raise RuntimeError(f'获取企微 access_token 失败：{body}')
        return str(body['access_token'])

    async def get_jsapi_ticket(self) -> str:
        """获取 jsapi_ticket（缓存优先）。"""
        cached = await self._cache_get(_JSAPI_TICKET_CACHE_KEY)
        if cached:
            return cached
        if not self.real:
            ticket = f'mock_jsapi_ticket_{self.corp_id or "demo"}_{int(time.time() // _TICKET_TTL_SECONDS)}'
        else:
            ticket = await self._fetch_jsapi_ticket()
        await self._cache_set(_JSAPI_TICKET_CACHE_KEY, ticket, _TICKET_TTL_SECONDS)
        return ticket

    async def _fetch_jsapi_ticket(self) -> str:
        import httpx  # noqa: PLC0415

        token = await self.get_access_token()
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                'https://qyapi.weixin.qq.com/cgi-bin/ticket/get',
                params={'access_token': token, 'type': 'agent_config'},
            )
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None) or not body.get('ticket'):
            raise RuntimeError(f'获取企微 jsapi_ticket 失败：{body}')
        return str(body['ticket'])

    async def build_jssdk_signature(self, url: str) -> dict[str, Any]:
        """生成 JSSDK 接入签名（timestamp/nonceStr/signature）。"""
        ticket = await self.get_jsapi_ticket()
        timestamp = int(time.time())
        nonce_str = hashlib.md5(f'{url}:{timestamp}:{ticket}'.encode('utf-8')).hexdigest()[:10]
        raw = f'jsapi_ticket={ticket}&noncestr={nonce_str}&timestamp={timestamp}&url={url}'
        signature = hashlib.sha1(raw.encode('utf-8')).hexdigest()
        return {
            'corpId': self.corp_id,
            'agentId': self.agent_id,
            'timestamp': timestamp,
            'nonceStr': nonce_str,
            'signature': signature,
            'mode': 'real' if self.real else 'mock',
        }
