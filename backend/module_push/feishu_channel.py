"""飞书推送通道：包装现有 FeishuService 的卡片/文本/任务能力。"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_push.channel import PushChannel
from utils.log_util import logger


class FeishuChannel(PushChannel):
    """基于现有飞书联动配置（meeting.feishu.*）的推送通道。"""

    name = 'feishu'

    @staticmethod
    async def _feishu_creds(db: AsyncSession) -> tuple[str, str, str]:
        from module_ai.providers.factory import AIProviderFactory  # noqa: PLC0415

        cfg = await AIProviderFactory.load_config(db)
        return cfg.feishu_mode, cfg.feishu_webhook_url, cfg.feishu_webhook_secret

    async def push_card(
        self,
        db: AsyncSession,
        *,
        title: str,
        markdown: str,
        note: str = '',
        url: str = '',
    ) -> dict[str, Any]:
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        mode, webhook_url, webhook_secret = await self._feishu_creds(db)
        elements: list[dict[str, Any]] = [{'tag': 'markdown', 'content': markdown}]
        if note:
            elements.append({'tag': 'note', 'elements': [{'tag': 'plain_text', 'content': note}]})
        if url:
            elements.append(
                {
                    'tag': 'action',
                    'actions': [{'tag': 'button', 'text': {'tag': 'plain_text', 'content': '查看详情'}, 'type': 'primary', 'url': url}],
                }
            )
        card = {
            'config': {'wide_screen_mode': True},
            'header': {'title': {'tag': 'plain_text', 'content': title}, 'template': 'blue'},
            'elements': elements,
        }
        if webhook_url:
            await FeishuService._post_webhook_card(webhook_url, card=card, webhook_secret=webhook_secret)
            return {'ok': True, 'mode': 'webhook', 'channel': self.name}
        if mode == 'mock':
            return {'ok': True, 'mode': 'mock', 'channel': self.name}
        logger.warning('飞书通道未配置群机器人 Webhook，real 模式卡片推送暂跳过')
        return {'ok': True, 'mode': mode, 'channel': self.name, 'skipped': True}

    async def push_text(self, db: AsyncSession, text: str) -> dict[str, Any]:
        return await self.push_card(db, title='📌 会议待办提醒', markdown=text)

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
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        res = await FeishuService.sync_single_action(
            db,
            action_id=0,
            task_title=title,
            task_detail=detail,
            assignee_name=assignee_name,
            feishu_open_id=open_id,
            due_date=due_date,
        )
        return {'ok': True, 'mode': res.get('mode', 'mock'), 'task_guid': res.get('feishu_task_guid', ''), 'channel': self.name}

    async def update_task_status(self, db: AsyncSession, task_guid: str, status: str) -> dict[str, Any]:
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        mode = (await self._feishu_creds(db))[0]
        if mode != 'real':
            return {'ok': True, 'supported': True, 'mode': mode, 'channel': self.name}
        await FeishuService.set_task_completed(task_guid, completed=status == '2')
        return {'ok': True, 'supported': True, 'mode': 'real', 'channel': self.name}

    async def test_connection(self, db: AsyncSession) -> dict[str, Any]:
        from module_feishu.feishu_service import FeishuService  # noqa: PLC0415

        mode, webhook_url, webhook_secret = await self._feishu_creds(db)
        if webhook_url:
            return await FeishuService.send_webhook_test_card(webhook_url, webhook_secret)
        if mode == 'mock':
            return {'ok': True, 'message': '飞书通道处于 mock 模式，无需外部连通性验证'}
        return {'ok': True, 'message': '飞书 real 模式凭证已配置，未配置群机器人 Webhook，跳过实发测试'}