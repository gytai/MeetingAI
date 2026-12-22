"""
会后深度结构化纪要生成器（MinutesGenerator）。

整合整场会议的逐字稿、会前预设规则、已采纳/重要观点预警及小美问答记录，
调用强推理模型生成可直接同步至飞书云文档的 Markdown 纪要、结构化 JSON 与行动项清单。
"""

import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_ai.prompts import MINUTES_SYSTEM_PROMPT, MINUTES_USER_TEMPLATE
from module_ai.providers.factory import AIProviderFactory
from module_ai.providers.mock_providers import MockLLMProvider
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_ISO_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_BEIJING_TZ = 'Asia/Shanghai'


def _fmt_time(value: Any) -> str:
    """将数据库 UTC 时间统一格式化为北京时间（Asia/Shanghai）。"""
    if value is None:
        return '-'
    dt: datetime | None = None
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None and value.utcoffset() is not None else value.replace(tzinfo=UTC)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return '-'
        try:
            dt = TimezoneUtil.parse_rfc3339(raw)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(raw)
                dt = (
                    parsed
                    if parsed.tzinfo is not None and parsed.utcoffset() is not None
                    else parsed.replace(tzinfo=UTC)
                )
            except ValueError:
                return raw
    if dt is not None:
        beijing_dt = TimezoneUtil.to_business_time(dt, _BEIJING_TZ)
        return f"{beijing_dt.strftime('%Y-%m-%d %H:%M:%S')}（北京时间）"
    return str(value)


def _format_transcripts(transcripts: list[dict[str, Any]]) -> str:
    if not transcripts:
        return '暂无逐字稿记录'
    lines: list[str] = []
    for item in transcripts:
        if item.get('is_final') in (0, False) and item.get('isFinal') in (0, False):
            continue
        speaker = item.get('speaker_label') or item.get('speakerLabel') or 'Speaker_1'
        content = str(item.get('content') or '').strip()
        if not content:
            continue
        start_ms = int(item.get('start_ms') or item.get('startMs') or 0)
        mm, ss = divmod(max(0, start_ms // 1000), 60)
        lines.append(f'[{mm:02d}:{ss:02d}] {speaker}：{content}')
    return '\n'.join(lines) if lines else '暂无逐字稿记录'


def _format_insights(insights: list[dict[str, Any]]) -> str:
    if not insights:
        return '无'
    lines: list[str] = []
    for item in insights:
        feedback = str(item.get('user_feedback') or item.get('userFeedback') or '0')
        # 严格过滤被参会人标记“已忽略”的观点
        if feedback == '2':
            continue
        severity = int(item.get('severity') or 0)
        # 保留已采纳或严重度 >= 7 的重要提醒
        if feedback != '1' and severity < 7:
            continue
        title = str(item.get('title') or '').strip()
        content = str(item.get('content') or '').strip()
        tag = '已采纳' if feedback == '1' else f'高危预警({severity}分)'
        lines.append(f'- [{tag}] {title}：{content}')
    return '\n'.join(lines) if lines else '无'


def _format_qa_logs(qa_logs: list[dict[str, Any]]) -> str:
    if not qa_logs:
        return '无'
    lines: list[str] = []
    for item in qa_logs:
        asker = item.get('asker_label') or item.get('askerLabel') or '参会人'
        q = str(item.get('question') or '').strip()
        a = str(item.get('spoken_answer') or item.get('spokenAnswer') or item.get('full_answer') or '').strip()
        if q:
            lines.append(f'- {asker}问：{q} ｜ 小美答：{a}')
    return '\n'.join(lines) if lines else '无'


def _sanitize_due_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    s = str(value).strip()
    if not s or s.lower() in {'null', 'none', '待定', '-'}:
        return None
    if _ISO_DATE_RE.match(s):
        return s
    return None


def _normalize_minutes_output(raw: dict[str, Any], meeting_title: str) -> dict[str, Any]:
    summary_md = str(raw.get('summary_md') or '').strip()
    if not summary_md:
        summary_md = f'# {meeting_title}\n\n暂无可生成的纪要正文。'

    sjson = raw.get('structured_json')
    if not isinstance(sjson, dict):
        sjson = {}
    normalized_json = {
        'topics': [str(x) for x in (sjson.get('topics') or []) if str(x).strip()],
        'decisions': [str(x) for x in (sjson.get('decisions') or []) if str(x).strip()],
        'open_questions': [str(x) for x in (sjson.get('open_questions') or []) if str(x).strip()],
        'participants': [str(x) for x in (sjson.get('participants') or []) if str(x).strip()],
    }

    raw_actions = raw.get('action_items')
    normalized_actions: list[dict[str, Any]] = []
    if isinstance(raw_actions, list):
        for item in raw_actions:
            if not isinstance(item, dict):
                continue
            task_title = str(item.get('task_title') or item.get('taskTitle') or '').strip()
            if not task_title:
                continue
            priority = str(item.get('priority') or '2').strip()
            if priority not in {'1', '2', '3'}:
                priority = '2'
            normalized_actions.append(
                {
                    'task_title': task_title[:255],
                    'task_detail': str(item.get('task_detail') or item.get('taskDetail') or '').strip()[:1000],
                    'assignee_name': str(item.get('assignee_name') or item.get('assigneeName') or '待定').strip()[:64],
                    'priority': priority,
                    'due_date': _sanitize_due_date(item.get('due_date') or item.get('dueDate')),
                }
            )

    return {
        'summary_md': summary_md,
        'structured_json': normalized_json,
        'action_items': normalized_actions,
    }


class MinutesGenerator:
    """会后结构化纪要生成器。"""

    @classmethod
    async def generate(
        cls,
        db: AsyncSession,
        meeting_dict: dict[str, Any],
        transcripts: list[dict[str, Any]],
        insights: list[dict[str, Any]],
        qa_logs: list[dict[str, Any]],
        *,
        allow_mock_fallback: bool = True,
        attendees: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        生成结构化会议纪要与行动项清单。

        :param db: SQLAlchemy 异步数据库会话
        :param meeting_dict: 会议主表字典
        :param transcripts: 逐字稿字典列表
        :param insights: 慢思考观点字典列表
        :param qa_logs: 问答日志字典列表
        :param allow_mock_fallback: 云端模型调用失败时是否允许降级本地 mock 引擎
        :return: `{"summary_md": str, "structured_json": dict, "action_items": list[dict]}`
        """
        cfg = await AIProviderFactory.load_config(db)
        strong_llm = AIProviderFactory.get_llm(cfg, role='strong')

        meeting_title = str(meeting_dict.get('title') or '未命名会议')
        user_prompt = MINUTES_USER_TEMPLATE.format(
            meeting_title=meeting_title,
            host_user_name=meeting_dict.get('host_user_name') or meeting_dict.get('hostUserName') or '主持人',
            start_time=_fmt_time(meeting_dict.get('start_time') or meeting_dict.get('startTime')),
            end_time=_fmt_time(meeting_dict.get('end_time') or meeting_dict.get('endTime')),
            context_rules=meeting_dict.get('context_rules') or meeting_dict.get('contextRules') or '无',
            accepted_insights=_format_insights(insights),
            qa_logs=_format_qa_logs(qa_logs),
            full_transcripts=_format_transcripts(transcripts),
        )

        # 注入本场参会人花名册，便于待办负责人按真实姓名对齐
        roster = [
            str(a.get('display_name') or a.get('displayName') or '').strip()
            for a in (attendees or [])
            if isinstance(a, dict) and str(a.get('display_name') or a.get('displayName') or '').strip()
        ]
        if roster:
            user_prompt += (
                '\n\n【本场参会人花名册（待办负责人请从以下真实姓名中选取）】\n'
                + '、'.join(dict.fromkeys(roster))
            )

        try:
            raw = await strong_llm.chat_json(MINUTES_SYSTEM_PROMPT, user_prompt, temperature=0.2)
        except Exception as exc:
            is_cloud = getattr(cfg, 'effective_mode', 'mock') == 'cloud'
            if not allow_mock_fallback and is_cloud:
                raise RuntimeError(f'云端大模型服务不可达，无法生成纪要（{type(exc).__name__}）：{str(exc)[:160]}') from exc
            logger.warning(f'强推理模型生成纪要失败，自动降级本地演示纪要引擎: {type(exc).__name__}: {exc}')
            raw = await MockLLMProvider().chat_json(MINUTES_SYSTEM_PROMPT, user_prompt, temperature=0.2)

        return _normalize_minutes_output(raw, meeting_title)
