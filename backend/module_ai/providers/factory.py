"""
AI 能力供应商动态工厂（AIProviderFactory）。

从 `sys_config` 读取 `meeting.ai.%` 与 `meeting.feishu.%` 动态配置，合并环境变量
`DASHSCOPE_API_KEY` 兜底，并在未配置云端密钥或 `mode=mock` 时无缝切换本地演示引擎。
"""

import os
import time
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.config_do import SysConfig
from module_ai.providers.aliyun.cosyvoice_tts import AliyunCosyVoiceTTSProvider
from module_ai.providers.aliyun.paraformer_asr import AliyunParaformerASRProvider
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
        if feishu_mode not in {'mock', 'real'}:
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
            timeout_seconds=60.0 if role == 'strong' else 30.0,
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
    def get_asr(cls, cfg: AIConfigBundle) -> BaseASRProvider:
        """获取流式语音识别供应商实例。"""
        if cfg.effective_mode == 'mock' or cfg.asr_provider == 'mock' or not cfg.llm_api_key:
            return MockASRProvider()
        if cfg.asr_provider in {'aliyun_paraformer', 'aliyun_realtime'}:
            return AliyunParaformerASRProvider(
                api_key=cfg.llm_api_key,
                model=cfg.asr_model,
                base_url=cfg.llm_base_url,
            )
        return AliyunParaformerASRProvider(
            api_key=cfg.llm_api_key,
            model=cfg.asr_model,
            base_url=cfg.llm_base_url,
        )

    @classmethod
    async def _probe_feishu(cls, cfg: AIConfigBundle) -> dict[str, Any]:
        """探测飞书开放平台连通性（mock 模式返回演示态说明，real 模式真实验证 tenant_access_token）。"""
        feishu_mode = (cfg.feishu_mode or 'mock').strip().lower()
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
                err_msg = data.get('msg') or f'HTTP {resp.status_code}'
                return {
                    'feishuMode': 'real',
                    'feishuOk': False,
                    'feishuLatencyMs': latency_ms,
                    'feishuMessage': f'飞书鉴权失败（code={data.get("code")}）：{err_msg}',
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
            ):
                if field_name not in overrides:
                    continue
                val = overrides.get(field_name)
                if field_name in {'llm_api_key', 'feishu_app_secret'}:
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
