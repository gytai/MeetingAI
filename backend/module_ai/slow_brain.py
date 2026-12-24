"""
后台“学霸脑”（慢思考引擎：滚动摘要 + 6 类硬伤与常识巡检 + 三道防烦人冷静阀门）。

严格遵循 `docs/meeting_ai_prompts.md` §1.4 决策规范：
- 阀门 0（开关与去重）：关闭主动提醒时降级 `notify_type='0'`；10 分钟内高度相似观点去重丢弃；
- 阀门 1（严重度门槛）：`<6` 丢弃；`6 <= severity < threshold` 设为 `notify_type='1'`（仅弹窗举手）；
- 阀门 2（Redis 冷却锁）：`meeting:{id}:cooldown` 存在且 `severity < 10` 时降级 `notify_type='1'`；
- 阀门 3（1.5 秒喘气间隙）：等待最多 4 秒直到参会人停顿 >= 1.5s 且处于 `LISTENING`，否则降级 `notify_type='1'`。

会议室巡检循环可用 `defer_voice=True` 把阀门 3 的等待与后续确认移出协程：
`inspect` 只返回待语音确认候选，由会话的后台待播检查任务调用
`wait_voice_slot` / `mark_voice_confirmed` 完成确认与升级。
"""

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import CursorResult, bindparam, text, update
from sqlalchemy.exc import SQLAlchemyError

from common.types import DbUtcDateTime
from config.database import DataSourceRegistry
from exceptions.exception import DataSourceException
from module_ai.prompts import SLOW_BRAIN_SYSTEM_PROMPT, SLOW_BRAIN_USER_TEMPLATE
from module_ai.providers.base import AIConfigBundle, BaseLLMProvider
from module_ai.providers.mock_providers import MockLLMProvider
from module_meeting.entity.do.meeting_do import MtInsight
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
_MIN_CARD_SEVERITY = 6
_MAX_SEVERITY = 10
_MIN_DUPLICATE_QUOTE_LENGTH = 4
_DUPLICATE_QUOTE_OVERLAP = 0.72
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
            if shorter >= _MIN_DUPLICATE_QUOTE_LENGTH:
                overlap = sum(1 for ch in set(cand_quote) if ch in ex_quote)
                if overlap / max(1, len(set(cand_quote))) >= _DUPLICATE_QUOTE_OVERLAP:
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
        defer_voice: bool = False,
    ) -> dict[str, Any]:
        """
        先推送本轮所有卡片，再为最高优先级的提醒寻找一次语音插话机会。

        :param defer_voice: 为 True 时不等待喘气间隙，改为返回 `voice_candidate`
            待语音确认候选，由调用方（会议室会话）交给后台待播检查任务确认；
            默认 False 保持同步确认行为，兼容直接调用 inspect 的测试。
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

        current_time_str = TimezoneUtil.to_business_time(TimezoneUtil.utc_now(), 'Asia/Shanghai').strftime(
            '%Y-%m-%d %H:%M（北京时间）'
        )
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

        interject_mode = str(meeting_meta.get('interject_mode') or '2')
        severity_threshold = int(meeting_meta.get('severity_threshold') or cfg.slow_brain_threshold or 8)
        cooldown_seconds = int(meeting_meta.get('cooldown_seconds') or cfg.slow_brain_cooldown or 180)
        raw_insights = result.get('insights')
        persisted_insights = await cls._publish_cards(
            meeting_id=meeting_id,
            raw_insights=raw_insights if isinstance(raw_insights, list) else [],
            existing_recent=existing_recent,
            notify_type='0' if interject_mode == '0' else '1',
            cooldown_seconds=cooldown_seconds,
            emit=emit,
        )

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

        voice_interject = None
        voice_candidate = None
        candidate = max(persisted_insights, key=lambda card: card['severity'], default=None)
        if interject_mode == '2' and candidate and candidate['severity'] >= severity_threshold:
            if defer_voice:
                # 巡检协程不等语音：交给会话的后台待播检查任务去等喘气间隙并确认
                voice_candidate = candidate
            else:
                confirmed = await cls._confirm_voice(
                    meeting_id=meeting_id,
                    meeting_meta=meeting_meta,
                    candidate=candidate,
                    redis=redis,
                    get_state=get_state,
                    get_last_speech_ts_ms=get_last_speech_ts_ms,
                )
                if confirmed:
                    candidate['notifyType'] = '2'
                    voice_interject = candidate
                    await emit('INSIGHT_VOICE_CONFIRMED', {'insightId': candidate['insightId'], 'notifyType': '2'})

        return {
            'rolling_summary': new_summary,
            'insights': persisted_insights,
            'voice_interject': voice_interject,
            'voice_candidate': voice_candidate,
        }

    @classmethod
    async def _publish_cards(
        cls,
        *,
        meeting_id: int,
        raw_insights: list[Any],
        existing_recent: list[dict[str, Any]],
        notify_type: str,
        cooldown_seconds: int,
        emit: EmitCallback,
    ) -> list[dict[str, Any]]:
        """卡片先按侧边栏或弹窗落库，保证收到卡片后即可采纳或忽略。"""
        persisted_insights: list[dict[str, Any]] = []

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
            severity = max(1, min(_MAX_SEVERITY, severity))

            title = str(raw.get('title') or '').strip()[:120]
            content = str(raw.get('content') or '').strip()
            spoken_script = str(raw.get('spoken_script') or '').strip()[:500]
            trigger_quote = str(raw.get('trigger_quote') or '').strip()[:500]
            if not title or not content:
                continue

            # 阀门 1（前置）：严重度 < 6 直接丢弃
            if severity < _MIN_CARD_SEVERITY:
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
            await emit('PROACTIVE_INSIGHT', payload.copy())
            persisted_insights.append(payload)
            existing_recent.append(candidate)

        return persisted_insights

    @classmethod
    async def _confirm_voice(
        cls,
        *,
        meeting_id: int,
        meeting_meta: dict[str, Any],
        candidate: dict[str, Any],
        redis: Any,
        get_state: GetStateCallback,
        get_last_speech_ts_ms: GetLastSpeechCallback,
    ) -> bool:
        if not await cls.wait_voice_slot(
            meeting_id=meeting_id,
            meeting_meta=meeting_meta,
            candidate=candidate,
            redis=redis,
            get_state=get_state,
            get_last_speech_ts_ms=get_last_speech_ts_ms,
        ):
            return False
        # 等待停顿期间参会人可能已处理卡片，此时不再插话，也不占用冷却时间。
        if not await cls._mark_voice_if_pending(meeting_id, candidate['insightId']):
            return False

        # 确认可开口插话 -> 写入冷却锁
        if redis is not None:
            try:
                await redis.set(f'meeting:{meeting_id}:cooldown', '1', ex=max(10, candidate['cooldownSeconds']))
            except Exception as exc:
                logger.debug(f'写入冷却锁异常: {exc}')
        return True

    @classmethod
    async def wait_voice_slot(
        cls,
        *,
        meeting_id: int,
        meeting_meta: dict[str, Any],
        candidate: dict[str, Any],
        redis: Any,
        get_state: GetStateCallback,
        get_last_speech_ts_ms: GetLastSpeechCallback,
    ) -> bool:
        """延迟确认第一阶段：只查冷却锁并等待喘气间隙，不写库也不写冷却锁。"""
        if not candidate['insightId']:
            return False

        # 阀门 2（Redis 冷却锁）
        in_cooldown = False
        if redis is not None:
            try:
                in_cooldown = bool(await redis.exists(f'meeting:{meeting_id}:cooldown'))
            except Exception as exc:
                logger.debug(f'检查冷却锁异常: {exc}')
        if in_cooldown and candidate['severity'] < _MAX_SEVERITY:
            return False

        # 阀门 3（1.5 秒喘气间隙等待，最多等 4 秒）
        quiet_ok = await cls._wait_for_breathing_gap(
            meeting_id=meeting_id,
            meeting_meta=meeting_meta,
            redis=redis,
            get_state=get_state,
            get_last_speech_ts_ms=get_last_speech_ts_ms,
            min_gap_ms=1500,
            max_wait_sec=4.0,
        )
        return quiet_ok and get_state() == 'LISTENING' and str(meeting_meta.get('interject_mode') or '2') == '2'

    @classmethod
    async def mark_voice_confirmed(cls, meeting_id: int, insight_id: int) -> bool:
        """延迟确认第二阶段：语音任务安排成功后把卡片升级为 notifyType='2'（仅未处理时）。"""
        return await cls._mark_voice_if_pending(meeting_id, insight_id)

    @classmethod
    async def restore_voice_pending(cls, meeting_id: int, insight_id: int) -> bool:
        """延迟确认回滚：语音让路时把本卡片从 notifyType='2' 降回 '1'，不触碰用户反馈字段。"""
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                updated = await db.execute(
                    update(MtInsight)
                    .where(
                        MtInsight.meeting_id == meeting_id,
                        MtInsight.insight_id == insight_id,
                        MtInsight.notify_type == '2',
                    )
                    .values(notify_type='1', update_time=TimezoneUtil.utc_now())
                )
                if not isinstance(updated, CursorResult) or updated.rowcount != 1:
                    return False
                await db.commit()
                return True
        except (SQLAlchemyError, DataSourceException) as exc:
            logger.warning(f'回滚提醒语音状态失败: meeting={meeting_id}, insight={insight_id}: {type(exc).__name__}')
            return False

    @staticmethod
    async def _mark_voice_if_pending(meeting_id: int, insight_id: int) -> bool:
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                updated = await db.execute(
                    update(MtInsight)
                    .where(
                        MtInsight.meeting_id == meeting_id,
                        MtInsight.insight_id == insight_id,
                        MtInsight.user_feedback == '0',
                        MtInsight.notify_type == '1',
                    )
                    .values(notify_type='2', update_time=TimezoneUtil.utc_now())
                )
                if not isinstance(updated, CursorResult) or updated.rowcount != 1:
                    return False
                await db.commit()
                return True
        except (SQLAlchemyError, DataSourceException) as exc:
            logger.warning(f'更新提醒语音状态失败: meeting={meeting_id}, insight={insight_id}: {type(exc).__name__}')
            return False

    @classmethod
    async def _wait_for_breathing_gap(
        cls,
        *,
        meeting_id: int,
        meeting_meta: dict[str, Any],
        redis: Any,
        get_state: GetStateCallback,
        get_last_speech_ts_ms: GetLastSpeechCallback,
        min_gap_ms: int = 1500,
        max_wait_sec: float = 4.0,
    ) -> bool:
        deadline = time.monotonic() + max_wait_sec
        while True:
            last_ts = get_last_speech_ts_ms()
            if redis is not None:
                try:
                    raw_ts = await redis.get(f'meeting:{meeting_id}:last_speech_ts')
                    if raw_ts is not None:
                        last_ts = max(last_ts, int(raw_ts.decode('utf-8') if isinstance(raw_ts, bytes) else raw_ts))
                except Exception:
                    pass
            # 等 Redis 或轮询期间，主持人可以关闭插话，快对话也随时有优先权。
            state = get_state()
            if str(meeting_meta.get('interject_mode') or '2') != '2' or state not in {'LISTENING', 'ALERT'}:
                return False
            last_ts = max(last_ts, get_last_speech_ts_ms())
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
                # 语音确认依赖真实卡片 ID，交给 ORM 兼容各数据库的主键回填方式。
                card = MtInsight(
                    meeting_id=meeting_id,
                    category=category,
                    severity=severity,
                    title=title,
                    content=content,
                    spoken_script=spoken_script,
                    trigger_quote=trigger_quote,
                    notify_type=notify_type,
                    user_feedback='0',
                    create_time=now,
                    update_time=now,
                )
                db.add(card)
                await db.flush()
                insight_id = card.insight_id
                await db.commit()
                return insight_id
        except Exception as exc:
            logger.warning(f'落盘 mt_insight 失败: {exc}')
            return 0
