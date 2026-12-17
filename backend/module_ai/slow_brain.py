"""
后台“学霸脑”（慢思考引擎：滚动摘要 + 6 类硬伤与常识巡检 + 三道防烦人冷静阀门）。

严格遵循 `docs/meeting_ai_prompts.md` §1.4 决策规范：
- 阀门 0（开关与去重）：关闭主动提醒时降级 `notify_type='0'`；10 分钟内高度相似观点去重丢弃；
- 阀门 1（严重度门槛）：`<6` 丢弃；`6 <= severity < threshold` 设为 `notify_type='1'`（仅弹窗举手）；
- 阀门 2（Redis 冷却锁）：`meeting:{id}:cooldown` 存在且 `severity < 10` 时降级 `notify_type='1'`；
- 阀门 3（1.5 秒喘气间隙）：等待最多 4 秒直到参会人停顿 >= 1.5s 且处于 `LISTENING`，否则降级 `notify_type='1'`。
"""

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import bindparam, text

from common.types import DbUtcDateTime
from config.database import DataSourceRegistry
from module_ai.prompts import SLOW_BRAIN_SYSTEM_PROMPT, SLOW_BRAIN_USER_TEMPLATE
from module_ai.providers.base import AIConfigBundle, BaseLLMProvider
from module_ai.providers.mock_providers import MockLLMProvider
from utils.log_util import logger
from utils.time_util import TimezoneUtil

EmitCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
GetStateCallback = Callable[[], str]
GetLastSpeechCallback = Callable[[], int]

_VALID_CATEGORIES = frozenset(
    {
        'logic_conflict',
        'data_anomaly',
        'schedule_conflict',
        'missing_risk',
        'rule_violation',
        'factual_error',
        'summary',
    }
)
_ROLLING_SUMMARY_TTL_SECONDS = 4 * 3600
_NORM_RE = re.compile(r'[\s,，。！!？?、:：;；\-—·\(\)（）\[\]【】"\'“”]+')


def _normalize_text(value: str) -> str:
    return _NORM_RE.sub('', (value or '').strip()).lower()


def _is_duplicate_insight(
    candidate: dict[str, Any],
    existing_items: list[dict[str, Any]],
) -> bool:
    """判断候选观点是否与近 10 分钟内已有观点高度相似。"""
    cand_title = _normalize_text(str(candidate.get('title') or ''))
    cand_cat = str(candidate.get('category') or '').strip()
    cand_quote = _normalize_text(str(candidate.get('trigger_quote') or ''))

    for item in existing_items:
        ex_title = _normalize_text(str(item.get('title') or ''))
        ex_cat = str(item.get('category') or '').strip()
        ex_quote = _normalize_text(str(item.get('trigger_quote') or ''))

        if cand_title and ex_title and (cand_title == ex_title or cand_title in ex_title or ex_title in cand_title):
            return True
        if cand_cat and cand_cat == ex_cat and cand_quote and ex_quote:
            # 同类观点且触发原话高度重叠
            shorter = min(len(cand_quote), len(ex_quote))
            if shorter >= 4:
                overlap = sum(1 for ch in set(cand_quote) if ch in ex_quote)
                if overlap / max(1, len(set(cand_quote))) >= 0.72:
                    return True
    return False


class SlowBrain:
    """后台慢思考脑：维护滚动摘要、执行硬伤合理性巡检并运行三道防烦人阀门。"""

    @classmethod
    async def inspect(
        cls,
        *,
        meeting_id: int,
        meeting_meta: dict[str, Any],
        cfg: AIConfigBundle,
        llm_provider: BaseLLMProvider,
        redis: Any,
        emit: EmitCallback,
        get_state: GetStateCallback,
        get_last_speech_ts_ms: GetLastSpeechCallback,
    ) -> dict[str, Any]:
        """
        执行一次慢思考巡检，返回更新后的摘要、落库的观点列表以及（若有）待语音播报的最高优先级插话观点。
        """
        recent_turns = await cls._load_recent_turns(redis, meeting_id)
        if not recent_turns:
            recent_turns = await cls._load_recent_turns_from_db(meeting_id)
        if not recent_turns:
            return {'rolling_summary': '', 'insights': [], 'voice_interject': None}

        rolling_summary = await cls._load_rolling_summary(
            redis, meeting_id, fallback=str(meeting_meta.get('rolling_summary') or '')
        )
        existing_recent = await cls._load_recent_insights_from_db(meeting_id, minutes=10)

        existing_summary_text = (
            '\n'.join(
                f'- [{item["category"]}] {item["title"]}（原话：{item["trigger_quote"][:40]}）'
                for item in existing_recent
            )
            if existing_recent
            else '无'
        )
        recent_transcripts_text = '\n'.join(
            f'{t.get("speakerLabel") or t.get("speaker_label") or "Speaker_1"}：{t.get("content") or ""}'
            for t in recent_turns[-20:]
        )

        current_time_str = TimezoneUtil.to_business_time(
            TimezoneUtil.utc_now(), 'Asia/Shanghai'
        ).strftime('%Y-%m-%d %H:%M（北京时间）')
        user_prompt = SLOW_BRAIN_USER_TEMPLATE.format(
            current_time=current_time_str,
            meeting_title=meeting_meta.get('title') or '企业内部会议',
            context_rules=meeting_meta.get('context_rules') or '无特殊预设规则',
            rolling_summary=rolling_summary or '暂无',
            existing_insights_summary=existing_summary_text,
            recent_transcripts=recent_transcripts_text,
        )

        try:
            result = await llm_provider.chat_json(SLOW_BRAIN_SYSTEM_PROMPT, user_prompt, temperature=0.2)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f'慢思考脑云端调用失败，自动降级本地演示引擎: {type(exc).__name__}: {exc}')
            result = await MockLLMProvider().chat_json(SLOW_BRAIN_SYSTEM_PROMPT, user_prompt, temperature=0.2)

        new_summary = str(result.get('rolling_summary') or '').strip()[:500]
        if new_summary:
            meeting_meta['rolling_summary'] = new_summary
            await cls._save_rolling_summary(redis, meeting_id, new_summary)
            await emit(
                'ROLLING_SUMMARY',
                {
                    'summary': new_summary,
                    'updatedAt': TimezoneUtil.format_rfc3339(TimezoneUtil.utc_now()),
                    'turnCount': len(recent_turns),
                },
            )

        raw_insights = result.get('insights')
        if not isinstance(raw_insights, list):
            raw_insights = []

        interject_mode = str(meeting_meta.get('interject_mode') or '2')
        severity_threshold = int(meeting_meta.get('severity_threshold') or cfg.slow_brain_threshold or 8)
        cooldown_seconds = int(meeting_meta.get('cooldown_seconds') or cfg.slow_brain_cooldown or 180)

        persisted_insights: list[dict[str, Any]] = []
        voice_interject: dict[str, Any] | None = None

        for raw in raw_insights:
            if not isinstance(raw, dict):
                continue
            category = str(raw.get('category') or 'logic_conflict').strip()
            if category not in _VALID_CATEGORIES:
                category = 'logic_conflict'
            try:
                severity = int(raw.get('severity', 5))
            except (TypeError, ValueError):
                severity = 5
            severity = max(1, min(10, severity))

            title = str(raw.get('title') or '').strip()[:120]
            content = str(raw.get('content') or '').strip()
            spoken_script = str(raw.get('spoken_script') or '').strip()[:500]
            trigger_quote = str(raw.get('trigger_quote') or '').strip()[:500]
            if not title or not content:
                continue

            # 阀门 1（前置）：严重度 < 6 直接丢弃
            if severity < 6:
                continue

            candidate = {
                'category': category,
                'severity': severity,
                'title': title,
                'content': content,
                'spoken_script': spoken_script or f'提醒大家一下，{title}，方便再确认一下吗？',
                'trigger_quote': trigger_quote,
            }

            # 阀门 0（去重）：与最近 10 分钟观点高度相似则丢弃
            if _is_duplicate_insight(candidate, existing_recent):
                logger.debug(f'慢思考脑去重跳过重复观点: meeting={meeting_id}, title={title}')
                continue

            # 三道防烦人冷静阀门分级决策
            notify_type = await cls._evaluate_valves(
                meeting_id=meeting_id,
                severity=severity,
                interject_mode=interject_mode,
                severity_threshold=severity_threshold,
                cooldown_seconds=cooldown_seconds,
                already_has_voice=(voice_interject is not None),
                redis=redis,
                get_state=get_state,
                get_last_speech_ts_ms=get_last_speech_ts_ms,
            )

            insight_id = await cls._persist_insight(
                meeting_id=meeting_id,
                category=category,
                severity=severity,
                title=title,
                content=content,
                spoken_script=candidate['spoken_script'],
                trigger_quote=trigger_quote,
                notify_type=notify_type,
            )

            payload = {
                'insightId': insight_id,
                'category': category,
                'severity': severity,
                'title': title,
                'content': content,
                'spokenScript': candidate['spoken_script'],
                'triggerQuote': trigger_quote,
                'notifyType': notify_type,
                'cooldownSeconds': cooldown_seconds,
            }
            await emit('PROACTIVE_INSIGHT', payload)
            persisted_insights.append(payload)
            existing_recent.append(candidate)

            if notify_type == '2' and voice_interject is None:
                voice_interject = payload

        return {
            'rolling_summary': new_summary,
            'insights': persisted_insights,
            'voice_interject': voice_interject,
        }

    @classmethod
    async def _evaluate_valves(
        cls,
        *,
        meeting_id: int,
        severity: int,
        interject_mode: str,
        severity_threshold: int,
        cooldown_seconds: int,
        already_has_voice: bool,
        redis: Any,
        get_state: GetStateCallback,
        get_last_speech_ts_ms: GetLastSpeechCallback,
    ) -> str:
        # 阀门 0（开关）：关闭主动提醒
        if interject_mode == '0':
            return '0'

        # 阀门 1（严重度门槛）：6 <= severity < threshold 仅弹窗举手
        if severity < severity_threshold:
            return '1'

        # 仅弹窗模式或本轮巡检已安排一条语音插话
        if interject_mode != '2' or already_has_voice:
            return '1'

        # 阀门 2（Redis 冷却锁）
        cooldown_key = f'meeting:{meeting_id}:cooldown'
        in_cooldown = False
        if redis is not None:
            try:
                in_cooldown = bool(await redis.exists(cooldown_key))
            except Exception as exc:
                logger.debug(f'检查冷却锁异常: {exc}')
        if in_cooldown and severity < 10:
            return '1'

        # 阀门 3（1.5 秒喘气间隙等待，最多等 4 秒）
        quiet_ok = await cls._wait_for_breathing_gap(
            meeting_id=meeting_id,
            redis=redis,
            get_state=get_state,
            get_last_speech_ts_ms=get_last_speech_ts_ms,
            min_gap_ms=1500,
            max_wait_sec=4.0,
        )
        if not quiet_ok:
            return '1'

        # 确认可开口插话 -> 写入冷却锁
        if redis is not None:
            try:
                await redis.set(cooldown_key, '1', ex=max(10, cooldown_seconds))
            except Exception as exc:
                logger.debug(f'写入冷却锁异常: {exc}')
        return '2'

    @classmethod
    async def _wait_for_breathing_gap(
        cls,
        *,
        meeting_id: int,
        redis: Any,
        get_state: GetStateCallback,
        get_last_speech_ts_ms: GetLastSpeechCallback,
        min_gap_ms: int = 1500,
        max_wait_sec: float = 4.0,
    ) -> bool:
        deadline = time.monotonic() + max_wait_sec
        while True:
            state = get_state()
            last_ts = get_last_speech_ts_ms()
            if redis is not None:
                try:
                    raw_ts = await redis.get(f'meeting:{meeting_id}:last_speech_ts')
                    if raw_ts is not None:
                        last_ts = max(last_ts, int(raw_ts.decode('utf-8') if isinstance(raw_ts, bytes) else raw_ts))
                except Exception:
                    pass
            now_ms = int(time.time() * 1000)
            gap_ok = (last_ts <= 0) or (now_ms - last_ts >= min_gap_ms)
            if state == 'LISTENING' and gap_ok:
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.3)

    @staticmethod
    async def _load_recent_turns(redis: Any, meeting_id: int) -> list[dict[str, Any]]:
        if redis is None:
            return []
        try:
            raw_items = await redis.lrange(f'meeting:{meeting_id}:recent_turns', -30, -1)
        except Exception:
            return []
        turns: list[dict[str, Any]] = []
        for raw in raw_items or []:
            try:
                text_raw = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
                turns.append(json.loads(text_raw))
            except Exception:
                continue
        return turns

    @staticmethod
    async def _load_recent_turns_from_db(meeting_id: int) -> list[dict[str, Any]]:
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                sql = text(
                    'SELECT speaker_label, content FROM mt_transcript '
                    'WHERE meeting_id = :meeting_id AND is_final = 1 '
                    'ORDER BY seq_no DESC LIMIT 20'
                )
                rows = (await db.execute(sql, {'meeting_id': meeting_id})).mappings().all()
                return [{'speakerLabel': r['speaker_label'], 'content': r['content']} for r in reversed(rows)]
        except Exception as exc:
            logger.debug(f'从数据库读取最近逐字稿失败: {exc}')
            return []

    @staticmethod
    async def _load_rolling_summary(redis: Any, meeting_id: int, fallback: str = '') -> str:
        if redis is not None:
            try:
                raw = await redis.get(f'meeting:{meeting_id}:rolling_summary')
                if raw:
                    return raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
            except Exception:
                pass
        return fallback

    @staticmethod
    async def _save_rolling_summary(redis: Any, meeting_id: int, summary: str) -> None:
        if redis is not None:
            try:
                await redis.set(f'meeting:{meeting_id}:rolling_summary', summary, ex=_ROLLING_SUMMARY_TTL_SECONDS)
            except Exception as exc:
                logger.debug(f'Redis 写入 rolling_summary 失败: {exc}')
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'UPDATE mt_meeting SET rolling_summary = :summary, update_time = :now '
                    'WHERE meeting_id = :meeting_id'
                ).bindparams(bindparam('now', type_=DbUtcDateTime()))
                await db.execute(
                    stmt,
                    {'summary': summary, 'now': TimezoneUtil.utc_now(), 'meeting_id': meeting_id},
                )
                await db.commit()
        except Exception as exc:
            logger.warning(f'落盘 rolling_summary 失败: {exc}')

    @staticmethod
    async def _load_recent_insights_from_db(meeting_id: int, minutes: int = 10) -> list[dict[str, Any]]:
        since = TimezoneUtil.utc_now() - timedelta(minutes=minutes)
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'SELECT insight_id, category, severity, title, trigger_quote '
                    'FROM mt_insight '
                    'WHERE meeting_id = :meeting_id AND create_time >= :since '
                    'ORDER BY insight_id DESC LIMIT 30'
                ).bindparams(bindparam('since', type_=DbUtcDateTime()))
                rows = (await db.execute(stmt, {'meeting_id': meeting_id, 'since': since})).mappings().all()
                return [dict(r) for r in rows]
        except Exception as exc:
            logger.debug(f'读取历史观点失败: {exc}')
            return []

    @staticmethod
    async def _persist_insight(
        *,
        meeting_id: int,
        category: str,
        severity: int,
        title: str,
        content: str,
        spoken_script: str,
        trigger_quote: str,
        notify_type: str,
    ) -> int:
        now = TimezoneUtil.utc_now()
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'INSERT INTO mt_insight ('
                    'meeting_id, category, severity, title, content, spoken_script, '
                    'trigger_quote, notify_type, user_feedback, create_time, update_time'
                    ') VALUES ('
                    ':meeting_id, :category, :severity, :title, :content, :spoken_script, '
                    ":trigger_quote, :notify_type, '0', :now, :now"
                    ')'
                ).bindparams(bindparam('now', type_=DbUtcDateTime()))
                res = await db.execute(
                    stmt,
                    {
                        'meeting_id': meeting_id,
                        'category': category,
                        'severity': severity,
                        'title': title,
                        'content': content,
                        'spoken_script': spoken_script,
                        'trigger_quote': trigger_quote,
                        'notify_type': notify_type,
                        'now': now,
                    },
                )
                await db.commit()
                return int(res.lastrowid or 0)
        except Exception as exc:
            logger.warning(f'落盘 mt_insight 失败: {exc}')
            return 0
