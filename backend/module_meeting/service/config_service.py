from typing import Any

from redis import asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_redis import RedisUtil
from module_admin.entity.do.config_do import SysConfig
from module_meeting.entity.vo.meeting_vo import MeetingAIConfigModel
from utils.log_util import logger
from utils.time_util import TimezoneUtil


class MeetingConfigService:
    """可插拔 AI 引擎与飞书联动参数配置服务层。"""

    # (VO字段名, sys_config.config_key, 默认参数名, 默认值, 是否为敏感密钥)
    CONFIG_SCHEMA: tuple[tuple[str, str, str, str, bool], ...] = (
        ('mode', 'meeting.ai.mode', '会议AI-运行模式', 'auto', False),
        ('llm_provider', 'meeting.ai.llm.provider', '会议AI-大模型供应商', 'openai_compat', False),
        (
            'llm_base_url',
            'meeting.ai.llm.base_url',
            '会议AI-大模型BaseURL',
            'https://dashscope.aliyuncs.com/compatible-mode/v1',
            False,
        ),
        ('llm_api_key', 'meeting.ai.llm.api_key', '会议AI-大模型APIKey', '', True),
        ('llm_fast_model', 'meeting.ai.llm.fast_model', '会议AI-快对话模型名称', 'qwen-turbo', False),
        ('llm_strong_model', 'meeting.ai.llm.strong_model', '会议AI-慢思考与纪要模型', 'qwen-plus', False),
        ('llm_fallback_model', 'meeting.ai.llm.fallback_model', '会议AI-备用兜底大模型', 'qwen-turbo', False),
        ('asr_provider', 'meeting.ai.asr.provider', '会议AI-ASR语音识别供应商', 'aliyun_paraformer', False),
        ('asr_model', 'meeting.ai.asr.model', '会议AI-ASR模型名称', 'paraformer-realtime-v2', False),
        ('tts_provider', 'meeting.ai.tts.provider', '会议AI-TTS语音合成供应商', 'aliyun_cosyvoice', False),
        ('tts_voice', 'meeting.ai.tts.voice', '会议AI-TTS模型与音色', 'cosyvoice-v3-flash:longxiaochun', False),
        ('slow_brain_interval', 'meeting.ai.slow_brain.interval', '会议AI-慢思考触发间隔(秒)', '25', False),
        ('slow_brain_threshold', 'meeting.ai.slow_brain.threshold', '会议AI-默认插话严重度门槛', '8', False),
        ('slow_brain_cooldown', 'meeting.ai.slow_brain.cooldown', '会议AI-默认主动插话冷却(秒)', '180', False),
        ('followup_window', 'meeting.ai.followup_window', '会议AI-追问免唤醒窗口(秒)', '10', False),
        ('feishu_mode', 'meeting.feishu.mode', '飞书联动-同步模式', 'mock', False),
        ('feishu_app_id', 'meeting.feishu.app_id', '飞书联动-AppID', '', False),
        ('feishu_app_secret', 'meeting.feishu.app_secret', '飞书联动-AppSecret', '', True),
        (
            'feishu_default_chat_id',
            'meeting.feishu.default_chat_id',
            '飞书联动-默认纪要接收群ID',
            'oc_demo_product_group',
            False,
        ),
    )

    INT_FIELDS = {'slow_brain_interval', 'slow_brain_threshold', 'slow_brain_cooldown', 'followup_window'}

    @staticmethod
    def mask_secret(raw_secret: str) -> str:
        """
        对敏感密钥做脱敏展示。

        :param raw_secret: 原始密钥
        :return: 脱敏后的字符串
        """
        secret = (raw_secret or '').strip()
        if not secret:
            return ''
        if len(secret) <= 8:
            return '******'
        return f'{secret[:3]}******{secret[-4:]}'

    @staticmethod
    def is_masked_or_empty(value: str | None) -> bool:
        """判断提交的密钥是否为空或仍为脱敏占位符（此时不得覆盖原密钥）。"""
        if value is None:
            return True
        stripped = value.strip()
        return stripped == '' or '******' in stripped

    @classmethod
    async def _fetch_meeting_configs(cls, query_db: AsyncSession) -> dict[str, SysConfig]:
        """查询 sys_config 中全部 meeting.% 配置项。"""
        rows = (
            (await query_db.execute(select(SysConfig).where(SysConfig.config_key.like('meeting.%'))))
            .scalars()
            .all()
        )
        return {row.config_key: row for row in rows if row.config_key}

    @classmethod
    async def get_ai_config_services(cls, query_db: AsyncSession) -> MeetingAIConfigModel:
        """
        读取当前 AI 引擎与飞书联动配置（敏感密钥脱敏返回）。

        :param query_db: 异步数据库会话
        :return: 脱敏后的配置模型
        """
        existing_map = await cls._fetch_meeting_configs(query_db)
        data: dict[str, Any] = {}

        for field_name, config_key, _name, default_val, is_secret in cls.CONFIG_SCHEMA:
            row = existing_map.get(config_key)
            raw_val = row.config_value if row and row.config_value is not None else default_val
            if is_secret:
                data[field_name] = cls.mask_secret(raw_val)
                if field_name == 'llm_api_key':
                    data['llm_api_key_configured'] = bool(raw_val.strip())
                elif field_name == 'feishu_app_secret':
                    data['feishu_app_secret_configured'] = bool(raw_val.strip())
            elif field_name in cls.INT_FIELDS:
                try:
                    data[field_name] = int(raw_val)
                except (TypeError, ValueError):
                    data[field_name] = int(default_val)
            else:
                data[field_name] = raw_val

        raw_mode = str(data.get('mode') or 'auto').strip().lower()
        has_key = bool(data.get('llm_api_key_configured'))
        if raw_mode == 'mock':
            data['effective_mode'] = 'mock'
        elif raw_mode == 'cloud':
            data['effective_mode'] = 'cloud'
        else:
            data['effective_mode'] = 'cloud' if has_key else 'mock'

        return MeetingAIConfigModel(**data)

    @classmethod
    async def update_ai_config_services(
        cls,
        query_db: AsyncSession,
        config_model: MeetingAIConfigModel,
        redis: aioredis.Redis,
        operator_name: str = '',
    ) -> MeetingAIConfigModel:
        """
        动态保存 AI 引擎与飞书配置到 sys_config，刷新 Redis 缓存并重新加载 AIProviderFactory。

        :param query_db: 异步数据库会话
        :param config_model: 新配置模型
        :param redis: Redis 客户端
        :param operator_name: 操作人用户名
        :return: 更新后的脱敏配置模型
        """
        existing_map = await cls._fetch_meeting_configs(query_db)
        submitted = config_model.model_dump()
        now = TimezoneUtil.utc_now()

        try:
            for field_name, config_key, default_name, _default_val, is_secret in cls.CONFIG_SCHEMA:
                new_val = submitted.get(field_name)
                if is_secret and cls.is_masked_or_empty(str(new_val) if new_val is not None else None):
                    # 敏感密钥提交空串或 ****** 时不覆盖原密钥
                    continue
                str_val = '' if new_val is None else str(new_val).strip()
                existing_row = existing_map.get(config_key)
                if existing_row is not None:
                    existing_row.config_value = str_val
                    existing_row.update_by = operator_name
                    existing_row.update_time = now
                else:
                    query_db.add(
                        SysConfig(
                            config_name=default_name,
                            config_key=config_key,
                            config_value=str_val,
                            config_type='N',
                            create_by=operator_name,
                            update_by=operator_name,
                            remark=default_name,
                        )
                    )
            await query_db.commit()
        except Exception as exc:
            await query_db.rollback()
            raise exc

        # 刷新 Redis 系统配置缓存，确保全系统生效
        if redis is not None:
            await RedisUtil.init_sys_config(redis)

        # 触发 Provider 工厂重新加载配置
        try:
            from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

            await AIProviderFactory.load_config(query_db)
        except Exception as exc:
            logger.warning(f'AIProviderFactory 重新加载配置时出现提示: {exc}')

        return await cls.get_ai_config_services(query_db)

    @classmethod
    async def test_ai_config_services(
        cls,
        query_db: AsyncSession,
        override_model: MeetingAIConfigModel | None = None,
    ) -> dict[str, Any]:
        """
        测试当前大模型与飞书配置连通性（支持优先使用前端传入的实时表单参数）。

        :param query_db: 异步数据库会话
        :param override_model: 可选的未保存表单参数
        :return: 连通性测试结果字典
        """
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        overrides: dict[str, Any] | None = None
        if override_model is not None:
            overrides = override_model.model_dump()
            if cls.is_masked_or_empty(overrides.get('llm_api_key')):
                overrides.pop('llm_api_key', None)
            if cls.is_masked_or_empty(overrides.get('feishu_app_secret')):
                overrides.pop('feishu_app_secret', None)

        return await AIProviderFactory.test_connectivity(query_db, overrides=overrides)

    @classmethod
    async def list_feishu_chats_services(cls, query_db: AsyncSession) -> list[dict[str, Any]]:
        """
        获取可选飞书群列表（real 模式查飞书开放平台，mock 模式返回演示群）。

        :param query_db: 异步数据库会话
        :return: 飞书群字典列表
        """
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        return await FeishuService.list_chats(query_db)
