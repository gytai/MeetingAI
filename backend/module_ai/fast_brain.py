"""
前台“嘴替脑”（快对话引擎：唤醒问答 / 追问 / 被打断续聊 / 主动插话播报）。

负责构建快对话上下文、并发驱动 LLM 流式生成与 TTS 流式切片、下发
`AVATAR_STATE` / `QA_DELTA` / `TTS_AUDIO` / `QA_DONE`，记录首字延迟，
并在收到 `asyncio.CancelledError`（语音打断 / 静音）时立刻急刹车安全收尾。
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from module_ai.prompts import FAST_BRAIN_SYSTEM_PROMPT, FAST_BRAIN_USER_TEMPLATE
from module_ai.providers.base import AIConfigBundle, BaseLLMProvider, BaseTTSProvider
from module_ai.providers.mock_providers import MockLLMProvider
from utils.log_util import logger

EmitCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
StateCallback = Callable[..., Awaitable[None]]
PersistQACallback = Callable[['ActiveTurn', str, bool, int | None, int | None], Awaitable[int]]

_RECENT_QA_TTL_SECONDS = 4 * 3600
_RECENT_QA_MAX_ITEMS = 8


@dataclass(slots=True)
class ActiveTurn:
    """当前正在进行中的一轮小美发言快照（供 `INTERRUPT` 随时精确截断）。"""

    turn_id: str
    question: str
    full_answer: str = ''
    asker: str = '参会人'
    input_type: str = 'voice'
    start_ts: float = 0.0
    first_token_ms: int | None = None
    is_proactive: bool = False
    insight_id: int | None = None
    persisted: bool = False
    total_tts_duration_ms: int = 0


async def load_recent_qa_history(redis: Any, meeting_id: int) -> str:
    """从 Redis 读取最近 8 轮小美对话记录（含被打断截断标记）。"""
    if redis is None:
        return '暂无历史问答'
    try:
        raw_items = await redis.lrange(f'meeting:{meeting_id}:recent_qa', -_RECENT_QA_MAX_ITEMS, -1)
    except Exception as exc:
        logger.debug(f'读取 recent_qa 失败: {exc}')
        return '暂无历史问答'
    if not raw_items:
        return '暂无历史问答'

    lines: list[str] = []
    for raw in raw_items:
        try:
            text_raw = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
            item = json.loads(text_raw)
            asker = item.get('asker') or '参会人'
            q = item.get('question') or ''
            a = item.get('assistant') or ''
            lines.append(f'{asker}：{q}\n小美：{a}')
        except Exception:
            continue
    return '\n'.join(lines) if lines else '暂无历史问答'


async def append_recent_qa(
    redis: Any,
    meeting_id: int,
    *,
    asker: str,
    question: str,
    assistant_text: str,
) -> None:
    """将本轮问答（或打断截断后的播报前缀）追加至 Redis `meeting:{id}:recent_qa`。"""
    if redis is None:
        return
    key = f'meeting:{meeting_id}:recent_qa'
    record = json.dumps(
        {'asker': asker, 'question': question, 'assistant': assistant_text},
        ensure_ascii=False,
    )
    try:
        await redis.rpush(key, record)
        await redis.ltrim(key, -_RECENT_QA_MAX_ITEMS, -1)
        await redis.expire(key, _RECENT_QA_TTL_SECONDS)
    except Exception as exc:
        logger.debug(f'写入 recent_qa 失败: {exc}')


async def _load_recent_transcripts_text(redis: Any, meeting_id: int) -> str:
    if redis is None:
        return '暂无最近发言'
    try:
        raw_items = await redis.lrange(f'meeting:{meeting_id}:recent_turns', -30, -1)
    except Exception:
        return '暂无最近发言'
    if not raw_items:
        return '暂无最近发言'
    lines: list[str] = []
    for raw in raw_items:
        try:
            text_raw = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
            item = json.loads(text_raw)
            spk = item.get('speakerLabel') or item.get('speaker_label') or 'Speaker_1'
            content = item.get('content') or ''
            if content:
                lines.append(f'{spk}：{content}')
        except Exception:
            continue
    return '\n'.join(lines) if lines else '暂无最近发言'


async def _load_rolling_summary(redis: Any, meeting_id: int, fallback: str = '') -> str:
    if redis is not None:
        try:
            val = await redis.get(f'meeting:{meeting_id}:rolling_summary')
            if val:
                return val.decode('utf-8') if isinstance(val, (bytes, bytearray)) else str(val)
        except Exception:
            pass
    return fallback or '会议进行中，暂未生成阶段摘要。'


class FastBrain:
    """前台快对话脑：流式问答 + 流式语音切片下发 + 秒级打断取消。"""

    @classmethod
    async def answer_query(
        cls,
        *,
        meeting_id: int,
        meeting_meta: dict[str, Any],
        active_turn: ActiveTurn,
        cfg: AIConfigBundle,
        llm_provider: BaseLLMProvider,
        tts_provider: BaseTTSProvider,
        redis: Any,
        emit: EmitCallback,
        set_state: StateCallback,
        persist_qa: PersistQACallback,
        defer_followup: bool = False,
    ) -> None:
        """
        执行一轮快对话问答：LLM 流式吐字同时送入 TTS 流式切片推送前端。

        若外部调用 `task.cancel()`（语音打断），会立刻终止内部 LLM 与 TTS 子协程并向上抛出 `CancelledError`。
        """
        await set_state(
            'THINKING',
            emotion='thinking',
            reason='answering_query',
            turn_id=active_turn.turn_id,
            followup_remain_sec=0,
        )

        # 仅喊唤醒词无后续问题时，极速口播应答并进入追问窗口
        question = active_turn.question.strip()
        if not question:
            greeting = '我在呢，请问有什么可以帮您？'
            await cls._stream_fixed_script(
                script=greeting,
                active_turn=active_turn,
                tts_provider=tts_provider,
                emit=emit,
                set_state=set_state,
                emit_qa_delta=True,
                reason='wake_ack',
            )
            await append_recent_qa(
                redis,
                meeting_id,
                asker=active_turn.asker,
                question=meeting_meta.get('wake_word') or '小美同学',
                assistant_text=greeting,
            )
            qa_id = await persist_qa(active_turn, greeting, False, None, None)
            await emit(
                'QA_DONE',
                {
                    'turnId': active_turn.turn_id,
                    'qaId': qa_id,
                    'fullAnswer': greeting,
                    'spokenAnswer': greeting,
                    'wasInterrupted': False,
                    'firstTokenMs': active_turn.first_token_ms or 50,
                },
            )
            if not defer_followup:
                await set_state(
                    'FOLLOWUP',
                    emotion='friendly',
                    reason='awaiting_followup',
                    turn_id=active_turn.turn_id,
                    followup_remain_sec=cfg.followup_window,
                )
            return

        context_started_at = time.perf_counter()
        rolling_summary, recent_transcripts, recent_qa_history = await asyncio.gather(
            _load_rolling_summary(redis, meeting_id, fallback=str(meeting_meta.get('rolling_summary') or '')),
            _load_recent_transcripts_text(redis, meeting_id),
            load_recent_qa_history(redis, meeting_id),
        )

        user_prompt = FAST_BRAIN_USER_TEMPLATE.format(
            meeting_title=meeting_meta.get('title') or '企业内部会议',
            context_rules=meeting_meta.get('context_rules') or '无特殊预设规则',
            rolling_summary=rolling_summary,
            recent_transcripts=recent_transcripts,
            recent_qa_history=recent_qa_history,
            asker_label=active_turn.asker,
            input_type=active_turn.input_type,
            question=question,
        )

        tts_queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def _text_iter() -> AsyncIterator[str]:
            while True:
                piece = await tts_queue.get()
                if piece is None:
                    break
                yield piece

        async def _llm_producer() -> None:
            model_started_at = time.perf_counter()

            async def publish_delta(delta: str) -> None:
                if not delta:
                    return
                if active_turn.first_token_ms is None:
                    now = time.perf_counter()
                    active_turn.first_token_ms = max(1, int((now - active_turn.start_ts) * 1000))
                    # 从收到语音定稿或文字问题开始计时，不记录问题、回答和模型凭证。
                    logger.info(
                        f'快对话首字 meeting={meeting_id} turn={active_turn.turn_id} input={active_turn.input_type} '
                        f'prepare_ms={int((context_started_at - active_turn.start_ts) * 1000)} '
                        f'context_ms={int((model_started_at - context_started_at) * 1000)} '
                        f'model_ms={int((now - model_started_at) * 1000)} total_ms={active_turn.first_token_ms}'
                    )
                active_turn.full_answer += delta
                await emit(
                    'QA_DELTA',
                    {
                        'turnId': active_turn.turn_id,
                        'question': active_turn.question,
                        'delta': delta,
                        'accumulatedText': active_turn.full_answer,
                        'isFinal': False,
                    },
                )
                await tts_queue.put(delta)

            try:
                try:
                    async for delta in llm_provider.chat_stream(FAST_BRAIN_SYSTEM_PROMPT, user_prompt, temperature=0.4):
                        await publish_delta(delta)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning(f'云端快对话脑流式异常: {type(exc).__name__}')
                    if not active_turn.full_answer:
                        await emit(
                            'ERROR',
                            {
                                'code': 'PROVIDER_FALLBACK',
                                'message': '云端模型响应超时，已自动切换至备用引擎',
                            },
                        )
                        fallback_llm = MockLLMProvider()
                        async for delta in fallback_llm.chat_stream(
                            FAST_BRAIN_SYSTEM_PROMPT, user_prompt, temperature=0.4
                        ):
                            await publish_delta(delta)

                # 发送最终定稿 QA_DELTA
                await emit(
                    'QA_DELTA',
                    {
                        'turnId': active_turn.turn_id,
                        'question': active_turn.question,
                        'delta': '',
                        'accumulatedText': active_turn.full_answer,
                        'isFinal': True,
                    },
                )
            finally:
                await tts_queue.put(None)

        async def _tts_consumer() -> None:
            switched_to_speaking = False
            async for chunk in tts_provider.synthesize_stream(_text_iter(), active_turn.turn_id):
                if not switched_to_speaking and chunk.text:
                    switched_to_speaking = True
                    await set_state(
                        'SPEAKING',
                        emotion='friendly',
                        reason='answering_query',
                        turn_id=active_turn.turn_id,
                        followup_remain_sec=0,
                    )
                if chunk.duration_ms and chunk.duration_ms > 0:
                    active_turn.total_tts_duration_ms += int(chunk.duration_ms)
                await emit('TTS_AUDIO', chunk.to_ws_payload())

        producer_task = asyncio.create_task(_llm_producer())
        consumer_task = asyncio.create_task(_tts_consumer())

        try:
            await asyncio.gather(producer_task, consumer_task)
        except asyncio.CancelledError:
            for t in (producer_task, consumer_task):
                if not t.done():
                    t.cancel()
            await asyncio.gather(producer_task, consumer_task, return_exceptions=True)
            raise
        except Exception:
            for t in (producer_task, consumer_task):
                if not t.done():
                    t.cancel()
            await asyncio.gather(producer_task, consumer_task, return_exceptions=True)
            raise

        full_answer = active_turn.full_answer.strip()
        await append_recent_qa(
            redis,
            meeting_id,
            asker=active_turn.asker,
            question=active_turn.question,
            assistant_text=full_answer,
        )
        qa_id = await persist_qa(active_turn, full_answer, False, None, None)

        await emit(
            'QA_DONE',
            {
                'turnId': active_turn.turn_id,
                'qaId': qa_id,
                'fullAnswer': full_answer,
                'spokenAnswer': full_answer,
                'wasInterrupted': False,
                'firstTokenMs': active_turn.first_token_ms or 0,
            },
        )
        if not defer_followup:
            await set_state(
                'FOLLOWUP',
                emotion='friendly',
                reason='awaiting_followup',
                turn_id=active_turn.turn_id,
                followup_remain_sec=cfg.followup_window,
            )

    @classmethod
    async def speak_proactive_script(
        cls,
        *,
        script: str,
        active_turn: ActiveTurn,
        tts_provider: BaseTTSProvider,
        emit: EmitCallback,
        set_state: StateCallback,
        followup_window: int = 10,
        defer_followup: bool = False,
    ) -> None:
        """
        为主动预警（`notifyType='2'`）播报温和插话口播脚本，全程可被 `INTERRUPT` 立即打断。
        """
        await cls._stream_fixed_script(
            script=script,
            active_turn=active_turn,
            tts_provider=tts_provider,
            emit=emit,
            set_state=set_state,
            emit_qa_delta=False,
            reason='proactive_interject',
        )
        if not defer_followup:
            await set_state(
                'FOLLOWUP',
                emotion='friendly',
                reason='post_proactive_followup',
                turn_id=active_turn.turn_id,
                followup_remain_sec=followup_window,
            )

    @classmethod
    async def _stream_fixed_script(
        cls,
        *,
        script: str,
        active_turn: ActiveTurn,
        tts_provider: BaseTTSProvider,
        emit: EmitCallback,
        set_state: StateCallback,
        emit_qa_delta: bool,
        reason: str,
    ) -> None:
        clean_script = (script or '').strip()
        if not clean_script:
            return
        active_turn.full_answer = clean_script
        active_turn.first_token_ms = max(1, int((time.perf_counter() - active_turn.start_ts) * 1000))

        if emit_qa_delta:
            await emit(
                'QA_DELTA',
                {
                    'turnId': active_turn.turn_id,
                    'question': active_turn.question,
                    'delta': clean_script,
                    'accumulatedText': clean_script,
                    'isFinal': True,
                },
            )

        async def _one_shot_iter() -> AsyncIterator[str]:
            yield clean_script

        await set_state(
            'SPEAKING',
            emotion='alert' if reason == 'proactive_interject' else 'friendly',
            reason=reason,
            turn_id=active_turn.turn_id,
            followup_remain_sec=0,
        )
        async for chunk in tts_provider.synthesize_stream(_one_shot_iter(), active_turn.turn_id):
            if chunk.duration_ms and chunk.duration_ms > 0:
                active_turn.total_tts_duration_ms += int(chunk.duration_ms)
            await emit('TTS_AUDIO', chunk.to_ws_payload())
