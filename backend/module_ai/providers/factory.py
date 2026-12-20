"""
AI 能力供应商动态工厂（AIProviderFactory）。

从 `sys_config` 读取 `meeting.ai.%` 与 `meeting.feishu.%` 动态配置，合并环境变量
`DASHSCOPE_API_KEY` 兜底，并在未配置云端密钥或 `mode=mock` 时无缝切换本地演示引擎。
"""

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.config_do import SysConfig
from module_ai.providers.aliyun.cosyvoice_tts import AliyunCosyVoiceTTSProvider
from module_ai.providers.aliyun.paraformer_asr import AliyunParaformerASRProvider, probe_realtime_asr
from utils.time_util import TimezoneUtil
from module_ai.providers.base import (
    AIConfigBundle,
    BaseASRProvider,
    BaseLLMProvider,
    BaseTTSProvider,
)
from module_ai.providers.llm_openai_compat import OpenAICompatLLMProvider
from module_ai.providers.mock_providers import MockASRProvider, MockLLMProvider, MockTTSProvider
from utils.log_util import logger


def _parse_int(value: str | None, default: int, *, min_value: int | None = None, max_value: int | None = None) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if min_value is not None and parsed < min_value:
        parsed = min_value
    if max_value is not None and parsed > max_value:
        parsed = max_value
    return parsed


class AIProviderFactory:
    """根据后台动态配置加载并实例化对应的 LLM / TTS / ASR 供应商。"""

    @classmethod
    async def load_config(cls, db: AsyncSession) -> AIConfigBundle:
        """
        从 `sys_config` 加载全部 `meeting.ai.%` 和 `meeting.feishu.%` 参数，
        自动解析最终生效模式 `effective_mode`（`mock` 或 `cloud`）。

        :param db: SQLAlchemy 异步数据库会话
        :return: `AIConfigBundle` 配置快照
        """
        stmt = select(SysConfig.config_key, SysConfig.config_value).where(
            SysConfig.config_key.like('meeting.%')
        )
        rows = (await db.execute(stmt)).all()
        kv: dict[str, str] = {
            str(k): ('' if v is None else str(v).strip())
            for k, v in rows
            if k is not None
        }

        mode = (kv.get('meeting.ai.mode') or 'auto').lower()
        if mode not in {'auto', 'mock', 'cloud'}:
            mode = 'auto'

        api_key = kv.get('meeting.ai.llm.api_key') or os.getenv('DASHSCOPE_API_KEY', '').strip()

        if mode == 'mock' or (mode == 'auto' and not api_key):
            effective_mode = 'mock'
        else:
            effective_mode = 'cloud'

        feishu_mode = (kv.get('meeting.feishu.mode') or 'mock').lower()
        if feishu_mode not in {'mock', 'real', 'webhook'}:
            feishu_mode = 'mock'

        return AIConfigBundle(
            mode=mode,
            effective_mode=effective_mode,
            llm_provider=kv.get('meeting.ai.llm.provider') or 'openai_compat',
            llm_base_url=kv.get('meeting.ai.llm.base_url') or 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            llm_api_key=api_key,
            llm_fast_model=kv.get('meeting.ai.llm.fast_model') or 'qwen-turbo',
            llm_strong_model=kv.get('meeting.ai.llm.strong_model') or 'qwen-plus',
            llm_fallback_model=kv.get('meeting.ai.llm.fallback_model') or 'qwen-turbo',
            asr_provider=kv.get('meeting.ai.asr.provider') or 'aliyun_paraformer',
            asr_model=kv.get('meeting.ai.asr.model') or 'paraformer-realtime-v2',
            tts_provider=kv.get('meeting.ai.tts.provider') or 'aliyun_cosyvoice',
            tts_voice=kv.get('meeting.ai.tts.voice') or 'cosyvoice-v3-flash:longxiaochun',
            slow_brain_interval=_parse_int(kv.get('meeting.ai.slow_brain.interval'), 25, min_value=5, max_value=300),
            slow_brain_threshold=_parse_int(kv.get('meeting.ai.slow_brain.threshold'), 8, min_value=1, max_value=10),
            slow_brain_cooldown=_parse_int(kv.get('meeting.ai.slow_brain.cooldown'), 180, min_value=10, max_value=3600),
            followup_window=_parse_int(kv.get('meeting.ai.followup_window'), 10, min_value=3, max_value=60),
            feishu_mode=feishu_mode,
            feishu_app_id=kv.get('meeting.feishu.app_id') or os.getenv('FEISHU_APP_ID', '').strip(),
            feishu_app_secret=kv.get('meeting.feishu.app_secret') or os.getenv('FEISHU_APP_SECRET', '').strip(),
            feishu_default_chat_id=kv.get('meeting.feishu.default_chat_id') or 'oc_demo_product_group',
            feishu_webhook_url=kv.get('meeting.feishu.webhook_url') or os.getenv('FEISHU_WEBHOOK_URL', '').strip(),
            feishu_webhook_secret=kv.get('meeting.feishu.webhook_secret')
            or os.getenv('FEISHU_WEBHOOK_SECRET', '').strip(),
        )

    @classmethod
    def get_llm(cls, cfg: AIConfigBundle, role: str = 'fast') -> BaseLLMProvider:
        """
        根据配置与角色（`fast` 快对话脑 / `strong` 慢思考与纪要脑）获取大模型实例。

        :param cfg: AI 配置包
        :param role: `'fast'` 或 `'strong'`
        :return: `BaseLLMProvider` 实现
        """
        if cfg.effective_mode == 'mock' or not cfg.llm_api_key:
            return MockLLMProvider()

        model_name = cfg.llm_strong_model if role == 'strong' else cfg.llm_fast_model
        return OpenAICompatLLMProvider(
            base_url=cfg.llm_base_url,
            api_key=cfg.llm_api_key,
            model=model_name,
            fallback_model=cfg.llm_fallback_model,
            timeout_seconds=300.0 if role == 'strong' else 30.0,
        )

    @classmethod
    def get_tts(cls, cfg: AIConfigBundle) -> BaseTTSProvider:
        """获取流式语音合成供应商实例。"""
        if cfg.effective_mode == 'mock' or cfg.tts_provider in {'mock', 'browser_tts'} or not cfg.llm_api_key:
            return MockTTSProvider()
        if cfg.tts_provider == 'aliyun_cosyvoice':
            return AliyunCosyVoiceTTSProvider(api_key=cfg.llm_api_key, voice_spec=cfg.tts_voice)
        return MockTTSProvider()

    @classmethod
    def get_asr(
        cls,
        cfg: AIConfigBundle,
        *,
        on_status_change: Callable[[bool, str], Awaitable[None] | None] | None = None,
    ) -> BaseASRProvider:
        """获取流式语音识别供应商实例。"""
        if cfg.effective_mode == 'mock' or cfg.asr_provider == 'mock' or not cfg.llm_api_key:
            return MockASRProvider()
        if cfg.asr_provider in {'aliyun_paraformer', 'aliyun_realtime'}:
            return AliyunParaformerASRProvider(
                api_key=cfg.llm_api_key,
                model=cfg.asr_model,
                base_url=cfg.llm_base_url,
                on_status_change=on_status_change,
            )
        return AliyunParaformerASRProvider(
            api_key=cfg.llm_api_key,
            model=cfg.asr_model,
            base_url=cfg.llm_base_url,
            on_status_change=on_status_change,
        )

    @classmethod
    async def _probe_llm_fast(cls, cfg: AIConfigBundle, timeout: float = 4.0) -> tuple[bool, int, str]:
        """轻量探测云端 OpenAI 兼容大模型网关是否可达（优先 /models，不支持时降级极简 chat 探测）。"""
        if cfg.effective_mode == 'mock':
            return True, 0, '本地演示引擎（mock）运行正常'
        if not cfg.llm_api_key:
            return False, 0, '未配置大模型 API Key'

        base = (cfg.llm_base_url or '').rstrip('/')
        headers = {'Authorization': f'Bearer {cfg.llm_api_key}'}
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(f'{base}/models', headers=headers)
                latency = int((time.perf_counter() - start) * 1000)
                if resp.status_code == 200:
                    return True, latency, f'云端大模型（{cfg.llm_strong_model}）连通正常'
                if resp.status_code in {401, 403}:
                    return False, latency, f'大模型鉴权失败（HTTP {resp.status_code}），请检查 API Key'
                # 部分兼容网关不开放 /models，回退极简 completions 探测
                chat_resp = await client.post(
                    f'{base}/chat/completions',
                    headers={**headers, 'Content-Type': 'application/json'},
                    json={
                        'model': cfg.llm_fast_model,
                        'messages': [{'role': 'user', 'content': 'hi'}],
                        'max_tokens': 1,
                        'temperature': 0,
                    },
                )
                latency = int((time.perf_counter() - start) * 1000)
                if chat_resp.status_code == 200:
                    return True, latency, f'云端大模型（{cfg.llm_strong_model}）连通正常'
                return False, latency, f'大模型服务异常（HTTP {chat_resp.status_code}）'
        except Exception as exc:
            latency = int((time.perf_counter() - start) * 1000)
            return False, latency, f'大模型服务不可达（{type(exc).__name__}）：{str(exc)[:120]}'

    @classmethod
    async def check_service_health(cls, db: AsyncSession) -> dict[str, Any]:
        """
        快速探测当前语音识别（ASR）与大模型（LLM）服务可达状态，
        用于会议室判断是否切入在线录音留存模式，以及事后重新汇总前的状态提示。
        """
        cfg = await cls.load_config(db)
        checked_at = TimezoneUtil.utc_now().isoformat(timespec='seconds').replace('+00:00', 'Z')

        if cfg.effective_mode == 'mock':
            return {
                'mode': cfg.mode,
                'effectiveMode': 'mock',
                'asrOk': True,
                'asrLatencyMs': 0,
                'asrMessage': '本地演示模式（mock）可用',
                'llmOk': True,
                'llmLatencyMs': 0,
                'llmMessage': '本地演示模式（mock）可用',
                'allOk': True,
                'checkedAt': checked_at,
            }

        if not cfg.llm_api_key:
            return {
                'mode': cfg.mode,
                'effectiveMode': cfg.effective_mode,
                'asrOk': False,
                'asrLatencyMs': 0,
                'asrMessage': '未配置云端 API Key，语音服务不可达',
                'llmOk': False,
                'llmLatencyMs': 0,
                'llmMessage': '未配置云端 API Key，大模型服务不可达',
                'allOk': False,
                'checkedAt': checked_at,
            }

        asr_probe_coro = (
            asyncio.sleep(0, result=(True, 0, '本地演示 ASR 可用'))
            if cfg.asr_provider == 'mock'
            else probe_realtime_asr(cfg.llm_base_url, cfg.asr_model, cfg.llm_api_key, timeout=4.0)
        )
        llm_probe_coro = cls._probe_llm_fast(cfg, timeout=4.0)
        (asr_ok, asr_ms, asr_msg), (llm_ok, llm_ms, llm_msg) = await asyncio.gather(
            asr_probe_coro, llm_probe_coro
        )
        return {
            'mode': cfg.mode,
            'effectiveMode': cfg.effective_mode,
            'asrOk': asr_ok,
            'asrLatencyMs': asr_ms,
            'asrMessage': asr_msg,
            'llmOk': llm_ok,
            'llmLatencyMs': llm_ms,
            'llmMessage': llm_msg,
            'allOk': bool(asr_ok and llm_ok),
            'checkedAt': checked_at,
        }

    @classmethod
    async def _probe_feishu(cls, cfg: AIConfigBundle) -> dict[str, Any]:
        """探测飞书开放平台连通性（支持 mock / webhook / real 三种模式）。"""
        feishu_mode = (cfg.feishu_mode or 'mock').strip().lower()
        if feishu_mode == 'webhook':
            webhook_url = (cfg.feishu_webhook_url or '').strip()
            if not webhook_url:
                return {
                    'feishuMode': 'webhook',
                    'feishuOk': False,
                    'feishuLatencyMs': 0,
                    'feishuMessage': '已选择群机器人 Webhook 模式，但尚未填写 Webhook 地址',
                }
            if not (
                webhook_url.startswith('https://open.feishu.cn/open-apis/bot/v2/hook/')
                or webhook_url.startswith('https://open.larksuite.com/open-apis/bot/v2/hook/')
            ):
                return {
                    'feishuMode': 'webhook',
                    'feishuOk': False,
                    'feishuLatencyMs': 0,
                    'feishuMessage': 'Webhook 地址格式不正确，应以 https://open.feishu.cn/open-apis/bot/v2/hook/ 开头',
                }
            return {
                'feishuMode': 'webhook',
                'feishuOk': True,
                'feishuLatencyMs': 0,
                'feishuMessage': '群机器人 Webhook 地址格式有效（可点击「发送测试卡片」在群里实测收信）',
            }

        if feishu_mode != 'real':
            return {
                'feishuMode': 'mock',
                'feishuOk': True,
                'feishuLatencyMs': 0,
                'feishuMessage': 'Mock 演示模式（本地模拟回执，未连真实飞书）',
            }

        if not cfg.feishu_app_id or not cfg.feishu_app_secret:
            return {
                'feishuMode': 'real',
                'feishuOk': False,
                'feishuLatencyMs': 0,
                'feishuMessage': '已开启 Real 真实模式，但未配置 Feishu App ID 或 App Secret',
            }

        feishu_start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    'https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
                    json={'app_id': cfg.feishu_app_id, 'app_secret': cfg.feishu_app_secret},
                )
                latency_ms = int((time.perf_counter() - feishu_start) * 1000)
                data = resp.json()
                if resp.status_code == 200 and data.get('code') == 0 and data.get('tenant_access_token'):
                    return {
                        'feishuMode': 'real',
                        'feishuOk': True,
                        'feishuLatencyMs': latency_ms,
                        'feishuMessage': '飞书开放平台凭证鉴权成功',
                    }
                err_code = data.get('code')
                err_msg = str(data.get('msg') or f'HTTP {resp.status_code}')
                if str(err_code) == '21001' or 'Access denied due to platform policy' in err_msg:
                    friendly_msg = (
                        '飞书平台策略拦截（错误码 21001）：当前绑定账号可能属于个人/豆包关联账号，'
                        '或企业限制了自建应用调用 API，请切换到企业组织账号重新扫码绑定或联系管理员放行'
                    )
                else:
                    friendly_msg = f'飞书鉴权失败（code={err_code}）：{err_msg}'
                return {
                    'feishuMode': 'real',
                    'feishuOk': False,
                    'feishuLatencyMs': latency_ms,
                    'feishuMessage': friendly_msg,
                }
        except Exception as exc:
            latency_ms = int((time.perf_counter() - feishu_start) * 1000)
            return {
                'feishuMode': 'real',
                'feishuOk': False,
                'feishuLatencyMs': latency_ms,
                'feishuMessage': f'飞书网络连通失败（{type(exc).__name__}）：{str(exc)[:120]}',
            }

    @classmethod
    async def test_connectivity(
        cls,
        db: AsyncSession,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        测试当前 AI 大模型与飞书配置连通性，返回各自结果、延迟与实际生效模式。

        :param db: SQLAlchemy 异步数据库会话
        :param overrides: 可选的表单实时覆盖配置（测试未保存的新配置时生效）
        :return: 包含 llmOk / llmMessage / feishuOk / feishuMessage 等字段的诊断字典
        """
        cfg = await cls.load_config(db)
        if overrides:
            for field_name in (
                'mode',
                'llm_provider',
                'llm_base_url',
                'llm_api_key',
                'llm_fast_model',
                'llm_strong_model',
                'llm_fallback_model',
                'feishu_mode',
                'feishu_app_id',
                'feishu_app_secret',
                'feishu_webhook_url',
                'feishu_webhook_secret',
            ):
                if field_name not in overrides:
                    continue
                val = overrides.get(field_name)
                if field_name in {'llm_api_key', 'feishu_app_secret', 'feishu_webhook_secret'}:
                    if val is not None and str(val).strip() != '':
                        setattr(cfg, field_name, str(val).strip())
                elif val is not None:
                    setattr(cfg, field_name, str(val).strip())
            mode_norm = (cfg.mode or 'auto').strip().lower()
            if mode_norm == 'mock':
                cfg.effective_mode = 'mock'
            elif mode_norm == 'cloud':
                cfg.effective_mode = 'cloud'
            else:
                cfg.effective_mode = 'cloud' if cfg.llm_api_key else 'mock'

        feishu_res = await cls._probe_feishu(cfg)
        start = time.perf_counter()

        if cfg.mode == 'cloud' and not cfg.llm_api_key:
            llm_ok = False
            llm_latency_ms = 0
            llm_message = '当前设置为 cloud 模式，但未配置大模型 API Key（meeting.ai.llm.api_key 或 DASHSCOPE_API_KEY）'
        elif cfg.effective_mode == 'mock':
            llm = MockLLMProvider()
            pieces: list[str] = []
            async for delta in llm.chat_stream('连通性探测', '【参会人当前提问（测试 / text）】你好'):
                pieces.append(delta)
                if len(pieces) >= 2:
                    break
            llm_ok = True
            llm_latency_ms = int((time.perf_counter() - start) * 1000)
            llm_message = '本地演示引擎（mock）运行正常'
        else:
            # 云端大模型真实连通性探测
            try:
                llm = cls.get_llm(cfg, role='fast')
                probe_result = await llm.chat_json(
                    '你是一个健康检查探针，仅返回 JSON：{"status":"ok"}',
                    '请返回 {"status":"ok"}',
                    temperature=0.0,
                )
                llm_latency_ms = int((time.perf_counter() - start) * 1000)
                llm_ok = isinstance(probe_result, dict)
                llm_message = f'云端模型（{cfg.llm_fast_model}）连通正常'
            except Exception as exc:
                llm_latency_ms = int((time.perf_counter() - start) * 1000)
                logger.warning(f'AI 连通性测试失败: {type(exc).__name__}: {exc}')
                llm_ok = False
                llm_message = f'云端模型连通失败（{type(exc).__name__}）：{str(exc)[:160]}'

        return {
            'effectiveMode': cfg.effective_mode,
            'llmOk': llm_ok,
            'llmLatencyMs': llm_latency_ms,
            'llmMessage': llm_message,
            **feishu_res,
            'message': f'大模型：{llm_message}；飞书：{feishu_res["feishuMessage"]}',
        }
