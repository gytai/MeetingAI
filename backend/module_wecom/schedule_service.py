"""企业微信日程同步服务（oa/schedule/add|update|del）。

- mock 模式：返回确定性 schedule_id（按 meeting_id 派生），零密钥可演示/单测；
- real 模式：httpx.AsyncClient 调用企微开放平台，失败向上抛错由调用方降级为告警。
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_wecom.client import WeComClient
from module_wecom.config import get_wecom_config, is_real_mode


class WeComScheduleService:
    """企微日程增删改服务。"""

    @staticmethod
    def mock_schedule_id(meeting_id: int) -> str:
        digest = hashlib.md5(f'wecom-schedule-{meeting_id}'.encode('utf-8')).hexdigest()[:16]
        return f'wecom_sched_{digest}'

    @staticmethod
    def _format_time(value: datetime | None) -> str:
        """企微日程要求秒级时间戳字符串。"""
        if value is None:
            return ''
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        try:
            return str(int(dt.timestamp()))
        except (ValueError, OSError, OverflowError):
            return ''

    @classmethod
    def _build_attendees(cls, attendees: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in attendees or []:
            userid = str(item.get('wecom_userid') or item.get('wecomUserId') or '').strip()
            if userid:
                result.append({'userid': userid})
        return result

    @classmethod
    async def create_schedule(
        cls,
        db: AsyncSession,
        *,
        meeting_id: int,
        title: str,
        start_time: datetime | None,
        end_time: datetime | None = None,
        location: str = '',
        description: str = '',
        attendees: list[dict[str, Any]] | None = None,
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """创建企微日程，返回 {'ok', 'schedule_id', 'mode'}。"""
        config = await get_wecom_config(db)
        if not is_real_mode(config):
            return {
                'ok': True,
                'mode': 'mock',
                'schedule_id': cls.mock_schedule_id(meeting_id),
            }
        client = WeComClient(config, redis=redis)
        token = await client.get_access_token()
        payload: dict[str, Any] = {
            'starttime': cls._format_time(start_time),
            'endtime': cls._format_time(end_time) or cls._format_time(start_time),
            'title': title[:128],
            'description': description[:1000],
            'location': location[:128],
            'reminders': {'is_remind': 1, 'remind_before_event_secs': 15 * 60},
        }
        meeting_attendees = cls._build_attendees(attendees)
        if meeting_attendees:
            payload['attendees'] = meeting_attendees
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(
                'https://qyapi.weixin.qq.com/cgi-bin/oa/schedule/add',
                params={'access_token': token},
                json={'schedule': payload},
            )
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None):
            raise RuntimeError(f'企微日程创建失败：{body}')
        schedule_id = str((body.get('schedule') or {}).get('schedule_id') or body.get('schedule_id') or '')
        return {'ok': True, 'mode': 'real', 'schedule_id': schedule_id}

    @classmethod
    async def update_schedule(
        cls,
        db: AsyncSession,
        *,
        schedule_id: str,
        meeting_id: int,
        title: str,
        start_time: datetime | None,
        end_time: datetime | None = None,
        location: str = '',
        description: str = '',
        attendees: list[dict[str, Any]] | None = None,
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """更新企微日程；mock 模式下返回确定性 schedule_id。"""
        config = await get_wecom_config(db)
        if not is_real_mode(config):
            return {'ok': True, 'mode': 'mock', 'schedule_id': schedule_id or cls.mock_schedule_id(meeting_id)}
        client = WeComClient(config, redis=redis)
        token = await client.get_access_token()
        payload: dict[str, Any] = {
            'schedule_id': schedule_id,
            'starttime': cls._format_time(start_time),
            'endtime': cls._format_time(end_time) or cls._format_time(start_time),
            'title': title[:128],
            'description': description[:1000],
            'location': location[:128],
            'reminders': {'is_remind': 1, 'remind_before_event_secs': 15 * 60},
        }
        meeting_attendees = cls._build_attendees(attendees)
        if meeting_attendees:
            payload['attendees'] = meeting_attendees
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(
                'https://qyapi.weixin.qq.com/cgi-bin/oa/schedule/update',
                params={'access_token': token},
                json={'schedule': payload},
            )
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None):
            raise RuntimeError(f'企微日程更新失败：{body}')
        return {'ok': True, 'mode': 'real', 'schedule_id': schedule_id}

    @classmethod
    async def delete_schedule(
        cls,
        db: AsyncSession,
        *,
        schedule_id: str,
        meeting_id: int,
        redis: Any | None = None,
    ) -> dict[str, Any]:
        """删除企微日程；mock 模式返回稳定成功回执。"""
        config = await get_wecom_config(db)
        if not is_real_mode(config):
            return {'ok': True, 'mode': 'mock', 'schedule_id': schedule_id}
        client = WeComClient(config, redis=redis)
        token = await client.get_access_token()
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(
                'https://qyapi.weixin.qq.com/cgi-bin/oa/schedule/del',
                params={'access_token': token},
                json={'schedule_id': schedule_id},
            )
            resp.raise_for_status()
            body = resp.json()
        if body.get('errcode') not in (0, None):
            raise RuntimeError(f'企微日程删除失败：{body}')
        return {'ok': True, 'mode': 'real', 'schedule_id': schedule_id}
