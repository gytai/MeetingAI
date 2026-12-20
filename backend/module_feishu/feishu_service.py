"""
飞书开放平台联动服务（FeishuService）。

支持双运行模式（由 `sys_config` 的 `meeting.feishu.mode` 控制）：
- `mock` 模式：零配置本地模拟，返回稳定逼真的企业群列表、云文档链接、群卡片消息 ID 与任务 GUID，便于开箱演示；
- `real` 模式：通过 `httpx.AsyncClient` 获取 `tenant_access_token`，调用飞书 OpenAPI 完成群列表查询、
  创建 docx 云文档、推送交互式群卡片消息以及创建飞书任务 v2。
"""

import base64
import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime
from typing import Any

import httpx
from redis import asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from module_ai.providers.factory import AIProviderFactory
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_FEISHU_API_BASE = 'https://open.feishu.cn/open-apis'
_FEISHU_ACCOUNTS_BASES: dict[str, str] = {
    'feishu': 'https://accounts.feishu.cn',
    'lark': 'https://accounts.larksuite.com',
}
_QR_SESSION_REDIS_PREFIX = 'meeting:feishu:qr_bind:'
_QR_SESSION_MEMORY_FALLBACK: dict[str, dict[str, Any]] = {}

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
    async def _resolve_mode_and_creds(cls, db: AsyncSession) -> tuple[str, str, str, str, str, str]:
        cfg = await AIProviderFactory.load_config(db)
        mode = cfg.feishu_mode
        if mode == 'webhook' and not cfg.feishu_webhook_url:
            logger.warning('飞书配置为 webhook 模式但缺少 Webhook URL，自动降级为 mock 模式')
            mode = 'mock'
        elif mode == 'real' and (not cfg.feishu_app_id or not cfg.feishu_app_secret):
            logger.warning('飞书配置为 real 模式但缺少 AppID/AppSecret，自动降级为 mock 模式')
            mode = 'mock'
        return (
            mode,
            cfg.feishu_app_id,
            cfg.feishu_app_secret,
            cfg.feishu_default_chat_id,
            cfg.feishu_webhook_url,
            cfg.feishu_webhook_secret,
        )

    @staticmethod
    def is_valid_webhook_url(url: str | None) -> bool:
        text = (url or '').strip()
        return text.startswith('https://open.feishu.cn/open-apis/bot/v2/hook/') or text.startswith(
            'https://open.larksuite.com/open-apis/bot/v2/hook/'
        )

    @staticmethod
    def build_webhook_signature(secret: str, timestamp: str | None = None) -> tuple[str, str]:
        """按飞书自定义机器人 v2 规范生成签名：HMAC-SHA256(key=f'{timestamp}\\n{secret}', msg=b'')。"""
        ts = timestamp or str(int(time.time()))
        string_to_sign = f'{ts}\n{secret}'
        hmac_code = hmac.new(string_to_sign.encode('utf-8'), b'', digestmod=hashlib.sha256).digest()
        return ts, base64.b64encode(hmac_code).decode('utf-8')

    @classmethod
    async def _post_webhook_card(
        cls,
        webhook_url: str,
        *,
        card: dict[str, Any],
        webhook_secret: str = '',
    ) -> dict[str, Any]:
        url = (webhook_url or '').strip()
        if not cls.is_valid_webhook_url(url):
            raise RuntimeError(
                '飞书群机器人 Webhook 地址无效，请确认是以 https://open.feishu.cn/open-apis/bot/v2/hook/ 开头的完整链接'
            )

        payload: dict[str, Any] = {
            'msg_type': 'interactive',
            'card': card,
        }
        secret = (webhook_secret or '').strip()
        if secret:
            ts, sign = cls.build_webhook_signature(secret)
            payload['timestamp'] = ts
            payload['sign'] = sign

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={'Content-Type': 'application/json; charset=utf-8'},
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()

        code = body.get('code')
        status_code = body.get('StatusCode')
        if (code is not None and code != 0) or (status_code is not None and status_code != 0):
            err_msg = body.get('msg') or body.get('StatusMessage') or str(body)
            if 'sign match fail' in str(err_msg).lower() or str(code) == '19021':
                raise RuntimeError('飞书群机器人签名校验失败，请检查「签名校验密钥」是否与机器人设置一致')
            raise RuntimeError(f'飞书群机器人发送失败：{err_msg}（code={code if code is not None else status_code}）')

        return body

    @classmethod
    async def send_webhook_test_card(cls, webhook_url: str, webhook_secret: str = '') -> dict[str, Any]:
        """向飞书群机器人发送一张连通性测试卡片。"""
        now_str = TimezoneUtil.utc_now().strftime('%Y-%m-%d %H:%M UTC')
        card = {
            'config': {'wide_screen_mode': True},
            'header': {
                'title': {'tag': 'plain_text', 'content': '🎉 小美同学 · 飞书群机器人连通测试成功'},
                'template': 'green',
            },
            'elements': [
                {
                    'tag': 'markdown',
                    'content': (
                        '**恭喜！当前飞书群已成功接入小美智能会议助手（Webhook 模式）。**\n'
                        '• 支持个人号 / 企业号零门槛直连，无需开放平台审核\n'
                        '• 散会后可一键将**会议纪要结论、风险提示与行动待办清单**推送到本群'
                    ),
                },
                {
                    'tag': 'note',
                    'elements': [
                        {
                            'tag': 'plain_text',
                            'content': f'小美同学智能会议助手 · 连通性测试 · {now_str}',
                        }
                    ],
                },
            ],
        }
        start = time.perf_counter()
        await cls._post_webhook_card(webhook_url, card=card, webhook_secret=webhook_secret)
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {
            'ok': True,
            'latencyMs': latency_ms,
            'message': '测试卡片已发送到飞书群，请打开飞书群查收！',
        }

    @staticmethod
    def format_feishu_error(code: Any, msg: str | None) -> str:
        """将飞书常见错误码转换为直观易懂的中文诊断提示。"""
        text = str(msg or '').strip()
        if str(code) == '21001' or 'Access denied due to platform policy' in text:
            return (
                '飞书平台策略拦截（错误码 21001）：当前扫码账号可能属于个人/豆包关联账号，'
                '或所在企业限制了自建应用调用 API。请切换到正常企业/团队组织账号重新扫码绑定，'
                '或联系飞书管理员在后台放行该应用。'
            )
        if code not in (None, '', 0, '0'):
            return f'{text or "接口调用失败"}（code={code}）'
        return text or '飞书接口调用失败'

    @classmethod
    async def _get_tenant_access_token(cls, client: httpx.AsyncClient, app_id: str, app_secret: str) -> str:
        resp = await client.post(
            f'{_FEISHU_API_BASE}/auth/v3/tenant_access_token/internal',
            json={'app_id': app_id, 'app_secret': app_secret},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get('code') != 0 or not data.get('tenant_access_token'):
            reason = cls.format_feishu_error(data.get('code'), data.get('msg'))
            raise RuntimeError(f'获取飞书凭证失败：{reason}')
        return str(data['tenant_access_token'])

    @classmethod
    async def fetch_bot_info(cls, app_id: str, app_secret: str) -> dict[str, str]:
        """
        根据 AppID/AppSecret 查询飞书机器人名称、头像与 open_id。
        优先调用 `/open-apis/bot/v3/info`，未返回名称时回退 `/open-apis/application/v6/applications/{app_id}`。
        """
        aid = (app_id or '').strip()
        secret = (app_secret or '').strip()
        if not aid or not secret:
            return {'botName': '', 'botAvatar': '', 'botOpenId': ''}

        bot_name = ''
        bot_avatar = ''
        bot_open_id = ''
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                token = await cls._get_tenant_access_token(client, aid, secret)
                headers = {'Authorization': f'Bearer {token}'}

                # 1. 优先查询机器人信息接口
                bot_resp = await client.get(f'{_FEISHU_API_BASE}/bot/v3/info', headers=headers)
                if bot_resp.status_code == 200:
                    bot_body = bot_resp.json()
                    if bot_body.get('code') == 0 and isinstance(bot_body.get('bot'), dict):
                        bot_obj = bot_body['bot']
                        bot_name = str(bot_obj.get('app_name') or '').strip()
                        bot_avatar = str(bot_obj.get('avatar_url') or '').strip()
                        bot_open_id = str(bot_obj.get('open_id') or '').strip()

                # 2. 兜底查询应用基础信息接口
                if not bot_name:
                    app_resp = await client.get(
                        f'{_FEISHU_API_BASE}/application/v6/applications/{aid}',
                        params={'lang': 'zh_cn'},
                        headers=headers,
                    )
                    if app_resp.status_code == 200:
                        app_body = app_resp.json()
                        app_obj = (app_body.get('data') or {}).get('app') or {}
                        if isinstance(app_obj, dict):
                            bot_name = str(app_obj.get('app_name') or '').strip()
                            if not bot_avatar:
                                bot_avatar = str(app_obj.get('avatar_url') or '').strip()
        except Exception as exc:
            logger.info(f'查询飞书机器人名称/头像失败（不影响主流程）: {exc}')

        return {
            'botName': bot_name,
            'botAvatar': bot_avatar,
            'botOpenId': bot_open_id,
        }

    @classmethod
    async def list_chats(cls, db: AsyncSession) -> list[dict[str, Any]]:
        """
        获取可选飞书群列表。

        - `webhook` 模式：返回已配置的群机器人 Webhook 虚拟项；
        - `mock` 模式：返回 3 个预置企业演示群；
        - `real` 模式：调用 `/open-apis/im/v1/chats`。
        """
        mode, app_id, app_secret, _, webhook_url, _ = await cls._resolve_mode_and_creds(db)
        if mode == 'webhook':
            short_hook = webhook_url[-10:] if len(webhook_url) > 10 else webhook_url
            return [
                {
                    'chatId': 'webhook_default',
                    'name': f'已绑定飞书群机器人 (…{short_hook})',
                    'description': '群自定义机器人 Webhook，个人号/企业号均可直接推送纪要与待办卡片',
                    'memberCount': 0,
                    'mode': 'webhook',
                }
            ]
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
        mode, app_id, app_secret, default_chat_id, webhook_url, webhook_secret = await cls._resolve_mode_and_creds(db)
        raw_target = (feishu_chat_id or '').strip()
        target_chat_id = (raw_target or default_chat_id or 'oc_demo_product_group').strip()
        push_time = TimezoneUtil.utc_now()

        # Webhook 模式（或前端临时传入了一条 Webhook URL）：发送含核心结论 + 风险 + 完整行动项清单的精美卡片
        effective_webhook_url = raw_target if cls.is_valid_webhook_url(raw_target) else webhook_url
        if mode == 'webhook' or cls.is_valid_webhook_url(raw_target):
            card = cls._build_minutes_card(
                meeting_title=meeting_title,
                version=version,
                minutes_md=minutes_md,
                structured_json=structured_json,
                doc_url='',
                action_items=action_items or [],
                include_action_list=True,
                mode_label='Webhook 推送',
            )
            await cls._post_webhook_card(
                effective_webhook_url,
                card=card,
                webhook_secret=webhook_secret if effective_webhook_url == webhook_url else '',
            )
            msg_id = f'webhook_{meeting_id}_v{version}_{uuid.uuid4().hex[:6]}'
            synced_actions_wb: list[dict[str, Any]] = []
            if sync_actions and action_items:
                for idx, item in enumerate(action_items, start=1):
                    action_id = item.get('action_id') or item.get('actionId') or idx
                    synced_actions_wb.append(
                        {
                            'action_id': action_id,
                            'feishu_task_guid': f'webhook_card_{meeting_id}_{action_id}',
                        }
                    )
            return {
                'mode': 'webhook',
                'feishu_doc_token': '',
                'feishu_doc_url': '',
                'feishu_msg_id': msg_id,
                'synced_action_count': len(synced_actions_wb),
                'synced_actions': synced_actions_wb,
                'push_status': '1',
                'push_time': push_time,
            }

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
        mode, app_id, app_secret, _, webhook_url, webhook_secret = await cls._resolve_mode_and_creds(db)
        if mode == 'webhook':
            detail_lines = []
            if assignee_name:
                detail_lines.append(f'**负责人**：{assignee_name}')
            if due_date:
                detail_lines.append(f'**截止日期**：{due_date}')
            if task_detail:
                detail_lines.append(f'**补充说明**：{task_detail[:500]}')
            body_md = '\n'.join(detail_lines) if detail_lines else '请相关负责人及时跟进落实。'
            card = {
                'config': {'wide_screen_mode': True},
                'header': {
                    'title': {'tag': 'plain_text', 'content': f'📌 会议待办提醒：{task_title[:120]}'},
                    'template': 'orange',
                },
                'elements': [
                    {'tag': 'markdown', 'content': body_md},
                    {
                        'tag': 'note',
                        'elements': [
                            {'tag': 'plain_text', 'content': f'小美同学智能会议助手 · 待办 #{action_id}（Webhook 推送）'}
                        ],
                    },
                ],
            }
            await cls._post_webhook_card(webhook_url, card=card, webhook_secret=webhook_secret)
            return {
                'mode': 'webhook',
                'feishu_task_guid': f'webhook_action_{action_id}_{uuid.uuid4().hex[:6]}',
            }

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
    def _build_minutes_card(
        *,
        meeting_title: str,
        version: int,
        minutes_md: str,
        structured_json: dict[str, Any] | None,
        doc_url: str,
        action_items: list[dict[str, Any]] | None = None,
        action_count: int | None = None,
        include_action_list: bool = False,
        mode_label: str = '',
    ) -> dict[str, Any]:
        decisions = (structured_json or {}).get('decisions') or []
        open_questions = (structured_json or {}).get('open_questions') or []
        decision_md = (
            '\n'.join(f'• {d}' for d in decisions[:6])
            if decisions
            else (minutes_md[:420] + ('...' if len(minutes_md) > 420 else ''))
        )
        risk_md = '\n'.join(f'• {q}' for q in open_questions[:4]) if open_questions else '暂无高危遗留分歧'
        total_actions = action_count if action_count is not None else len(action_items or [])

        elements: list[dict[str, Any]] = [
            {
                'tag': 'markdown',
                'content': f'**核心结论**\n{decision_md}',
            },
            {
                'tag': 'markdown',
                'content': f'**风险与待确认项**\n{risk_md}',
            },
        ]

        if include_action_list and action_items:
            priority_map = {'1': '高', '2': '中', '3': '低'}
            action_lines: list[str] = []
            for idx, item in enumerate(action_items[:12], start=1):
                title = str(item.get('task_title') or item.get('taskTitle') or '会议待办').strip()
                assignee = str(item.get('assignee_name') or item.get('assigneeName') or '').strip()
                due = str(item.get('due_date') or item.get('dueDate') or '').strip()
                prio = priority_map.get(str(item.get('priority') or '2'), '中')
                meta_parts = [f'P:{prio}']
                if assignee:
                    meta_parts.append(f'负责人: {assignee}')
                if due:
                    meta_parts.append(f'截止: {due}')
                action_lines.append(f'{idx}. **{title}**（{" · ".join(meta_parts)}）')
            if len(action_items) > 12:
                action_lines.append(f'… 其余 {len(action_items) - 12} 项待办请在系统中查看')
            elements.append(
                {
                    'tag': 'markdown',
                    'content': '**行动待办清单**\n' + '\n'.join(action_lines),
                }
            )

        suffix = f' · {mode_label}' if mode_label else ''
        elements.append(
            {
                'tag': 'note',
                'elements': [
                    {
                        'tag': 'plain_text',
                        'content': f'小美同学智能会议助手 · 纪要版本 v{version} · 共拆解 {total_actions} 项待办{suffix}',
                    }
                ],
            }
        )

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

        return {
            'config': {'wide_screen_mode': True},
            'header': {
                'title': {'tag': 'plain_text', 'content': f'📝 会议纪要：{meeting_title}'},
                'template': 'blue',
            },
            'elements': elements,
        }

    @classmethod
    async def _send_feishu_card(
        cls,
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
        card = cls._build_minutes_card(
            meeting_title=meeting_title,
            version=version,
            minutes_md=minutes_md,
            structured_json=structured_json,
            doc_url=doc_url,
            action_count=action_count,
        )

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

    # ------------------------------------------------------------------
    # 飞书任务状态对账（供待办闭环轮询 job 使用）
    # ------------------------------------------------------------------

    @classmethod
    async def fetch_task_status(cls, db: AsyncSession, task_guid: str) -> str | None:
        """
        查询飞书任务 v2 状态：返回本地待办状态码（'2' 已完成 / '1' 进行中）。

        mock/webhook 模式或 GUID 为空时返回 None（调用方跳过，不产生回写）。
        """
        guid = (task_guid or '').strip()
        if not guid:
            return None
        mode, app_id, app_secret, _, _, _ = await cls._resolve_mode_and_creds(db)
        if mode != 'real':
            return None
        async with httpx.AsyncClient(timeout=15.0) as client:
            token = await cls._get_tenant_access_token(client, app_id, app_secret)
            resp = await client.get(
                f'{_FEISHU_API_BASE}/task/v2/tasks/{guid}',
                params={'user_id_type': 'open_id'},
                headers={'Authorization': f'Bearer {token}'},
            )
            resp.raise_for_status()
            body = resp.json()
            if body.get('code') != 0:
                raise RuntimeError(f'查询飞书任务状态失败: {body.get("msg") or body}')
            task = (body.get('data') or {}).get('task') or {}
            return '2' if task.get('completed_at') else '1'

    @classmethod
    async def set_task_completed(cls, task_guid: str, *, completed: bool) -> None:
        """更新飞书任务 v2 完成状态（仅 real 模式有意义；异常由调用方记录重试）。"""
        guid = (task_guid or '').strip()
        if not guid:
            return
        payload = {'completed_at': str(int(TimezoneUtil.utc_now().timestamp())) if completed else '0'}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.patch(
                f'{_FEISHU_API_BASE}/task/v2/tasks/{guid}',
                params={'user_id_type': 'open_id'},
                headers={'Content-Type': 'application/json; charset=utf-8'},
                json=payload,
            )
            resp.raise_for_status()

    # ------------------------------------------------------------------
    # 飞书扫码一键创建并绑定应用（OAuth Device Flow / App Registration）
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_brand(brand: str | None) -> str:
        val = (brand or 'feishu').strip().lower()
        return 'lark' if val == 'lark' else 'feishu'

    @classmethod
    def _cleanup_expired_memory_sessions(cls) -> None:
        now_ts = time.time()
        expired_keys = [k for k, v in _QR_SESSION_MEMORY_FALLBACK.items() if float(v.get('expires_at', 0)) <= now_ts]
        for key in expired_keys:
            _QR_SESSION_MEMORY_FALLBACK.pop(key, None)

    @classmethod
    async def _save_qr_session(
        cls,
        redis: aioredis.Redis | None,
        session_id: str,
        payload: dict[str, Any],
        ttl_seconds: int,
    ) -> None:
        ttl = max(60, min(int(ttl_seconds), 3600))
        if redis is not None:
            try:
                await redis.set(f'{_QR_SESSION_REDIS_PREFIX}{session_id}', json.dumps(payload, ensure_ascii=False), ex=ttl)
                return
            except Exception as exc:
                logger.warning(f'写入飞书扫码会话到 Redis 失败，降级使用内存缓存: {exc}')
        cls._cleanup_expired_memory_sessions()
        _QR_SESSION_MEMORY_FALLBACK[session_id] = dict(payload)

    @classmethod
    async def _get_qr_session(
        cls,
        redis: aioredis.Redis | None,
        session_id: str,
    ) -> dict[str, Any] | None:
        if redis is not None:
            try:
                raw = await redis.get(f'{_QR_SESSION_REDIS_PREFIX}{session_id}')
                if raw:
                    return json.loads(raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw))
            except Exception as exc:
                logger.warning(f'读取飞书扫码会话 Redis 失败，回退内存缓存: {exc}')
        cls._cleanup_expired_memory_sessions()
        item = _QR_SESSION_MEMORY_FALLBACK.get(session_id)
        if not item:
            return None
        if float(item.get('expires_at', 0)) <= time.time():
            _QR_SESSION_MEMORY_FALLBACK.pop(session_id, None)
            return None
        return dict(item)

    @classmethod
    async def _delete_qr_session(
        cls,
        redis: aioredis.Redis | None,
        session_id: str,
    ) -> None:
        if redis is not None:
            try:
                await redis.delete(f'{_QR_SESSION_REDIS_PREFIX}{session_id}')
            except Exception:
                pass
        _QR_SESSION_MEMORY_FALLBACK.pop(session_id, None)

    @classmethod
    async def start_qr_bind_session(
        cls,
        *,
        redis: aioredis.Redis | None,
        operator_user_id: int,
        brand: str = 'feishu',
    ) -> dict[str, Any]:
        """
        向飞书开放平台发起扫码一键创建/绑定应用会话，返回前端渲染二维码所需的会话信息。
        敏感的 `device_code` 仅保存在服务端 Redis/内存中，不暴露给浏览器。
        """
        norm_brand = cls._normalize_brand(brand)
        accounts_base = _FEISHU_ACCOUNTS_BASES[norm_brand]
        reg_url = f'{accounts_base}/oauth/v1/app/registration'

        async with httpx.AsyncClient(timeout=15.0) as client:
            # 1. init 探测（兼容检查，非强依赖）
            try:
                init_resp = await client.post(reg_url, data={'action': 'init'})
                if init_resp.status_code == 200:
                    init_data = init_resp.json()
                    supported = init_data.get('supported_auth_methods') or []
                    if supported and 'client_secret' not in supported:
                        raise RuntimeError('当前飞书开放平台暂不支持 client_secret 扫码绑定，请使用手动配置')
            except RuntimeError:
                raise
            except Exception as exc:
                logger.warning(f'飞书扫码注册 init 探测异常（继续尝试 begin）: {exc}')

            # 2. begin 生成设备码与扫码链接
            begin_resp = await client.post(
                reg_url,
                data={
                    'action': 'begin',
                    'archetype': 'PersonalAgent',
                    'auth_method': 'client_secret',
                    'request_user_info': 'open_id',
                },
            )
            try:
                begin_data = begin_resp.json()
            except Exception as exc:
                raise RuntimeError(f'飞书扫码注册响应解析失败（HTTP {begin_resp.status_code}）') from exc

            if begin_resp.status_code != 200 or not begin_data.get('device_code'):
                err_desc = (
                    begin_data.get('error_description')
                    or begin_data.get('error')
                    or begin_data.get('msg')
                    or f'HTTP {begin_resp.status_code}'
                )
                raise RuntimeError(f'发起飞书扫码绑定失败：{err_desc}')

        device_code = str(begin_data['device_code'])
        user_code = str(begin_data.get('user_code') or '')
        verification_uri = str(
            begin_data.get('verification_uri_complete')
            or begin_data.get('verification_uri')
            or ''
        )
        if not verification_uri:
            raise RuntimeError('飞书未返回有效的扫码授权链接，请稍后重试')

        expires_in = max(60, min(int(begin_data.get('expires_in') or 600), 3600))
        interval = max(3, min(int(begin_data.get('interval') or 5), 15))
        session_id = uuid.uuid4().hex

        session_payload = {
            'session_id': session_id,
            'operator_user_id': int(operator_user_id),
            'brand': norm_brand,
            'device_code': device_code,
            'user_code': user_code,
            'verification_uri': verification_uri,
            'interval': interval,
            'expires_at': time.time() + expires_in,
        }
        await cls._save_qr_session(redis, session_id, session_payload, expires_in)

        return {
            'sessionId': session_id,
            'verificationUri': verification_uri,
            'userCode': user_code,
            'expiresIn': expires_in,
            'interval': interval,
            'brand': norm_brand,
        }

    @classmethod
    async def poll_qr_bind_session(
        cls,
        *,
        redis: aioredis.Redis | None,
        session_id: str,
        operator_user_id: int,
    ) -> dict[str, Any]:
        """
        轮询飞书扫码授权状态。
        仅负责与飞书交互并返回状态字典；当 status == 'completed' 时附带 `client_id` / `client_secret` 供上层落库。
        """
        sid = (session_id or '').strip()
        if not sid:
            return {'status': 'expired', 'message': '无效的扫码会话，请重新生成二维码', 'interval': 5}

        session = await cls._get_qr_session(redis, sid)
        if not session:
            return {'status': 'expired', 'message': '二维码已过期，请点击刷新重新扫码', 'interval': 5}

        if int(session.get('operator_user_id', -1)) != int(operator_user_id):
            raise PermissionError('无权查询他人的飞书扫码会话')

        if float(session.get('expires_at', 0)) <= time.time():
            await cls._delete_qr_session(redis, sid)
            return {'status': 'expired', 'message': '二维码已过期，请点击刷新重新扫码', 'interval': 5}

        brand = cls._normalize_brand(session.get('brand'))
        accounts_base = _FEISHU_ACCOUNTS_BASES[brand]
        reg_url = f'{accounts_base}/oauth/v1/app/registration'
        interval = int(session.get('interval') or 5)

        async with httpx.AsyncClient(timeout=15.0) as client:
            poll_resp = await client.post(
                reg_url,
                data={
                    'action': 'poll',
                    'device_code': str(session['device_code']),
                },
            )
            try:
                body = poll_resp.json()
            except Exception:
                body = {}

        # 成功拿到新注册/绑定的应用凭证
        client_id = str(body.get('client_id') or body.get('app_id') or '').strip()
        client_secret = str(body.get('client_secret') or body.get('app_secret') or '').strip()
        if poll_resp.status_code == 200 and client_id and client_secret:
            await cls._delete_qr_session(redis, sid)
            user_info = body.get('user_info') if isinstance(body.get('user_info'), dict) else {}
            return {
                'status': 'completed',
                'message': '飞书扫码授权成功',
                'interval': interval,
                'client_id': client_id,
                'client_secret': client_secret,
                'open_id': str(user_info.get('open_id') or body.get('open_id') or ''),
                'tenant_brand': str(user_info.get('tenant_brand') or brand),
            }

        err_code = str(body.get('error') or '').strip().lower()
        err_desc = str(body.get('error_description') or body.get('msg') or '').strip()

        if err_code in {'authorization_pending', ''}:
            return {
                'status': 'pending',
                'message': '等待手机飞书扫码并点击确认...',
                'interval': interval,
            }
        if err_code == 'slow_down':
            next_interval = min(interval + 3, 20)
            session['interval'] = next_interval
            remaining = max(60, int(float(session.get('expires_at', time.time() + 120)) - time.time()))
            await cls._save_qr_session(redis, sid, session, remaining)
            return {
                'status': 'pending',
                'message': '等待手机飞书扫码并点击确认...',
                'interval': next_interval,
            }
        if err_code == 'access_denied':
            await cls._delete_qr_session(redis, sid)
            return {
                'status': 'denied',
                'message': '已在手机端取消授权，如需绑定请重新扫码',
                'interval': interval,
            }
        if err_code in {'expired_token', 'invalid_grant'}:
            await cls._delete_qr_session(redis, sid)
            return {
                'status': 'expired',
                'message': '二维码已过期，请点击刷新重新生成',
                'interval': interval,
            }

        return {
            'status': 'failed',
            'message': err_desc or f'飞书扫码轮询异常（{err_code or poll_resp.status_code}）',
            'interval': interval,
        }
