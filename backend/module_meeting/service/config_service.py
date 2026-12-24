import time
from typing import Any

from redis import asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_redis import RedisUtil
from module_admin.entity.do.config_do import SysConfig
from module_meeting.entity.vo.meeting_vo import MeetingAIConfigModel, MeetingTTSPreviewRequestModel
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
        ('slow_brain_interval', 'meeting.ai.slow_brain.interval', '会议AI-连续发言最长合并时间(秒)', '8', False),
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
        ('feishu_bot_name', 'meeting.feishu.bot_name', '飞书联动-机器人名称', '', False),
        ('feishu_bot_avatar', 'meeting.feishu.bot_avatar', '飞书联动-机器人头像', '', False),
        ('feishu_webhook_url', 'meeting.feishu.webhook_url', '飞书联动-群机器人Webhook地址', '', False),
        ('feishu_webhook_secret', 'meeting.feishu.webhook_secret', '飞书联动-群机器人签名密钥', '', True),
        ('push_feishu_enabled', 'meeting.push.feishu.enabled', '推送通道-飞书开关', '1', False),
        ('push_wecom_enabled', 'meeting.push.wecom.enabled', '推送通道-企微开关', '0', False),
        ('push_wecom_webhook_url', 'meeting.push.wecom.webhook_url', '推送通道-企微机器人Webhook地址', '', False),
        ('push_wecom_secret', 'meeting.push.wecom.secret', '推送通道-企微签名密钥', '', True),
        (
            'push_wecom_delivery_mode',
            'meeting.push.wecom.delivery_mode',
            '推送通道-企微投递方式',
            'webhook',
            False,
        ),
        ('remind_upcoming_enabled', 'meeting.remind.upcoming.enabled', '会前提醒-总开关', '1', False),
        ('remind_upcoming_lead_minutes', 'meeting.remind.upcoming.lead_minutes', '会前提醒-提前分钟数', '10', False),
        ('remind_overdue_enabled', 'meeting.remind.overdue.enabled', '逾期待办催办-总开关', '1', False),
        # 企微自建应用（方案 1 全闭环）
        ('wecom_mode', 'meeting.wecom.mode', '企微自建应用-运行模式', 'real', False),
        ('wecom_corp_id', 'meeting.wecom.corp_id', '企微自建应用-CorpID', '', False),
        ('wecom_agent_id', 'meeting.wecom.agent_id', '企微自建应用-AgentID', '', False),
        ('wecom_secret', 'meeting.wecom.secret', '企微自建应用-Secret', '', True),
        ('wecom_callback_token', 'meeting.wecom.callback_token', '企微自建应用-回调Token', '', True),
        ('wecom_callback_aes_key', 'meeting.wecom.callback_aes_key', '企微自建应用-回调AESKey', '', True),
        ('wecom_app_base_url', 'meeting.wecom.app_base_url', '企微自建应用-应用访问基址', '', False),
        ('wecom_doc_export_enabled', 'meeting.wecom.doc_export_enabled', '企微自建应用-文档导出开关', '0', False),
    )

    INT_FIELDS = {
        'slow_brain_interval',
        'slow_brain_threshold',
        'slow_brain_cooldown',
        'followup_window',
        'remind_upcoming_lead_minutes',
    }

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
                elif field_name == 'feishu_webhook_secret':
                    data['feishu_webhook_secret_configured'] = bool(raw_val.strip())
                elif field_name == 'push_wecom_secret':
                    data['push_wecom_secret_configured'] = bool(raw_val.strip())
                elif field_name == 'wecom_secret':
                    data['wecom_secret_configured'] = bool(raw_val.strip())
                elif field_name == 'wecom_callback_token':
                    data['wecom_callback_token_configured'] = bool(raw_val.strip())
                elif field_name == 'wecom_callback_aes_key':
                    data['wecom_callback_aes_key_configured'] = bool(raw_val.strip())
            elif field_name in cls.INT_FIELDS:
                try:
                    data[field_name] = int(raw_val)
                except (TypeError, ValueError):
                    data[field_name] = int(default_val)
                if field_name == 'remind_upcoming_lead_minutes':
                    data[field_name] = max(1, min(120, int(data[field_name])))
                elif field_name == 'slow_brain_interval':
                    data[field_name] = max(5, min(8, data[field_name]))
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

        # 已绑定真实飞书凭证但尚未缓存机器人名称时，自动查询并回写缓存（老绑定刷新即可显示名称）
        raw_app_id = str(data.get('feishu_app_id') or '').strip()
        raw_secret_row = existing_map.get('meeting.feishu.app_secret')
        raw_secret = (raw_secret_row.config_value or '').strip() if raw_secret_row else ''
        if raw_app_id and raw_secret and not str(data.get('feishu_bot_name') or '').strip():
            from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

            bot_info = await FeishuService.fetch_bot_info(raw_app_id, raw_secret)
            if bot_info.get('botName') or bot_info.get('botAvatar'):
                data['feishu_bot_name'] = bot_info.get('botName', '')
                data['feishu_bot_avatar'] = bot_info.get('botAvatar', '')
                try:
                    await cls._upsert_config_values(
                        query_db,
                        None,
                        updates={
                            'meeting.feishu.bot_name': (data['feishu_bot_name'], '飞书联动-机器人名称'),
                            'meeting.feishu.bot_avatar': (data['feishu_bot_avatar'], '飞书联动-机器人头像'),
                        },
                    )
                except Exception as exc:
                    logger.info(f'回写飞书机器人名称缓存跳过: {exc}')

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
        submitted['slow_brain_interval'] = min(8, config_model.slow_brain_interval)
        now = TimezoneUtil.utc_now()

        try:
            for field_name, config_key, default_name, _default_val, is_secret in cls.CONFIG_SCHEMA:
                if field_name in {'feishu_bot_name', 'feishu_bot_avatar'}:
                    # 机器人名称/头像由后端自动向飞书拉取同步，不信任表单空值覆盖
                    continue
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

        # 本进程的在线会议下一轮立即使用新配置，其他进程在短缓存过期后同步。
        from module_ai.session_manager import meeting_session_manager  # noqa: PLC0415

        meeting_session_manager.invalidate_ai_config()

        # 若手动修改了飞书 AppID / AppSecret，自动同步最新机器人名称与头像
        submitted_app_id = str(submitted.get('feishu_app_id') or '').strip()
        old_app_id_row = existing_map.get('meeting.feishu.app_id')
        old_app_id = (old_app_id_row.config_value or '').strip() if old_app_id_row else ''
        submitted_secret_raw = submitted.get('feishu_app_secret')
        secret_changed = not cls.is_masked_or_empty(
            str(submitted_secret_raw) if submitted_secret_raw is not None else None
        )
        if not submitted_app_id:
            await cls._upsert_config_values(
                query_db,
                None,
                updates={
                    'meeting.feishu.bot_name': ('', '飞书联动-机器人名称'),
                    'meeting.feishu.bot_avatar': ('', '飞书联动-机器人头像'),
                },
                operator_name=operator_name,
            )
        elif submitted_app_id != old_app_id or secret_changed:
            from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

            old_secret_row = existing_map.get('meeting.feishu.app_secret')
            effective_secret = (
                str(submitted_secret_raw).strip()
                if secret_changed
                else ((old_secret_row.config_value or '').strip() if old_secret_row else '')
            )
            bot_info = await FeishuService.fetch_bot_info(submitted_app_id, effective_secret)
            await cls._upsert_config_values(
                query_db,
                None,
                updates={
                    'meeting.feishu.bot_name': (bot_info.get('botName', ''), '飞书联动-机器人名称'),
                    'meeting.feishu.bot_avatar': (bot_info.get('botAvatar', ''), '飞书联动-机器人头像'),
                },
                operator_name=operator_name,
            )

        # 刷新 Redis 系统配置缓存，确保全系统生效
        if redis is not None:
            await RedisUtil.init_sys_config(redis)

        return await cls.get_ai_config_services(query_db)

    SENSITIVE_TEST_FIELDS: frozenset[str] = frozenset(
        {
            'llm_api_key',
            'feishu_app_secret',
            'feishu_webhook_secret',
            'push_wecom_secret',
            'wecom_secret',
            'wecom_callback_token',
            'wecom_callback_aes_key',
        }
    )

    @classmethod
    def _build_test_overrides(
        cls, override_model: MeetingAIConfigModel | MeetingTTSPreviewRequestModel | None
    ) -> dict[str, Any] | None:
        """从实时表单模型提取覆盖参数，脱敏/空密钥统一回退数据库已存值。"""
        if override_model is None:
            return None
        explicit_fields = set(getattr(override_model, 'model_fields_set', set()) or set())
        if not explicit_fields:
            return None
        payload = override_model.model_dump(include=explicit_fields)
        overrides: dict[str, Any] = {}
        for key, val in payload.items():
            if val is None:
                continue
            if key in cls.SENSITIVE_TEST_FIELDS:
                if cls.is_masked_or_empty(None if val is None else str(val)):
                    continue
            elif isinstance(val, str) and not val.strip():
                continue
            overrides[key] = val
        return overrides or None

    @classmethod
    async def test_ai_config_services(
        cls,
        query_db: AsyncSession,
        override_model: MeetingAIConfigModel | None = None,
        scope: str = 'all',
    ) -> dict[str, Any]:
        """
        测试当前大模型与飞书配置连通性（向后兼容聚合接口；scope=all|llm|feishu）。

        :param query_db: 异步数据库会话
        :param override_model: 可选的未保存表单参数
        :param scope: 测试范围（默认 all 保持原有聚合返回结构）
        :return: 连通性测试结果字典
        """
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        overrides = cls._build_test_overrides(override_model)
        normalized_scope = (scope or 'all').strip().lower()
        if normalized_scope == 'llm':
            return await AIProviderFactory.test_llm_connectivity(query_db, overrides=overrides)
        if normalized_scope == 'feishu':
            return await AIProviderFactory.test_feishu_connectivity(query_db, overrides=overrides)
        return await AIProviderFactory.test_connectivity(query_db, overrides=overrides)

    @classmethod
    async def test_llm_config_services(
        cls,
        query_db: AsyncSession,
        override_model: MeetingAIConfigModel | None = None,
    ) -> dict[str, Any]:
        """仅测试大模型（LLM）配置连通性，不探测飞书与企业微信。"""
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        overrides = cls._build_test_overrides(override_model)
        return await AIProviderFactory.test_llm_connectivity(query_db, overrides=overrides)

    @classmethod
    async def test_speech_config_services(
        cls,
        query_db: AsyncSession,
        override_model: MeetingAIConfigModel | None = None,
    ) -> dict[str, Any]:
        """仅测试语音识别（ASR）配置连通性，不探测飞书与企业微信。"""
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        overrides = cls._build_test_overrides(override_model)
        return await AIProviderFactory.test_asr_connectivity(query_db, overrides=overrides)

    @classmethod
    async def test_feishu_config_services(
        cls,
        query_db: AsyncSession,
        override_model: MeetingAIConfigModel | None = None,
    ) -> dict[str, Any]:
        """仅测试飞书配置连通性（支持表单实时凭证/Webhook），不探测大模型或企微。"""
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        overrides = cls._build_test_overrides(override_model)
        return await AIProviderFactory.test_feishu_connectivity(query_db, overrides=overrides)

    @classmethod
    async def preview_tts_config_services(
        cls,
        query_db: AsyncSession,
        override_model: MeetingTTSPreviewRequestModel | None = None,
    ) -> dict[str, Any]:
        """按当前或表单实时 TTS 配置合成试听音频，返回音频 base64 与实际生效供应商。"""
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        overrides = cls._build_test_overrides(override_model)
        sample_text = ''
        if override_model is not None:
            raw_text = getattr(override_model, 'sample_text', None)
            if raw_text:
                sample_text = str(raw_text)
        return await AIProviderFactory.preview_tts(query_db, overrides=overrides, sample_text=sample_text)

    @classmethod
    async def check_service_health_services(cls, query_db: AsyncSession) -> dict[str, Any]:
        """轻量探测当前语音服务（ASR）与大模型服务（LLM）可达状态。"""
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        return await AIProviderFactory.check_service_health(query_db)

    @classmethod
    async def list_feishu_chats_services(cls, query_db: AsyncSession) -> list[dict[str, Any]]:
        """
        获取可选飞书群列表（real 模式查飞书开放平台，mock 模式返回演示群）。

        :param query_db: 异步数据库会话
        :return: 飞书群字典列表
        """
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        return await FeishuService.list_chats(query_db)

    @classmethod
    async def _upsert_config_values(
        cls,
        query_db: AsyncSession,
        redis: aioredis.Redis | None,
        updates: dict[str, tuple[str, str]],
        operator_name: str = '',
    ) -> None:
        """批量写入或更新指定的 sys_config 项，并刷新 Redis 缓存与 AIProviderFactory。"""
        existing_map = await cls._fetch_meeting_configs(query_db)
        now = TimezoneUtil.utc_now()
        try:
            for config_key, (config_value, default_name) in updates.items():
                existing_row = existing_map.get(config_key)
                if existing_row is not None:
                    existing_row.config_value = config_value
                    existing_row.update_by = operator_name
                    existing_row.update_time = now
                else:
                    query_db.add(
                        SysConfig(
                            config_name=default_name,
                            config_key=config_key,
                            config_value=config_value,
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

        if redis is not None:
            await RedisUtil.init_sys_config(redis)

        try:
            from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

            await AIProviderFactory.load_config(query_db)
        except Exception as exc:
            logger.warning(f'AIProviderFactory 重新加载配置时出现提示: {exc}')

    @classmethod
    async def start_feishu_qr_bind_services(
        cls,
        *,
        redis: aioredis.Redis | None,
        operator_user_id: int,
        brand: str = 'feishu',
    ) -> dict[str, Any]:
        """发起飞书扫码一键绑定会话。"""
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        return await FeishuService.start_qr_bind_session(
            redis=redis,
            operator_user_id=operator_user_id,
            brand=brand,
        )

    @classmethod
    async def poll_feishu_qr_bind_services(
        cls,
        query_db: AsyncSession,
        *,
        redis: aioredis.Redis | None,
        session_id: str,
        operator_user_id: int,
        operator_name: str = '',
    ) -> dict[str, Any]:
        """
        轮询飞书扫码状态；一旦扫码确认成功，自动将 AppID/AppSecret 写入系统配置并校验连通性。
        """
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        poll_res = await FeishuService.poll_qr_bind_session(
            redis=redis,
            session_id=session_id,
            operator_user_id=operator_user_id,
        )
        if poll_res.get('status') != 'completed':
            return {
                'status': poll_res.get('status', 'failed'),
                'message': poll_res.get('message', ''),
                'interval': int(poll_res.get('interval') or 5),
            }

        app_id = str(poll_res['client_id'])
        app_secret = str(poll_res['client_secret'])
        bot_info = await FeishuService.fetch_bot_info(app_id, app_secret)
        bot_name = bot_info.get('botName', '')
        bot_avatar = bot_info.get('botAvatar', '')

        await cls._upsert_config_values(
            query_db,
            redis,
            updates={
                'meeting.feishu.mode': ('real', '飞书联动-同步模式'),
                'meeting.feishu.app_id': (app_id, '飞书联动-AppID'),
                'meeting.feishu.app_secret': (app_secret, '飞书联动-AppSecret'),
                'meeting.feishu.bot_name': (bot_name, '飞书联动-机器人名称'),
                'meeting.feishu.bot_avatar': (bot_avatar, '飞书联动-机器人头像'),
            },
            operator_name=operator_name,
        )

        # 即时校验凭证连通性并尝试拉取群列表（刚创建的应用尚未进群时返回空列表不报错）
        cfg = await AIProviderFactory.load_config(query_db)
        probe = await AIProviderFactory._probe_feishu(cfg)
        chats: list[dict[str, Any]] = []
        if probe.get('feishuOk'):
            try:
                chats = await FeishuService.list_chats(query_db)
            except Exception as exc:
                logger.info(f'飞书扫码绑定成功，首次拉取群列表暂不可用（通常因机器人尚未入群）: {exc}')

        return {
            'status': 'completed',
            'message': '飞书扫码绑定成功，凭证已自动保存并即时生效',
            'interval': int(poll_res.get('interval') or 5),
            'appId': app_id,
            'botName': bot_name,
            'botAvatar': bot_avatar,
            'openId': poll_res.get('open_id') or '',
            'tenantBrand': poll_res.get('tenant_brand') or 'feishu',
            'feishuOk': bool(probe.get('feishuOk')),
            'feishuMessage': str(probe.get('feishuMessage') or ''),
            'chats': chats,
        }

    @classmethod
    async def unbind_feishu_services(
        cls,
        query_db: AsyncSession,
        *,
        redis: aioredis.Redis | None,
        operator_name: str = '',
    ) -> MeetingAIConfigModel:
        """解除当前飞书绑定：清空 AppID / AppSecret / 机器人信息 / 默认群并切回 mock 模式。"""
        await cls._upsert_config_values(
            query_db,
            redis,
            updates={
                'meeting.feishu.mode': ('mock', '飞书联动-同步模式'),
                'meeting.feishu.app_id': ('', '飞书联动-AppID'),
                'meeting.feishu.app_secret': ('', '飞书联动-AppSecret'),
                'meeting.feishu.bot_name': ('', '飞书联动-机器人名称'),
                'meeting.feishu.bot_avatar': ('', '飞书联动-机器人头像'),
                'meeting.feishu.default_chat_id': ('', '飞书联动-默认纪要接收群ID'),
            },
            operator_name=operator_name,
        )
        return await cls.get_ai_config_services(query_db)

    @classmethod
    async def test_feishu_webhook_services(
        cls,
        query_db: AsyncSession,
        *,
        webhook_url: str | None = None,
        webhook_secret: str | None = None,
    ) -> dict[str, Any]:
        """向飞书群自定义机器人 Webhook 发送一张真实测试卡片（优先使用表单实时参数，留空则回退数据库配置）。"""
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        cfg = await AIProviderFactory.load_config(query_db)
        effective_url = (webhook_url or '').strip() or cfg.feishu_webhook_url
        if cls.is_masked_or_empty(webhook_secret):
            effective_secret = cfg.feishu_webhook_secret
        else:
            effective_secret = str(webhook_secret or '').strip()

        return await FeishuService.send_webhook_test_card(effective_url, effective_secret)

    @classmethod
    async def test_wecom_webhook_services(
        cls,
        query_db: AsyncSession,
        *,
        webhook_url: str | None = None,
        webhook_secret: str | None = None,
    ) -> dict[str, Any]:
        """向企微群机器人 Webhook 发送一张真实测试消息（优先使用表单实时参数，留空则回退数据库配置）。"""
        from module_push.wecom_channel import WeComChannel  # noqa: PLC0415

        existing_map = await cls._fetch_meeting_configs(query_db)
        cfg_url = (existing_map.get('meeting.push.wecom.webhook_url').config_value or '').strip() if existing_map.get(
            'meeting.push.wecom.webhook_url'
        ) else ''
        cfg_secret_row = existing_map.get('meeting.push.wecom.secret')
        cfg_secret = (cfg_secret_row.config_value or '').strip() if cfg_secret_row else ''
        effective_url = (webhook_url or '').strip() or cfg_url
        if not effective_url:
            return {
                'ok': False,
                'mode': 'real',
                'latencyMs': 0,
                'message': '请先填写企业微信群机器人 Webhook 地址',
            }
        effective_secret = cfg_secret if cls.is_masked_or_empty(webhook_secret) else str(webhook_secret or '').strip()

        channel = WeComChannel(webhook_url=effective_url, secret=effective_secret)
        start = time.perf_counter()
        res = await channel.test_connection(query_db)
        latency_ms = int((time.perf_counter() - start) * 1000)
        merged = dict(res or {})
        merged['ok'] = bool(merged.get('ok', True))
        merged['latencyMs'] = latency_ms
        merged['message'] = merged.get('message') or '企微群机器人测试消息已发送'
        return merged
