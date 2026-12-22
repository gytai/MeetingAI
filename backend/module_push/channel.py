"""统一推送通道抽象（PushChannel）。

纪要推送、待办提醒/催办一律通过通道抽象下发，通道启用与参数全部走 sys_config：

- ``meeting.push.feishu.enabled``：飞书通道开关（默认 ``1`` 开启，沿用既有飞书联动配置）；
- ``meeting.push.wecom.enabled``：企微通道开关（默认 ``0`` 关闭，real 接入选型后补）；
- ``meeting.push.wecom.webhook_url``：企微群机器人 Webhook 地址；
- ``meeting.push.wecom.secret``：企微机器人签名密钥（敏感，脱敏返回）。
"""

from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.config_do import SysConfig
from utils.log_util import logger

PUSH_FEISHU_ENABLED_KEY = 'meeting.push.feishu.enabled'
PUSH_WECOM_ENABLED_KEY = 'meeting.push.wecom.enabled'
PUSH_WECOM_WEBHOOK_URL_KEY = 'meeting.push.wecom.webhook_url'
PUSH_WECOM_SECRET_KEY = 'meeting.push.wecom.secret'
PUSH_WECOM_DELIVERY_MODE_KEY = 'meeting.push.wecom.delivery_mode'
REMIND_UPCOMING_ENABLED_KEY = 'meeting.remind.upcoming.enabled'
REMIND_UPCOMING_LEAD_MINUTES_KEY = 'meeting.remind.upcoming.lead_minutes'
REMIND_OVERDUE_ENABLED_KEY = 'meeting.remind.overdue.enabled'


class PushChannel(ABC):
    """推送通道统一接口：推卡片/文本、建任务、更新任务状态、测连通。"""

    #: 通道标识（feishu / wecom），用于日志与 mt_action_reminder.channel 记录
    name: str = ''

    @abstractmethod
    async def push_card(
        self,
        db: AsyncSession,
        *,
        title: str,
        markdown: str,
        note: str = '',
        url: str = '',
    ) -> dict[str, Any]:
        """推送一张卡片/富文本消息，返回 ``{'ok', 'mode', ...}``。"""

    @abstractmethod
    async def push_text(self, db: AsyncSession, text: str) -> dict[str, Any]:
        """推送纯文本消息，返回 ``{'ok', 'mode', ...}``。"""

    @abstractmethod
    async def create_task(
        self,
        db: AsyncSession,
        *,
        title: str,
        detail: str = '',
        assignee_name: str = '',
        open_id: str = '',
        due_date: str | None = None,
    ) -> dict[str, Any]:
        """创建待办任务，返回 ``{'ok', 'task_guid', ...}``。"""

    async def update_task_status(self, db: AsyncSession, task_guid: str, status: str) -> dict[str, Any]:
        """更新任务状态；通道不支持时返回 ``{'ok': False, 'supported': False}``。"""
        return {'ok': False, 'supported': False, 'mode': self.name}

    @abstractmethod
    async def test_connection(self, db: AsyncSession) -> dict[str, Any]:
        """连通性测试，返回 ``{'ok', 'message', ...}``。"""


async def load_push_settings(db: AsyncSession) -> dict[str, str]:
    """读取推送通道与提醒相关 sys_config 开关/参数（缺省：飞书开、企微关、webhook 投递）。"""
    keys = [
        PUSH_FEISHU_ENABLED_KEY,
        PUSH_WECOM_ENABLED_KEY,
        PUSH_WECOM_WEBHOOK_URL_KEY,
        PUSH_WECOM_SECRET_KEY,
        PUSH_WECOM_DELIVERY_MODE_KEY,
        REMIND_UPCOMING_ENABLED_KEY,
        REMIND_UPCOMING_LEAD_MINUTES_KEY,
        REMIND_OVERDUE_ENABLED_KEY,
    ]
    rows = (
        (await db.execute(select(SysConfig).where(SysConfig.config_key.in_(keys)))).scalars().all()
    )
    stored = {row.config_key: (row.config_value or '') for row in rows if row.config_key}
    return {
        'feishu_enabled': stored.get(PUSH_FEISHU_ENABLED_KEY, '1').strip() or '1',
        'wecom_enabled': stored.get(PUSH_WECOM_ENABLED_KEY, '0').strip() or '0',
        'wecom_webhook_url': stored.get(PUSH_WECOM_WEBHOOK_URL_KEY, '').strip(),
        'wecom_secret': stored.get(PUSH_WECOM_SECRET_KEY, '').strip(),
        'wecom_delivery_mode': stored.get(PUSH_WECOM_DELIVERY_MODE_KEY, 'webhook').strip() or 'webhook',
        'remind_upcoming_enabled': stored.get(REMIND_UPCOMING_ENABLED_KEY, '1').strip() or '1',
        'remind_upcoming_lead_minutes': stored.get(REMIND_UPCOMING_LEAD_MINUTES_KEY, '10').strip() or '10',
        'remind_overdue_enabled': stored.get(REMIND_OVERDUE_ENABLED_KEY, '1').strip() or '1',
    }


async def get_enabled_channels(db: AsyncSession) -> list[PushChannel]:
    """按 sys_config 开关返回已启用的推送通道列表（飞书在前、企微在后）。"""
    from module_push.feishu_channel import FeishuChannel  # noqa: PLC0415
    from module_push.wecom_channel import WeComChannel  # noqa: PLC0415

    settings = await load_push_settings(db)
    channels: list[PushChannel] = []
    if settings['feishu_enabled'] in ('1', 'true', 'True'):
        channels.append(FeishuChannel())
    if settings['wecom_enabled'] in ('1', 'true', 'True'):
        channels.append(WeComChannel(webhook_url=settings['wecom_webhook_url'], secret=settings['wecom_secret']))
    if not channels:
        logger.info('推送通道全部关闭，纪要推送与催办将不产生外部消息')
    return channels