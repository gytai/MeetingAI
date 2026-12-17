"""
飞书开放平台联动服务（FeishuService）。

支持双运行模式（由 `sys_config` 的 `meeting.feishu.mode` 控制）：
- `mock` 模式：零配置本地模拟，返回稳定逼真的企业群列表、云文档链接、群卡片消息 ID 与任务 GUID，便于开箱演示；
- `real` 模式：通过 `httpx.AsyncClient` 获取 `tenant_access_token`，调用飞书 OpenAPI 完成群列表查询、
  创建 docx 云文档、推送交互式群卡片消息以及创建飞书任务 v2。
"""

import json
import uuid
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from module_ai.providers.factory import AIProviderFactory
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_FEISHU_API_BASE = 'https://open.feishu.cn/open-apis'

_DEMO_FEISHU_CHATS: list[dict[str, Any]] = [
    {
        'chatId': 'oc_demo_product_group',
        'name': '产品研发核心评审群',
        'description': 'Q2 智能硬件研发排期、预算与方案评审群',
        'memberCount': 18,
        'mode': 'mock',
    },
    {
        'chatId': 'oc_demo_exec_group',
        'name': '管理层周会群',
        'description': '跨部门经营复盘与重点项目决策同步群',
        'memberCount': 9,
        'mode': 'mock',
    },
    {
        'chatId': 'oc_demo_ops_group',
        'name': '交付与运维同步群',
        'description': '版本发布、安全压测与上线变更通知群',
        'memberCount': 24,
        'mode': 'mock',
    },
]


def _due_date_to_timestamp_str(due_date: str | None) -> str | None:
    """将 YYYY-MM-DD 转为飞书任务 v2 所需的毫秒时间戳字符串（默认当日 18:00 UTC+8）。"""
    if not due_date:
        return None
    s = str(due_date).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(f'{s}T10:00:00+00:00')
        return str(int(dt.timestamp() * 1000))
    except ValueError:
        return None


class FeishuService:
    """飞书群列表、云文档、群消息卡片与待办任务同步服务。"""

    @classmethod
    async def _resolve_mode_and_creds(cls, db: AsyncSession) -> tuple[str, str, str, str]:
        cfg = await AIProviderFactory.load_config(db)
        mode = cfg.feishu_mode
        if mode == 'real' and (not cfg.feishu_app_id or not cfg.feishu_app_secret):
            logger.warning('飞书配置为 real 模式但缺少 AppID/AppSecret，自动降级为 mock 模式')
            mode = 'mock'
        return mode, cfg.feishu_app_id, cfg.feishu_app_secret, cfg.feishu_default_chat_id

    @staticmethod
    async def _get_tenant_access_token(client: httpx.AsyncClient, app_id: str, app_secret: str) -> str:
        resp = await client.post(
            f'{_FEISHU_API_BASE}/auth/v3/tenant_access_token/internal',
            json={'app_id': app_id, 'app_secret': app_secret},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get('code') != 0 or not data.get('tenant_access_token'):
            raise RuntimeError(f'获取飞书 tenant_access_token 失败: {data.get("msg") or data}')
        return str(data['tenant_access_token'])

    @classmethod
    async def list_chats(cls, db: AsyncSession) -> list[dict[str, Any]]:
        """
        获取可选飞书群列表。

        - `mock` 模式：返回 3 个预置企业演示群；
        - `real` 模式：调用 `/open-apis/im/v1/chats`。
        """
        mode, app_id, app_secret, _ = await cls._resolve_mode_and_creds(db)
        if mode == 'mock':
            return [dict(item) for item in _DEMO_FEISHU_CHATS]

        async with httpx.AsyncClient(timeout=15.0) as client:
            token = await cls._get_tenant_access_token(client, app_id, app_secret)
            resp = await client.get(
                f'{_FEISHU_API_BASE}/im/v1/chats',
                params={'page_size': 50},
                headers={'Authorization': f'Bearer {token}'},
            )
            resp.raise_for_status()
            body = resp.json()
            if body.get('code') != 0:
                raise RuntimeError(f'查询飞书群列表失败: {body.get("msg") or body}')
            items = (body.get('data') or {}).get('items') or []
            return [
                {
                    'chatId': str(c.get('chat_id') or ''),
                    'name': str(c.get('name') or '未命名群聊'),
                    'description': str(c.get('description') or ''),
                    'memberCount': int(c.get('user_count') or 0),
                    'mode': 'real',
                }
                for c in items
                if c.get('chat_id')
            ]

    @classmethod
    async def push_minutes_bundle(
        cls,
        db: AsyncSession,
        *,
        meeting_id: int,
        meeting_title: str,
        version: int,
        minutes_md: str,
        structured_json: dict[str, Any] | None,
        action_items: list[dict[str, Any]],
        feishu_chat_id: str,
        sync_doc: bool = True,
        send_card: bool = True,
        sync_actions: bool = True,
    ) -> dict[str, Any]:
        """
        会后一键同步飞书套件：创建云文档 + 发送群交互卡片 + 同步行动项为飞书任务。

        :return: 含 `mode`, `feishu_doc_token`, `feishu_doc_url`, `feishu_msg_id`,
                 `synced_action_count`, `synced_actions`, `push_status`, `push_time` 的结果字典
        """
        mode, app_id, app_secret, default_chat_id = await cls._resolve_mode_and_creds(db)
        target_chat_id = (feishu_chat_id or default_chat_id or 'oc_demo_product_group').strip()
        push_time = TimezoneUtil.utc_now()

        if mode == 'mock':
            doc_token = f'doccnDemo{meeting_id}v{version}' if sync_doc else ''
            doc_url = f'https://feishu.cn/docx/{doc_token}' if sync_doc else ''
            msg_id = f'om_demo_{meeting_id}_v{version}_card' if send_card else ''
            synced_actions: list[dict[str, Any]] = []
            if sync_actions:
                for idx, item in enumerate(action_items or [], start=1):
                    action_id = item.get('action_id') or item.get('actionId') or idx
                    guid = f'task_demo_{meeting_id}_{action_id}'
                    synced_actions.append(
                        {
                            'action_id': action_id,
                            'feishu_task_guid': guid,
                        }
                    )
            return {
                'mode': 'mock',
                'feishu_doc_token': doc_token,
                'feishu_doc_url': doc_url,
                'feishu_msg_id': msg_id,
                'synced_action_count': len(synced_actions),
                'synced_actions': synced_actions,
                'push_status': '1',
                'push_time': push_time,
            }

        # real 模式：调用飞书 OpenAPI
        doc_token = ''
        doc_url = ''
        msg_id = ''
        synced_actions = []

        async with httpx.AsyncClient(timeout=20.0) as client:
            token = await cls._get_tenant_access_token(client, app_id, app_secret)
            headers = {
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json; charset=utf-8',
            }

            # 1. 创建飞书云文档 (docx v1) 并写入纪要段落块
            if sync_doc:
                doc_token, doc_url = await cls._create_feishu_docx(
                    client,
                    headers=headers,
                    title=f'{meeting_title} - 会议纪要 v{version}',
                    minutes_md=minutes_md,
                )

            # 2. 向指定飞书群发送 Interactive 交互卡片
            if send_card and target_chat_id:
                msg_id = await cls._send_feishu_card(
                    client,
                    headers=headers,
                    chat_id=target_chat_id,
                    meeting_title=meeting_title,
                    version=version,
                    minutes_md=minutes_md,
                    structured_json=structured_json,
                    doc_url=doc_url,
                    action_count=len(action_items or []),
                )

            # 3. 逐条创建飞书任务 v2
            if sync_actions and action_items:
                for idx, item in enumerate(action_items, start=1):
                    action_id = item.get('action_id') or item.get('actionId') or idx
                    guid = await cls._create_feishu_task_v2(
                        client,
                        headers=headers,
                        task_title=str(item.get('task_title') or item.get('taskTitle') or '会议行动项'),
                        task_detail=str(item.get('task_detail') or item.get('taskDetail') or ''),
                        assignee_name=str(item.get('assignee_name') or item.get('assigneeName') or ''),
                        feishu_open_id=str(item.get('feishu_open_id') or item.get('feishuOpenId') or ''),
                        due_date=item.get('due_date') or item.get('dueDate'),
                    )
                    synced_actions.append(
                        {
                            'action_id': action_id,
                            'feishu_task_guid': guid,
                        }
                    )

        return {
            'mode': 'real',
            'feishu_doc_token': doc_token,
            'feishu_doc_url': doc_url,
            'feishu_msg_id': msg_id,
            'synced_action_count': len(synced_actions),
            'synced_actions': synced_actions,
            'push_status': '1',
            'push_time': push_time,
        }

    @classmethod
    async def sync_single_action(
        cls,
        db: AsyncSession,
        *,
        action_id: int,
        task_title: str,
        task_detail: str,
        assignee_name: str,
        feishu_open_id: str,
        due_date: str | None,
    ) -> dict[str, Any]:
        """
        将单条会议行动项同步至飞书任务并返回 `{"mode": ..., "feishu_task_guid": ...}`。
        """
        mode, app_id, app_secret, _ = await cls._resolve_mode_and_creds(db)
        if mode == 'mock':
            return {
                'mode': 'mock',
                'feishu_task_guid': f'task_demo_{action_id}_{uuid.uuid4().hex[:6]}',
            }

        async with httpx.AsyncClient(timeout=15.0) as client:
            token = await cls._get_tenant_access_token(client, app_id, app_secret)
            headers = {
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json; charset=utf-8',
            }
            guid = await cls._create_feishu_task_v2(
                client,
                headers=headers,
                task_title=task_title,
                task_detail=task_detail,
                assignee_name=assignee_name,
                feishu_open_id=feishu_open_id,
                due_date=due_date,
            )
            return {
                'mode': 'real',
                'feishu_task_guid': guid,
            }

    # ------------------------------------------------------------------
    # 飞书真实 OpenAPI 原子方法
    # ------------------------------------------------------------------

    @staticmethod
    async def _create_feishu_docx(
        client: httpx.AsyncClient,
        *,
        headers: dict[str, str],
        title: str,
        minutes_md: str,
    ) -> tuple[str, str]:
        create_resp = await client.post(
            f'{_FEISHU_API_BASE}/docx/v1/documents',
            headers=headers,
            json={'title': title[:200]},
        )
        create_resp.raise_for_status()
        create_body = create_resp.json()
        if create_body.get('code') != 0:
            raise RuntimeError(f'创建飞书云文档失败: {create_body.get("msg") or create_body}')

        doc_info = (create_body.get('data') or {}).get('document') or {}
        doc_token = str(doc_info.get('document_id') or '')
        doc_url = f'https://feishu.cn/docx/{doc_token}' if doc_token else ''

        # 按行写入文本块（单批最多 50 块）
        if doc_token and minutes_md:
            lines = [ln for ln in minutes_md.splitlines() if ln.strip()]
            blocks = [
                {
                    'block_type': 2,
                    'text': {
                        'elements': [
                            {
                                'text_run': {
                                    'content': ln[:1800],
                                }
                            }
                        ]
                    },
                }
                for ln in lines[:50]
            ]
            if blocks:
                block_resp = await client.post(
                    f'{_FEISHU_API_BASE}/docx/v1/documents/{doc_token}/blocks/{doc_token}/children',
                    headers=headers,
                    json={'children': blocks, 'index': 0},
                )
                if block_resp.status_code >= 400:
                    logger.warning(f'写入飞书云文档正文块失败: {block_resp.text[:200]}')

        return doc_token, doc_url

    @staticmethod
    async def _send_feishu_card(
        client: httpx.AsyncClient,
        *,
        headers: dict[str, str],
        chat_id: str,
        meeting_title: str,
        version: int,
        minutes_md: str,
        structured_json: dict[str, Any] | None,
        doc_url: str,
        action_count: int,
    ) -> str:
        decisions = (structured_json or {}).get('decisions') or []
        open_questions = (structured_json or {}).get('open_questions') or []
        decision_md = (
            '\n'.join(f'• {d}' for d in decisions[:4])
            if decisions
            else (minutes_md[:240] + ('...' if len(minutes_md) > 240 else ''))
        )
        risk_md = '\n'.join(f'• {q}' for q in open_questions[:3]) if open_questions else '暂无高危遗留分歧'

        elements: list[dict[str, Any]] = [
            {
                'tag': 'markdown',
                'content': f'**核心结论**\n{decision_md}',
            },
            {
                'tag': 'markdown',
                'content': f'**风险与待确认项**\n{risk_md}',
            },
            {
                'tag': 'note',
                'elements': [
                    {
                        'tag': 'plain_text',
                        'content': f'小美同学智能会议助手 · 纪要版本 v{version} · 共拆解 {action_count} 项待办',
                    }
                ],
            },
        ]
        if doc_url:
            elements.append(
                {
                    'tag': 'action',
                    'actions': [
                        {
                            'tag': 'button',
                            'text': {'tag': 'plain_text', 'content': '查看飞书完整纪要文档'},
                            'type': 'primary',
                            'url': doc_url,
                        }
                    ],
                }
            )

        card = {
            'config': {'wide_screen_mode': True},
            'header': {
                'title': {'tag': 'plain_text', 'content': f'📝 会议纪要：{meeting_title}'},
                'template': 'blue',
            },
            'elements': elements,
        }

        resp = await client.post(
            f'{_FEISHU_API_BASE}/im/v1/messages',
            params={'receive_id_type': 'chat_id'},
            headers=headers,
            json={
                'receive_id': chat_id,
                'msg_type': 'interactive',
                'content': json.dumps(card, ensure_ascii=False),
            },
        )
        resp.raise_for_status()
        body = resp.json()
        if body.get('code') != 0:
            raise RuntimeError(f'发送飞书群卡片失败: {body.get("msg") or body}')
        return str((body.get('data') or {}).get('message_id') or '')

    @staticmethod
    async def _create_feishu_task_v2(
        client: httpx.AsyncClient,
        *,
        headers: dict[str, str],
        task_title: str,
        task_detail: str,
        assignee_name: str,
        feishu_open_id: str,
        due_date: str | None,
    ) -> str:
        description = task_detail
        if assignee_name and not feishu_open_id:
            description = f'负责人：{assignee_name}\n{task_detail}'.strip()

        task_payload: dict[str, Any] = {
            'summary': task_title[:250],
            'description': description[:1500],
        }
        due_ts = _due_date_to_timestamp_str(due_date)
        if due_ts:
            task_payload['due'] = {'timestamp': due_ts, 'is_all_day': True}
        if feishu_open_id:
            task_payload['members'] = [{'id': feishu_open_id, 'type': 'user', 'role': 'assignee'}]

        resp = await client.post(
            f'{_FEISHU_API_BASE}/task/v2/tasks',
            params={'user_id_type': 'open_id'},
            headers=headers,
            json=task_payload,
        )
        resp.raise_for_status()
        body = resp.json()
        if body.get('code') != 0:
            raise RuntimeError(f'创建飞书任务失败: {body.get("msg") or body}')
        task_data = (body.get('data') or {}).get('task') or {}
        return str(task_data.get('guid') or '')
