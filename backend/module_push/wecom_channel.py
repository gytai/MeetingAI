"""企业微信群机器人推送通道（Webhook + secret 签名）。

企微群机器人当前仅支持单向推送（文本/markdown/卡片），Webhook 读不回任务状态，
因此 `update_task_status` 视为不支持（调用方据此记录缺口，不静默降级）。
未配置 Webhook 或开关关闭时走 mock 模式，返回按内容哈希的稳定假回执，便于本地演示与测试。
"""

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_push.channel import PushChannel
from utils.time_util import TimezoneUtil

_WECOM_WEBHOOK_PREFIX = 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send'


class WeComChannel(PushChannel):
    """企业微信群机器人 Webhook 通道。"""

    name = 'wecom'

    def __init__(self, webhook_url: str = '', secret: str = '') -> None:
        self.webhook_url = (webhook_url or '').strip()
        self.secret = (secret or '').strip()

    @property
    def is_mock(self) -> bool:
        return not self.webhook_url

    @staticmethod
    def build_signature(secret: str, timestamp: int | None = None) -> tuple[str, str]:
        """企微机器人签名：HMAC-SHA256(key=secret, msg=f'{timestamp}\\n{secret}') 后 base64 再 urlencode。"""
        ts = str(timestamp if timestamp is not None else int(time.time()))
        digest = hmac.new(secret.encode('utf-8'), f'{ts}\n{secret}'.encode('utf-8'), digestmod=hashlib.sha256).digest()
        return ts, urllib.parse.quote_plus(base64.b64encode(digest).decode('utf-8'))

    def _signed_url(self) -> str:
        url = self.webhook_url
        if self.secret:
            ts, sign = self.build_signature(self.secret)
            sep = '&' if '?' in url else '?'
            url = f'{url}{sep}timestamp={ts}&sign={sign}'
        return url

    @staticmethod
    def _mock_receipt(payload: dict[str, Any]) -> dict[str, Any]:
        """按内容哈希生成稳定假回执：同样内容重复推送得到相同 msgId。"""
        digest = hashlib.sha256(repr(sorted(payload.items())).encode('utf-8')).hexdigest()[:16]
        return {'ok': True, 'mode': 'mock', 'msgId': f'wecom_mock_{digest}', 'channel': 'wecom'}

    async def _send(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.is_mock:
            return self._mock_receipt(payload)
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(self._signed_url(), json=payload)
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None):
            raise RuntimeError(f'企微群机器人发送失败：{body.get("errmsg") or body}（errcode={body.get("errcode")}）')
        return {'ok': True, 'mode': 'real', 'msgId': str(body.get('msgId') or ''), 'channel': self.name}

    async def push_card(
        self,
        db: AsyncSession,
        *,
        title: str,
        markdown: str,
        note: str = '',
        url: str = '',
    ) -> dict[str, Any]:
        content = f'**{title}**\n{markdown}'
        if note:
            content += f'\n<font color="info">{note}</font>'
        if url:
            content += f'\n[查看详情]({url})'
        return await self._send({'msgtype': 'markdown', 'markdown': {'content': content[:4000]}})

    async def push_text(self, db: AsyncSession, text: str) -> dict[str, Any]:
        return await self._send({'msgtype': 'text', 'text': {'content': text[:2000]}})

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
        # 企微群机器人无法创建原生任务，退化为 markdown 提醒并明确标注缺口
        lines = [f'**{title}**']
        if assignee_name:
            lines.append(f'负责人：{assignee_name}')
        if due_date:
            lines.append(f'截止：{due_date}')
        if detail:
            lines.append(detail)
        lines.append('> 企微通道暂不支持原生任务，已推送提醒文本（任务状态回写请走飞书通道）')
        res = await self._send({'msgtype': 'markdown', 'markdown': {'content': '\n'.join(lines)[:4000]}})
        res['task_guid'] = ''
        res['supported'] = False
        return res

    async def update_task_status(self, db: AsyncSession, task_guid: str, status: str) -> dict[str, Any]:
        # 缺口：企微 Webhook 读不回/写不了任务状态，显式返回不支持，由调用方记录而非静默降级
        return {'ok': False, 'supported': False, 'mode': 'real' if not self.is_mock else 'mock', 'channel': self.name}

    async def test_connection(self, db: AsyncSession) -> dict[str, Any]:
        now_str = TimezoneUtil.utc_now().strftime('%Y-%m-%d %H:%M UTC')
        res = await self._send(
            {
                'msgtype': 'markdown',
                'markdown': {'content': f'✅ 小美同学智能会议助手 · 企微通道连通测试成功\n> {now_str}'},
            }
        )
        res['message'] = '企微连通测试消息已发送' if not self.is_mock else '企微通道处于 mock 模式，返回稳定假回执'
        return res

    # --------------------- 自建应用私信（方案 1 全闭环） ---------------------

    async def push_to_users(
        self,
        db: AsyncSession,
        *,
        userids: list[str],
        title: str,
        markdown: str,
        url: str = '',
    ) -> dict[str, Any]:
        """通过企微自建应用给指定 userid 私发消息。

        委托 module_wecom.message_service（mock/real 双模式），不改变本类既有
        Webhook 群推接口与行为。未配置自建应用时 message_service 以 mock 模式工作。
        """
        from module_wecom.message_service import WeComMessageService  # noqa: PLC0415

        content = f'**{title}**\n{markdown}'
        if url:
            content += f'\n[查看详情]({url})'
        return await WeComMessageService._send(
            db,
            userids=userids,
            payload=WeComMessageService._markdown_payload(content),
        )

    async def push_action_card_to_user(
        self,
        db: AsyncSession,
        *,
        userid: str,
        task_title: str,
        task_id: str,
        meeting_title: str = '',
    ) -> dict[str, Any]:
        """给责任人私发按钮交互卡片（委托 module_wecom.message_service）。"""
        from module_wecom.message_service import WeComMessageService  # noqa: PLC0415

        return await WeComMessageService.send_action_interactive_card(
            db,
            userid=userid,
            task_title=task_title,
            task_id=task_id,
            meeting_title=meeting_title,
        )