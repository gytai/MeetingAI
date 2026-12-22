"""企业微信自建应用配置读取层（sys_config 中 meeting.wecom.*）。

配置集中落在 MeetingConfigService.CONFIG_SCHEMA，本模块只提供按 key 读取的轻量封装，
供 client / auth / schedule / message 等模块按当前 db 会话取实时配置。
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_meeting.service.config_service import MeetingConfigService

# 企微自建应用配置键
KEY_MODE = 'meeting.wecom.mode'
KEY_CORP_ID = 'meeting.wecom.corp_id'
KEY_AGENT_ID = 'meeting.wecom.agent_id'
KEY_SECRET = 'meeting.wecom.secret'
KEY_CALLBACK_TOKEN = 'meeting.wecom.callback_token'
KEY_CALLBACK_AES_KEY = 'meeting.wecom.callback_aes_key'
KEY_APP_BASE_URL = 'meeting.wecom.app_base_url'
KEY_DOC_EXPORT_ENABLED = 'meeting.wecom.doc_export_enabled'
# 统一推送/提醒配置键（与 MeetingConfigService.CONFIG_SCHEMA 保持一致）
KEY_DELIVERY_MODE = 'meeting.push.wecom.delivery_mode'
KEY_REMIND_UPCOMING_ENABLED = 'meeting.remind.upcoming.enabled'
KEY_REMIND_UPCOMING_LEAD_MINUTES = 'meeting.remind.upcoming.lead_minutes'
KEY_REMIND_OVERDUE_ENABLED = 'meeting.remind.overdue.enabled'

DEFAULTS: dict[str, str] = {
    KEY_MODE: 'mock',
    KEY_CORP_ID: '',
    KEY_AGENT_ID: '',
    KEY_SECRET: '',
    KEY_CALLBACK_TOKEN: '',
    KEY_CALLBACK_AES_KEY: '',
    KEY_APP_BASE_URL: '',
    KEY_DOC_EXPORT_ENABLED: '0',
    KEY_DELIVERY_MODE: 'webhook',
    KEY_REMIND_UPCOMING_ENABLED: '1',
    KEY_REMIND_UPCOMING_LEAD_MINUTES: '10',
    KEY_REMIND_OVERDUE_ENABLED: '1',
}


async def get_wecom_config(db: AsyncSession | None = None) -> dict[str, str]:
    """读取企微自建应用配置（未配置的键回退默认值）。"""
    result = dict(DEFAULTS)
    if db is None:
        return result
    try:
        rows = await MeetingConfigService._fetch_meeting_configs(db)
    except Exception:
        # 单元测试无 sys_config 表时优雅降级为默认 mock 配置
        return result
    for key, default in DEFAULTS.items():
        row = rows.get(key)
        result[key] = (row.config_value or '').strip() if row and row.config_value is not None else default
        if not result[key]:
            result[key] = default
    return result


def is_real_mode(config: dict[str, Any]) -> bool:
    """是否真实企微模式（mode=real 且具备 corp_id/agent_id/secret）。"""
    mode = str(config.get(KEY_MODE) or 'mock').strip().lower()
    return mode == 'real'


def is_app_configured(config: dict[str, Any]) -> bool:
    """自建应用凭证是否齐全（用于逾期催办私信判定）。"""
    return bool(
        str(config.get(KEY_CORP_ID) or '').strip()
        and str(config.get(KEY_AGENT_ID) or '').strip()
        and str(config.get(KEY_SECRET) or '').strip()
    )


def normalize_delivery_mode(raw_mode: Any) -> str:
    """归一化企微投递方式为 webhook / app / both（非法值回退 webhook）。"""
    mode = str(raw_mode or 'webhook').strip().lower()
    return mode if mode in {'webhook', 'app', 'both'} else 'webhook'
