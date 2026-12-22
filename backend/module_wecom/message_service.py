"""企业微信自建应用消息卡片服务。

- send_meeting_reminder_card：会前提醒卡片（含同系列未完成待办预览 + 进入会议室链接）；
- send_minutes_card_to_users：纪要卡片群发已绑定参会人；
- send_action_interactive_card：按钮交互卡片（start_action / complete_action，绑定唯一 task_id）；
- update_action_card：用 response_code 原地更新卡片为处理中/已完成；
- send_overdue_reminder_to_user：逾期待办私发催办卡片。

mock 模式返回稳定 msgId / response_code，零密钥本地可演示；real 模式走 httpx 调 message/send。
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_wecom.client import WeComClient
from module_wecom.config import KEY_AGENT_ID, get_wecom_config, is_real_mode
from utils.time_util import TimezoneUtil


def _stable_id(prefix: str, *parts: Any) -> str:
    digest = hashlib.md5('|'.join(str(p) for p in parts).encode('utf-8')).hexdigest()[:16]
    return f'{prefix}_{digest}'


class WeComMessageService:
    """企微自建应用消息服务。"""

    @classmethod
    async def _send(
        cls,
        db: AsyncSession,
        *,
        userids: list[str],
        payload: dict[str, Any],
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """统一发送入口：mock 返回稳定回执；real 调 message/send。"""
        config = await get_wecom_config(db)
        targets = [u for u in (userids or []) if str(u).strip()]
        if not targets:
            return {'ok': True, 'mode': 'mock' if not is_real_mode(config) else 'real', 'sent': 0, 'msgId': ''}
        if not is_real_mode(config):
            msg_id = _stable_id('wecom_msg', ','.join(sorted(targets)), repr(sorted(payload.items())))
            return {'ok': True, 'mode': 'mock', 'sent': len(targets), 'msgId': msg_id}

        client = WeComClient(config, redis=redis)
        token = await client.get_access_token()
        body = dict(payload)
        body['touser'] = '|'.join(targets)
        body['agentid'] = str(config.get(KEY_AGENT_ID) or '').strip()
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(
                'https://qyapi.weixin.qq.com/cgi-bin/message/send',
                params={'access_token': token},
                json=body,
            )
            resp.raise_for_status()
            result = resp.json()
        if result.get('errcode') not in (0, None):
            return {'ok': False, 'mode': 'real', 'sent': 0, 'error': str(result)}
        return {'ok': True, 'mode': 'real', 'sent': len(targets), 'msgId': str(result.get('msgid') or '')}

    @staticmethod
    def _text_payload(content: str) -> dict[str, Any]:
        return {'msgtype': 'text', 'text': {'content': content[:2048]}}

    @staticmethod
    def _markdown_payload(content: str) -> dict[str, Any]:
        return {'msgtype': 'markdown', 'markdown': {'content': content[:4096]}}

    @classmethod
    async def send_meeting_reminder_card(
        cls,
        db: AsyncSession,
        *,
        userids: list[str],
        meeting_title: str,
        start_time: str,
        meeting_url: str = '',
        pending_actions: list[dict[str, Any]] | None = None,
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """会前提醒卡片：含同系列未完成待办预览与进入会议室链接。"""
        lines = [
            f'**📅 会议提醒：{meeting_title}**',
            f'开始时间：{start_time}',
        ]
        pending = pending_actions or []
        if pending:
            lines.append(f'\n> 上次同系列未完成待办（{len(pending)} 项）：')
            for item in pending[:5]:
                lines.append(f'- {item.get("task_title") or item.get("taskTitle") or "待办"}')
        if meeting_url:
            lines.append(f'\n[点击进入会议室]({meeting_url})')
        return await cls._send(db, userids=userids, payload=cls._markdown_payload('\n'.join(lines)), redis=redis)

    @classmethod
    async def send_minutes_card_to_users(
        cls,
        db: AsyncSession,
        *,
        userids: list[str],
        meeting_title: str,
        minutes_url: str,
        summary: str = '',
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """纪要卡片群发全体已绑定参会人。"""
        lines = [
            f'**📝 会议纪要已生成：{meeting_title}**',
            summary[:500],
        ]
        if minutes_url:
            lines.append(f'\n[查看完整纪要]({minutes_url})')
        return await cls._send(db, userids=userids, payload=cls._markdown_payload('\n'.join(lines)), redis=redis)

    @classmethod
    async def send_action_interactive_card(
        cls,
        db: AsyncSession,
        *,
        userid: str,
        task_title: str,
        task_id: str,
        meeting_title: str = '',
        due_date: str = '',
        url: str = '',
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """给责任人私发按钮交互卡片（button_interaction），绑定唯一 task_id。"""
        card = {
            'card_type': 'button_interaction',
            'source_desc': '小美同学智能会议助手',
            'title': '待办任务提醒',
            'task_id': task_id,
            'subtitle_text': meeting_title[:64],
            'main_title': {'title': task_title[:64], 'desc': due_date or ''},
            'button_list': [
                {'type': 1, 'key': f'start_action:{task_id}', 'text': '开始处理'},
                {'type': 1, 'key': f'complete_action:{task_id}', 'text': '标记已完成'},
            ],
        }
        if url:
            card['card_action'] = {'type': 1, 'url': url}
        payload = {'msgtype': 'template_card', 'template_card': card}
        res = await cls._send(db, userids=[userid], payload=payload, redis=redis)
        res['task_id'] = task_id
        res['response_code'] = _stable_id('wecom_resp', task_id)
        return res

    @classmethod
    async def update_action_card(
        cls,
        db: AsyncSession,
        *,
        response_code: str,
        status: str,
        task_title: str = '',
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """用回调 response_code 把卡片原地更新为「处理中」或「已完成」。"""
        text = '✅ 已完成' if status == '2' else '🔄 处理中'
        config = await get_wecom_config(db)
        if not is_real_mode(config):
            return {
                'ok': True,
                'mode': 'mock',
                'response_code': response_code,
                'status': status,
            }
        client = WeComClient(config, redis=redis)
        token = await client.get_access_token()
        payload = {
            'response_code': response_code,
            'template_card': {
                'card_type': 'text_notice',
                'main_title': {'title': task_title[:64] or '待办任务状态更新', 'desc': text},
            },
        }
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(
                'https://qyapi.weixin.qq.com/cgi-bin/message/update_template_card',
                params={'access_token': token},
                json=payload,
            )
            resp.raise_for_status()
            result = resp.json()
        if result.get('errcode') not in (0, None):
            return {'ok': False, 'mode': 'real', 'error': str(result)}
        return {'ok': True, 'mode': 'real', 'response_code': response_code, 'status': status}

    @classmethod
    async def send_overdue_reminder_to_user(
        cls,
        db: AsyncSession,
        *,
        userid: str,
        task_title: str,
        meeting_title: str = '',
        due_date: str = '',
        todos_url: str = '',
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """给责任人私发逾期待办催办卡片。"""
        lines = [
            f'⏰ **待办催办：{task_title}**',
            f'所属会议：{meeting_title}',
            f'截止日期：{due_date}（已逾期）',
        ]
        if todos_url:
            lines.append(f'[查看待办列表]({todos_url})')
        lines.append(f'> 发送时间：{TimezoneUtil.utc_now().strftime("%Y-%m-%d %H:%M UTC")}')
        return await cls._send(db, userids=[userid], payload=cls._markdown_payload('\n'.join(lines)), redis=redis)
