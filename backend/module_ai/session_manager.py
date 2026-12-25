"""
实时会议室会话管理器（MeetingSessionManager）。

统筹每场在线会议的 WebSocket 连接集合、数字人状态机、流式 ASR 协程、
前台快对话脑协程（支持秒级语音打断与截断记忆）以及后台慢思考巡检循环。
"""

import asyncio
import base64
import inspect
import json
import time
import uuid
import wave
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import bindparam, text
from starlette.websockets import WebSocketState

from common.types import DbUtcDateTime
from config.database import DataSourceRegistry
from module_ai.echo_guard import evaluate_speaking_transcript, is_echo_transcript
from module_ai.fast_brain import ActiveTurn, FastBrain, append_recent_qa
from module_ai.offline_transcriber import allocate_recording_path
from module_ai.prompts import detect_wake_word, is_followup_exit
from module_ai.providers.base import AIConfigBundle, TranscriptChunk
from module_ai.providers.factory import AIProviderFactory, RealtimeLLMClients
from module_ai.slow_brain import SlowBrain
from module_ai.transcript_merger import join_transcript_text, should_merge_transcript
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_REDIS_STATE_TTL_SECONDS = 4 * 3600
_RECENT_TURNS_MAX_ITEMS = 30
_MIN_RECORDING_PCM_BYTES = 9600  # 约 0.3 秒 @ 16kHz 16-bit mono
_SLOW_QUIET_SECONDS = 2.0
_SLOW_MAX_WAIT_SECONDS = 8.0
_AI_CONFIG_TTL_SECONDS = 15
_PLAYBACK_TAIL_GUARD_SECONDS = 0.8
_ECHO_AFTERGLOW_SECONDS = 2.5
_PLAYBACK_FALLBACK_BUFFER_SECONDS = 2.5
_PLAYBACK_FALLBACK_MAX_SECONDS = 90.0


def _now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class MeetingSession:
    """单场在线会议的运行时上下文。"""

    meeting_id: int
    websockets: set[WebSocket] = field(default_factory=set)
    state: str = 'LISTENING'  # LISTENING | THINKING | SPEAKING | ALERT | FOLLOWUP
    active_fast_task: asyncio.Task[Any] | None = None
    slow_loop_task: asyncio.Task[Any] | None = None
    followup_timer_task: asyncio.Task[Any] | None = None
    alert_reset_task: asyncio.Task[Any] | None = None
    playback_timer_task: asyncio.Task[Any] | None = None
    playback_tail_guard_task: asyncio.Task[Any] | None = None
    asr_task: asyncio.Task[Any] | None = None
    # 后台待播语音检查任务：每场最多一个，较新高危候选可取代旧候选
    pending_voice_task: asyncio.Task[Any] | None = None
    pending_voice_severity: int = 0
    audio_queue: asyncio.Queue[bytes | None] | None = None
    active_turn: ActiveTurn | None = None
    last_turn: ActiveTurn | None = None
    last_qa_id: int | None = None
    # 播放态同步与回声过滤上下文（与前端真实扬声器播放对齐，避免推流完立刻抢跑切 FOLLOWUP）
    playback_turn_id: str = ''
    playback_is_proactive: bool = False
    playback_script: str = ''
    playback_started_at: float = 0.0
    playback_ended_at: float = 0.0
    last_spoken_script: str = ''
    playback_followup_window: int = 10
    playback_followup_reason: str = 'awaiting_followup'
    meeting_meta: dict[str, Any] = field(default_factory=dict)
    seq_no: int = 0
    last_final_transcript: dict[str, Any] | None = None
    started_epoch_ms: int = field(default_factory=_now_ms)
    # 会议真实开始时刻（aware UTC，来自 mt_meeting.start_time）；未开始会议为 None。
    # 实时转写相对时间与 SESSION_READY.startTime 均以此为基准，避免晚开麦/重连漂移。
    meeting_start_utc: datetime | None = None
    new_final_turns_since_slow: int = 0
    last_speech_ts_ms: int = 0
    redis: Any = None
    slow_changed: asyncio.Event = field(default_factory=asyncio.Event)
    slow_first_pending_at: float | None = None
    slow_last_speech_at: float = 0.0
    slow_forced: bool = False
    ai_config: AIConfigBundle | None = field(default=None, repr=False)
    config_expires_at: float = 0.0
    config_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    llm_clients: RealtimeLLMClients = field(default_factory=RealtimeLLMClients, repr=False)
    speaker_aliases: dict[str, str] = field(default_factory=dict)
    # 在线双轨录音留存上下文（无论云端 ASR/LLM 是否可达，均完整保存多段 WAV）
    recording_writer: wave.Wave_write | None = None
    recording_rel_path: str = ''
    recording_abs_path: Path | None = None
    recording_pcm_bytes: int = 0
    recording_sample_rate: int = 16000
    recording_segment_no: int = 0
    recording_live_turns: int = 0
    recording_operator: str = ''
    recording_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    asr_available: bool = True
    llm_available: bool = True
    service_status_reason: str = ''

    def queue_inspection(self, *, force: bool = False, final_at: float | None = None) -> None:
        """合并等待中的巡检，手动触发只唤醒同一个工作协程。"""
        now = time.perf_counter() if final_at is None else final_at
        if self.slow_first_pending_at is None:
            self.slow_first_pending_at = now
        if final_at is not None:
            self.new_final_turns_since_slow += 1
            self.slow_last_speech_at = now
        self.slow_forced |= force
        self.slow_changed.set()

    @property
    def meeting_start_epoch_ms(self) -> int | None:
        """会议开始时刻的墙钟毫秒时间戳；会议未开始时为 None。"""
        if self.meeting_start_utc is None:
            return None
        return int(self.meeting_start_utc.timestamp() * 1000)

    def inspection_delay(self, now: float) -> float:
        """从首句定稿起限制总等待时间，持续说话也不能无限延后。"""
        if self.slow_forced or self.slow_first_pending_at is None:
            return 0.0
        max_wait = _SLOW_MAX_WAIT_SECONDS
        if self.ai_config is not None:
            max_wait = min(max_wait, self.ai_config.slow_brain_interval)
        deadline = min(self.slow_first_pending_at + max_wait, self.slow_last_speech_at + _SLOW_QUIET_SECONDS)
        return max(0.0, deadline - now)

    def reset_inspection(self) -> None:
        self.slow_first_pending_at = None
        self.slow_last_speech_at = 0.0
        self.new_final_turns_since_slow = 0
        self.slow_forced = False
        self.slow_changed.clear()

    def active_echo_scripts(self, now: float | None = None) -> list[str]:
        """收集当前正在播报及刚结束余音窗口内的台词文本，供回声过滤器比对。"""
        ts = time.perf_counter() if now is None else now
        scripts: list[str] = []
        if self.state == 'SPEAKING':
            if self.playback_script:
                scripts.append(self.playback_script)
            if self.active_turn is not None and self.active_turn.full_answer:
                if self.active_turn.full_answer not in scripts:
                    scripts.append(self.active_turn.full_answer)
        if self.last_spoken_script and self.playback_ended_at > 0 and (ts - self.playback_ended_at) <= _ECHO_AFTERGLOW_SECONDS:
            if self.last_spoken_script not in scripts:
                scripts.append(self.last_spoken_script)
        return scripts


class MeetingSessionManager:
    """全局在线会议室会话注册表与实时协议调度中枢。"""

    def __init__(self) -> None:
        self._sessions: dict[int, MeetingSession] = {}

    def _get_or_create_session(self, meeting_id: int, redis: Any = None) -> MeetingSession:
        session = self._sessions.get(meeting_id)
        if session is None:
            session = MeetingSession(meeting_id=meeting_id, redis=redis)
            self._sessions[meeting_id] = session
        elif redis is not None:
            session.redis = redis
        return session

    # ------------------------------------------------------------------
    # 对外暴露的会议生命周期与 WebSocket 入口
    # ------------------------------------------------------------------

    async def start_meeting_state(self, meeting_id: int, redis: Any) -> None:
        """
        开始会议时初始化 Redis 实时上下文与内存会话态。

        :param meeting_id: 会议 ID
        :param redis: 异步 Redis 客户端
        """
        session = self._get_or_create_session(meeting_id, redis=redis)
        session.state = 'LISTENING'
        session.started_epoch_ms = _now_ms()
        session.reset_inspection()
        session.last_final_transcript = None
        await self._load_meeting_meta(session)

        if redis is not None:
            try:
                await redis.set(f'meeting:{meeting_id}:state', 'LISTENING', ex=_REDIS_STATE_TTL_SECONDS)
                await redis.set(f'meeting:{meeting_id}:last_speech_ts', '0', ex=_REDIS_STATE_TTL_SECONDS)
                if session.meeting_meta.get('rolling_summary'):
                    await redis.set(
                        f'meeting:{meeting_id}:rolling_summary',
                        str(session.meeting_meta['rolling_summary']),
                        ex=_REDIS_STATE_TTL_SECONDS,
                    )
            except Exception as exc:
                logger.warning(f'初始化会议 {meeting_id} Redis 状态失败: {exc}')

    async def stop_meeting(self, meeting_id: int, redis: Any) -> None:
        """
        结束会议时取消所有后台协程、关闭 ASR 流、通知在线前端并清理活跃态。

        :param meeting_id: 会议 ID
        :param redis: 异步 Redis 客户端
        """
        session = self._sessions.pop(meeting_id, None)
        if session is not None:
            await self._finalize_recording_segment(session, broadcast=False)
            await self._cancel_session_tasks(session)
            for ws in list(session.websockets):
                try:
                    await self._send_ws(
                        ws,
                        'AVATAR_STATE',
                        {
                            'state': 'listening',
                            'emotion': 'neutral',
                            'reason': 'meeting_ended',
                            'turnId': '',
                            'followupRemainSec': 0,
                        },
                    )
                except Exception:
                    pass
            session.websockets.clear()

        if redis is not None:
            try:
                await redis.delete(
                    f'meeting:{meeting_id}:state',
                    f'meeting:{meeting_id}:cooldown',
                )
            except Exception as exc:
                logger.debug(f'清理会议 {meeting_id} Redis 键失败: {exc}')

    async def handle_websocket(
        self,
        meeting_id: int,
        websocket: WebSocket,
        user_info: dict[str, Any],
        redis: Any,
    ) -> None:
        """
        处理单条会议室 WebSocket 全双工连接，涵盖握手初始化、帧循环与断线清理。

        :param meeting_id: 会议 ID
        :param websocket: FastAPI WebSocket 实例
        :param user_info: 鉴权解析后的当前用户信息字典
        :param redis: 异步 Redis 客户端
        """
        if websocket.client_state == WebSocketState.CONNECTING:
            await websocket.accept()

        session = self._get_or_create_session(meeting_id, redis=redis)
        meta = await self._load_meeting_meta(session)
        if not meta:
            await websocket.close(code=4004, reason='Meeting not found')
            return

        can_manage = bool(user_info.get('can_manage', True)) if isinstance(user_info, dict) else True

        # 若会议处于“未开始(0)”，仅发起人/主持人/管理员连接进入会议室后自动流转为“进行中(1)”
        if str(meta.get('status') or '0') == '0' and can_manage:
            written_start = await self._mark_meeting_in_progress(meeting_id)
            meta['status'] = '1'
            if meta.get('start_time') is None:
                # COALESCE 刚把 :now 写入 start_time：同步内存基准，
                # 保证自动开会当场产出的发言时间轴也相对会议开始而非建流时刻
                meta['start_time'] = written_start
                session.meeting_start_utc = written_start
            if not session.started_epoch_ms:
                session.started_epoch_ms = _now_ms()

        session.websockets.add(websocket)
        cfg = await self._load_ai_config(session)

        if redis is not None:
            try:
                await redis.set(f'meeting:{meeting_id}:state', session.state, ex=_REDIS_STATE_TTL_SECONDS)
            except Exception:
                pass

        # 确保后台慢思考循环已启动
        if session.slow_loop_task is None or session.slow_loop_task.done():
            session.slow_loop_task = asyncio.create_task(self._slow_brain_loop(session))

        # 握手成功 -> 立即下发 SESSION_READY
        rolling_summary = await self._get_rolling_summary(session)
        rec_count, pending_rec_count = await self._load_recording_counts(meeting_id)
        session.recording_segment_no = max(session.recording_segment_no, rec_count)
        if isinstance(user_info, dict):
            session.recording_operator = str(
                user_info.get('user_name') or user_info.get('userName') or session.recording_operator or ''
            )

        await self._send_ws(
            websocket,
            'SESSION_READY',
            {
                'meetingId': meeting_id,
                'title': meta.get('title') or '',
                'state': session.state,
                'wakeWord': meta.get('wake_word') or '小美同学',
                'interjectMode': str(meta.get('interject_mode') or '2'),
                'providerMode': cfg.effective_mode,
                'rollingSummary': rolling_summary,
                'recordingCount': rec_count,
                'pendingRecordingCount': pending_rec_count,
                'asrAvailable': session.asr_available,
                'llmAvailable': session.llm_available,
                'serviceStatusReason': session.service_status_reason,
                # 会议真实开始时刻（RFC3339 UTC）；未开始时为 null，
                # 客户端以“startTime + startMs”还原每句发言的真实时分秒
                'startTime': (
                    TimezoneUtil.format_rfc3339(session.meeting_start_utc) if session.meeting_start_utc else None
                ),
            },
        )
        # 异步探测语音与大模型服务实时可达性，完成后广播 SERVICE_STATUS（不阻塞握手）
        asyncio.create_task(self._probe_and_broadcast_service_status(session))

        default_asker = (
            str(user_info.get('nick_name') or user_info.get('nickName') or user_info.get('user_name') or user_info.get('userName') or '参会人')
            if isinstance(user_info, dict)
            else '参会人'
        )

        try:
            while True:
                message = await websocket.receive()
                msg_type = message.get('type')
                if msg_type == 'websocket.disconnect':
                    break

                raw_bytes = message.get('bytes')
                if raw_bytes is not None:
                    await self._handle_binary_audio(session, raw_bytes)
                    continue

                raw_text = message.get('text')
                if raw_text is None:
                    continue

                try:
                    envelope = json.loads(raw_text)
                except json.JSONDecodeError:
                    await self._send_ws(
                        websocket,
                        'ERROR',
                        {'code': 'INVALID_JSON', 'message': 'WebSocket 消息不是合法的 JSON 格式'},
                    )
                    continue

                event_type = str(envelope.get('type') or '').upper()
                payload = envelope.get('payload')
                if not isinstance(payload, dict):
                    payload = {}

                if event_type == 'PING':
                    await self._send_ws(websocket, 'PONG', {'ts': payload.get('ts') or _now_ms()})
                elif event_type == 'AUDIO_CHUNK':
                    await self._handle_audio_chunk(session, payload)
                elif event_type == 'SIMULATE_SPEECH':
                    await self._handle_simulate_speech(session, payload)
                elif event_type == 'TEXT_QUERY':
                    await self._handle_text_query(session, payload, default_asker=default_asker)
                elif event_type == 'INTERRUPT':
                    await self._handle_interrupt(session, payload)
                elif event_type == 'CONTROL':
                    await self._handle_control(session, payload, websocket=websocket, can_manage=can_manage)
                else:
                    await self._send_ws(
                        websocket,
                        'ERROR',
                        {'code': 'UNKNOWN_EVENT', 'message': f'不支持的信令类型: {event_type}'},
                    )
        except WebSocketDisconnect:
            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f'会议 {meeting_id} WebSocket 循环异常: {type(exc).__name__}: {exc}')
        finally:
            session.websockets.discard(websocket)
            # 若该会议室已无在线连接，自动封口未保存的录音段并释放后台协程
            if not session.websockets:
                await self._finalize_recording_segment(session, broadcast=False)
                await self._cancel_session_tasks(session)

    # ------------------------------------------------------------------
    # 上行事件处理器
    # ------------------------------------------------------------------

    async def _handle_binary_audio(self, session: MeetingSession, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        await self._write_recording_pcm(session, pcm_bytes, sample_rate=16000)
        await self._ensure_asr_pipeline(session)
        if session.audio_queue is not None:
            if session.audio_queue.full():
                try:
                    session.audio_queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                session.audio_queue.put_nowait(pcm_bytes)
            except asyncio.QueueFull:
                pass

    async def _handle_audio_chunk(self, session: MeetingSession, payload: dict[str, Any]) -> None:
        is_speech = bool(payload.get('isSpeech', False))
        rms = float(payload.get('rms') or 0.0)
        if is_speech or rms >= 0.025:
            await self._touch_last_speech_ts(session)

        audio_b64 = payload.get('audioBase64')
        if audio_b64:
            try:
                pcm_bytes = base64.b64decode(audio_b64)
            except Exception:
                pcm_bytes = b''
            if pcm_bytes:
                sample_rate = int(payload.get('sampleRate') or 16000)
                await self._write_recording_pcm(session, pcm_bytes, sample_rate=sample_rate)
                await self._ensure_asr_pipeline(session, sample_rate=sample_rate)
                if session.audio_queue is not None:
                    await session.audio_queue.put(pcm_bytes)

    async def _handle_simulate_speech(self, session: MeetingSession, payload: dict[str, Any]) -> None:
        speaker = str(payload.get('speaker') or 'Speaker_1').strip() or 'Speaker_1'
        content = str(payload.get('text') or '').strip()
        if not content:
            return
        is_final = bool(payload.get('isFinal', True))
        trigger_slow_brain = bool(payload.get('triggerSlowBrain', False))

        # 模拟发言同样以会议真实开始时刻为基准；未开始时回退会话创建时刻（原行为）
        origin_ms = session.meeting_start_epoch_ms
        if origin_ms is None:
            origin_ms = session.started_epoch_ms
        elapsed_ms = max(0, _now_ms() - origin_ms)
        chunk = TranscriptChunk(
            speaker_label=speaker,
            content=content,
            start_ms=max(0, elapsed_ms - 1800),
            end_ms=elapsed_ms,
            is_final=is_final,
            confidence=0.99,
            source_type='simulated',
        )
        await self._ingest_transcript_chunk(session, chunk, trigger_slow_brain=trigger_slow_brain)

    async def _handle_text_query(
        self,
        session: MeetingSession,
        payload: dict[str, Any],
        *,
        default_asker: str,
    ) -> None:
        quick_action = str(payload.get('quickAction') or '').strip()
        question = str(payload.get('question') or '').strip()
        asker = str(payload.get('asker') or default_asker or '参会人').strip()

        input_type = 'text'
        if quick_action == 'summary_5min':
            input_type = 'quick_summary'
            if not question:
                question = '请用简明口语帮大家总结一下刚才5分钟的核心讨论要点、已达成结论和待确认项'
        elif quick_action == 'check_risks':
            input_type = 'text'
            if not question:
                question = '请结合会前预设规则和刚才的发言，帮大家排查一下目前存在哪些预算、排期或合规风险'

        if not question:
            return

        await self._launch_fast_brain_query(
            session,
            question=question,
            asker=asker,
            input_type=input_type,
        )

    async def _handle_interrupt(self, session: MeetingSession, payload: dict[str, Any]) -> None:
        """
        秒级语音打断急刹车：
        1. 立刻 cancel 正在运行的快对话 LLM/TTS 任务与播报兜底定时器；
        2. 按 `spokenCharIndex`（或 `playedAudioMs` 兜底估算）精确截断 `full_answer`；
        3. 将截断结果与 `[小美说到此处被参会人打断，后续内容未播报]` 写入 Redis `recent_qa`；
        4. 落盘 `mt_qa_log(was_interrupted=1)`；
        5. 广播 `TTS_STOP`、切换至 `FOLLOWUP` 并下发 `INTERRUPTED_ACK` + `AVATAR_STATE(followup)`。
        """
        await self._cancel_followup_timer(session)
        await self._cancel_playback_timers(session)
        self._archive_playback_afterglow(session)

        # 先快照正在播报/刚生成完的轮次，避免 cancel 触发 finally 清空 active_turn
        req_turn_id = str(payload.get('turnId') or '')
        turn = session.active_turn
        if turn is None and session.last_turn is not None:
            if not req_turn_id or session.last_turn.turn_id == req_turn_id:
                turn = session.last_turn

        # 1. 立即取消上游 LLM & TTS 协程
        if session.active_fast_task is not None and not session.active_fast_task.done():
            session.active_fast_task.cancel()
            try:
                await session.active_fast_task
            except (asyncio.CancelledError, Exception):
                pass
        session.active_fast_task = None

        req_turn_id = req_turn_id or (turn.turn_id if turn else '')
        try:
            spoken_char_idx = int(payload.get('spokenCharIndex') or 0)
        except (TypeError, ValueError):
            spoken_char_idx = 0
        try:
            played_audio_ms = int(payload.get('playedAudioMs') or 0)
        except (TypeError, ValueError):
            played_audio_ms = 0

        full_answer = turn.full_answer if turn else ''
        if spoken_char_idx > 0:
            cut_idx = min(len(full_answer), spoken_char_idx)
        elif played_audio_ms > 0:
            estimated = int((played_audio_ms / 1000.0) * 4.5)
            cut_idx = min(len(full_answer), max(1, estimated)) if full_answer else 0
        else:
            cut_idx = 0

        spoken_answer = full_answer[:cut_idx]
        discarded_chars = max(0, len(full_answer) - len(spoken_answer))

        # 2. 写入截断后的记忆到 Redis recent_qa
        if turn is not None:
            truncated_memory = f'{spoken_answer}……[小美说到此处被参会人打断，后续内容未播报]'
            await append_recent_qa(
                session.redis,
                session.meeting_id,
                asker=turn.asker,
                question=turn.question or '（主动提醒播报）',
                assistant_text=truncated_memory,
            )
            # 3. 落盘或更新 mt_qa_log(was_interrupted=1)
            await self._persist_or_update_interrupted_qa(
                session,
                turn=turn,
                spoken_answer=spoken_answer,
                interrupted_char_idx=cut_idx,
                interrupted_audio_ms=played_audio_ms,
            )

        session.active_turn = None
        cfg = await self._load_ai_config(session)

        # 4. 通知所有前端立即停播并切换至 FOLLOWUP
        await self._broadcast(
            session,
            'TTS_STOP',
            {
                'turnId': req_turn_id,
                'reason': str(payload.get('reason') or 'interrupted_barge_in'),
            },
        )
        await self._set_state(
            session,
            'FOLLOWUP',
            emotion='listening',
            reason='interrupted_barge_in',
            turn_id=req_turn_id,
            followup_remain_sec=cfg.followup_window,
            broadcast_avatar=False,
        )
        await self._broadcast(
            session,
            'INTERRUPTED_ACK',
            {
                'turnId': req_turn_id,
                'spokenAnswer': spoken_answer,
                'discardedChars': discarded_chars,
                'state': 'FOLLOWUP',
                'reason': str(payload.get('reason') or 'interrupted_barge_in'),
            },
        )
        await self._broadcast(
            session,
            'AVATAR_STATE',
            {
                'state': 'followup',
                'emotion': 'listening',
                'reason': 'interrupted_barge_in',
                'turnId': req_turn_id,
                'followupRemainSec': cfg.followup_window,
            },
        )
        self._schedule_followup_timer(session, cfg.followup_window)

    async def _server_barge_in(
        self,
        session: MeetingSession,
        *,
        reason: str,
        next_state: str = 'LISTENING',
    ) -> None:
        """
        服务端语义打断：收到明确停播口令、唤醒词新提问或快脑长回答期间的明显非回声新人声时，
        立刻中止上游生成与播报定时器，下发 `TTS_STOP` 通知前端停音，并按需退回安静旁听。
        """
        await self._cancel_followup_timer(session)
        await self._cancel_playback_timers(session)
        started_at = session.playback_started_at
        turn_id = session.playback_turn_id
        self._archive_playback_afterglow(session)

        turn = session.active_turn
        if turn is None and session.last_turn is not None:
            if not turn_id or session.last_turn.turn_id == turn_id:
                turn = session.last_turn

        if session.active_fast_task is not None and not session.active_fast_task.done():
            session.active_fast_task.cancel()
            try:
                await session.active_fast_task
            except (asyncio.CancelledError, Exception):
                pass
        session.active_fast_task = None

        req_turn_id = turn_id or (turn.turn_id if turn else '')
        played_audio_ms = (
            max(0, int((time.perf_counter() - started_at) * 1000)) if started_at > 0 else 0
        )
        full_answer = turn.full_answer if turn else ''
        if full_answer and played_audio_ms > 0:
            estimated = int((played_audio_ms / 1000.0) * 4.5)
            cut_idx = min(len(full_answer), max(1, estimated))
        else:
            cut_idx = 0
        spoken_answer = full_answer[:cut_idx]
        discarded_chars = max(0, len(full_answer) - len(spoken_answer))

        if turn is not None:
            truncated_memory = f'{spoken_answer}……[小美说到此处被参会人打断，后续内容未播报]'
            await append_recent_qa(
                session.redis,
                session.meeting_id,
                asker=turn.asker,
                question=turn.question or '（主动提醒播报）',
                assistant_text=truncated_memory,
            )
            await self._persist_or_update_interrupted_qa(
                session,
                turn=turn,
                spoken_answer=spoken_answer,
                interrupted_char_idx=cut_idx,
                interrupted_audio_ms=played_audio_ms,
            )

        session.active_turn = None
        upper_next = next_state.upper()
        followup_sec = 0
        if upper_next == 'FOLLOWUP':
            cfg = await self._load_ai_config(session)
            followup_sec = cfg.followup_window

        await self._broadcast(
            session,
            'TTS_STOP',
            {
                'turnId': req_turn_id,
                'reason': reason,
            },
        )
        await self._set_state(
            session,
            upper_next,
            emotion='listening' if upper_next == 'FOLLOWUP' else 'neutral',
            reason=reason,
            turn_id=req_turn_id if upper_next == 'FOLLOWUP' else '',
            followup_remain_sec=followup_sec,
            broadcast_avatar=False,
        )
        await self._broadcast(
            session,
            'INTERRUPTED_ACK',
            {
                'turnId': req_turn_id,
                'spokenAnswer': spoken_answer,
                'discardedChars': discarded_chars,
                'state': upper_next,
                'reason': reason,
            },
        )
        await self._broadcast(
            session,
            'AVATAR_STATE',
            {
                'state': upper_next.lower(),
                'emotion': 'listening' if upper_next == 'FOLLOWUP' else 'neutral',
                'reason': reason,
                'turnId': req_turn_id if upper_next == 'FOLLOWUP' else '',
                'followupRemainSec': followup_sec,
            },
        )
        if upper_next == 'FOLLOWUP' and followup_sec > 0:
            self._schedule_followup_timer(session, followup_sec)

    async def _handle_control(
        self,
        session: MeetingSession,
        payload: dict[str, Any],
        *,
        websocket: WebSocket | None = None,
        can_manage: bool = True,
    ) -> None:
        action = str(payload.get('action') or '').strip()
        value = payload.get('value')
        manage_only_actions = {
            'set_interject_mode',
            'set_wake_word',
            'rename_speaker',
            'start_recording',
            'stop_recording',
            'save_recording_segment',
        }
        if action in manage_only_actions and not can_manage:
            if websocket is not None:
                await self._send_ws(
                    websocket,
                    'ERROR',
                    {
                        'code': 'MEETING_ACCESS_DENIED',
                        'message': 'MEETING_ACCESS_DENIED：仅会议发起人、主持人或管理员可执行该管理指令',
                    },
                )
            return

        if action == 'set_interject_mode':
            mode_val = str(value if value is not None else '2').strip()
            if mode_val in {'0', '1', '2'}:
                session.meeting_meta['interject_mode'] = mode_val
                await self._update_meeting_field(session.meeting_id, 'interject_mode', mode_val)
        elif action == 'set_wake_word':
            wake_val = str(value or '').strip()
            if wake_val:
                session.meeting_meta['wake_word'] = wake_val[:32]
                await self._update_meeting_field(session.meeting_id, 'wake_word', wake_val[:32])
        elif action == 'trigger_slow_brain':
            session.queue_inspection(force=True)
        elif action == 'mute_avatar':
            await self._cancel_followup_timer(session)
            await self._cancel_playback_timers(session)
            stopped_turn_id = session.playback_turn_id or (session.active_turn.turn_id if session.active_turn else '')
            self._archive_playback_afterglow(session)
            if session.active_fast_task is not None and not session.active_fast_task.done():
                session.active_fast_task.cancel()
                try:
                    await session.active_fast_task
                except (asyncio.CancelledError, Exception):
                    pass
            session.active_fast_task = None
            session.active_turn = None
            await self._broadcast(
                session,
                'TTS_STOP',
                {'turnId': stopped_turn_id, 'reason': 'muted_by_user'},
            )
            await self._set_state(
                session,
                'LISTENING',
                emotion='neutral',
                reason='muted_by_user',
                turn_id='',
                followup_remain_sec=0,
            )
        elif action == 'tts_playback_ended':
            ended_turn_id = str(payload.get('turnId') or '').strip()
            await self._handle_playback_ended(session, turn_id=ended_turn_id)
        elif action == 'end_followup':
            await self._cancel_followup_timer(session)
            await self._cancel_playback_timers(session)
            self._archive_playback_afterglow(session)
            await self._set_state(
                session,
                'LISTENING',
                emotion='neutral',
                reason='followup_ended',
                turn_id='',
                followup_remain_sec=0,
            )
        elif action == 'rename_speaker':
            old_speaker = str(payload.get('oldSpeaker') or '').strip()[:64]
            new_speaker = str(payload.get('newSpeaker') or '').strip()[:64]
            raw_tid = payload.get('transcriptId')
            transcript_id = int(raw_tid) if raw_tid is not None and str(raw_tid).isdigit() else None
            if new_speaker and (old_speaker or transcript_id):
                await self._rename_speaker(
                    session,
                    old_speaker=old_speaker,
                    new_speaker=new_speaker,
                    transcript_id=transcript_id,
                )
        elif action == 'start_recording':
            await self._ensure_recording_segment_open(session, sample_rate=int(payload.get('sampleRate') or 16000))
        elif action in {'stop_recording', 'save_recording_segment'}:
            custom_title = str(payload.get('title') or '').strip()
            await self._finalize_recording_segment(session, title=custom_title, broadcast=True)
        elif action == 'check_service_health':
            asyncio.create_task(self._probe_and_broadcast_service_status(session))

    # ------------------------------------------------------------------
    # 转写摄取、唤醒词 / 追问窗口检测、双脑调度
    # ------------------------------------------------------------------

    async def _ingest_transcript_chunk(
        self,
        session: MeetingSession,
        chunk: TranscriptChunk,
        *,
        trigger_slow_brain: bool = False,
    ) -> None:
        received_at = time.perf_counter()
        wake_word = str(session.meeting_meta.get('wake_word') or '小美同学')

        # 真实麦克风实时转写：先过回声过滤器与分级语义打断，避免笔记本外放回声自杀或污染会议记录
        if chunk.source_type == 'realtime':
            echo_scripts = session.active_echo_scripts(received_at)
            if session.state == 'SPEAKING':
                decision = evaluate_speaking_transcript(
                    chunk.content,
                    is_final=chunk.is_final,
                    is_proactive=session.playback_is_proactive,
                    wake_word=wake_word,
                    spoken_texts=echo_scripts,
                )
                if decision.action == 'echo':
                    logger.debug(
                        f'过滤播报期回声 meeting={session.meeting_id} score={decision.echo_score:.2f} '
                        f'final={chunk.is_final} text={chunk.content[:30]}'
                    )
                    return
                if decision.action == 'command_stop':
                    logger.info(
                        f'语义口令打断播报 meeting={session.meeting_id} proactive={session.playback_is_proactive} '
                        f'final={chunk.is_final} text={chunk.content[:30]}'
                    )
                    await self._server_barge_in(
                        session,
                        reason='semantic_command_barge_in',
                        next_state='LISTENING',
                    )
                    return
                if decision.action == 'wake_new_query':
                    logger.info(
                        f'唤醒词打断播报并切换新问答 meeting={session.meeting_id} text={chunk.content[:30]}'
                    )
                    await self._server_barge_in(
                        session,
                        reason='wake_word_barge_in',
                        next_state='LISTENING',
                    )
                elif decision.action == 'human_barge_in':
                    logger.info(
                        f'检测到非回声新人声，礼貌停止快脑播报 meeting={session.meeting_id} '
                        f'final={chunk.is_final} text={chunk.content[:30]}'
                    )
                    await self._server_barge_in(
                        session,
                        reason='human_speech_barge_in',
                        next_state='LISTENING',
                    )
            elif echo_scripts:
                # 播完 / 打断后的短余音窗口：拦截延迟返回的小美尾音回声，防止误触发 FOLLOWUP 追问
                is_echo, score = is_echo_transcript(chunk.content, echo_scripts)
                if is_echo:
                    logger.debug(
                        f'过滤播报余音回声 meeting={session.meeting_id} score={score:.2f} '
                        f'final={chunk.is_final} text={chunk.content[:30]}'
                    )
                    return

        await self._touch_last_speech_ts(session)

        resolved_speaker = session.speaker_aliases.get(chunk.speaker_label, chunk.speaker_label)
        chunk.speaker_label = resolved_speaker

        transcript_id = 0
        seq_no = session.seq_no
        broadcast_speaker = chunk.speaker_label
        broadcast_content = chunk.content
        broadcast_start_ms = chunk.start_ms
        broadcast_end_ms = chunk.end_ms
        merged_from_prev_content: str | None = None

        if chunk.is_final:
            prev = session.last_final_transcript
            prev_content = str(prev.get('content') or '') if prev is not None else ''
            # 已句号结束的完整句：带独立语音起点的新定稿不得再被合并回上一条，
            # 保证同人紧邻两句各自持久化并按独立 ID 广播；无独立边界的碎片拼接不受影响
            blocked_by_period = chunk.has_speech_start and prev_content[-1:] in {'。', '.'}
            if (
                chunk.source_type == 'realtime'
                and prev is not None
                and int(prev.get('transcript_id') or 0) > 0
                and not blocked_by_period
                and should_merge_transcript(
                    str(prev.get('speaker_label') or ''),
                    str(prev.get('content') or ''),
                    int(prev.get('start_ms') or 0),
                    int(prev.get('end_ms') or 0),
                    str(prev.get('source_type') or ''),
                    chunk.speaker_label,
                    chunk.content,
                    chunk.start_ms,
                    chunk.end_ms,
                    chunk.source_type,
                    wake_word=wake_word,
                    is_followup=(session.state == 'FOLLOWUP'),
                )
            ):
                merged_from_prev_content = str(prev.get('content') or '')
                merged_content = join_transcript_text(merged_from_prev_content, chunk.content)
                merged_start_ms = int(prev.get('start_ms') or 0)
                merged_end_ms = max(int(prev.get('end_ms') or 0), chunk.end_ms)
                transcript_id = int(prev.get('transcript_id') or 0)
                seq_no = int(prev.get('seq_no') or session.seq_no)
                await self._update_merged_transcript(
                    session.meeting_id,
                    transcript_id,
                    merged_content,
                    merged_end_ms,
                )
                await self._update_recent_turn_redis(
                    session,
                    transcript_id,
                    merged_content,
                    merged_end_ms,
                )
                prev['content'] = merged_content
                prev['end_ms'] = merged_end_ms
                session.last_final_transcript = prev
                broadcast_speaker = str(prev.get('speaker_label') or chunk.speaker_label)
                broadcast_content = merged_content
                broadcast_start_ms = merged_start_ms
                broadcast_end_ms = merged_end_ms
            else:
                session.seq_no += 1
                seq_no = session.seq_no
                transcript_id = await self._persist_transcript(session.meeting_id, seq_no, chunk)
                if session.recording_writer is not None and chunk.source_type == 'realtime':
                    session.recording_live_turns += 1
                await self._push_recent_turn_redis(session, seq_no, transcript_id, chunk)
                if chunk.source_type == 'realtime':
                    session.last_final_transcript = {
                        'transcript_id': transcript_id,
                        'seq_no': seq_no,
                        'speaker_label': chunk.speaker_label,
                        'content': chunk.content,
                        'start_ms': chunk.start_ms,
                        'end_ms': chunk.end_ms,
                        'source_type': chunk.source_type,
                    }
                else:
                    session.last_final_transcript = None
            # 合并片段也可能只有一个关键数字。写入上下文后才允许巡检读取。
            session.queue_inspection(force=trigger_slow_brain, final_at=received_at)
        elif session.slow_first_pending_at is not None:
            # 临时字幕只延长当前批次的停顿等待，不能单独启动模型。
            session.slow_last_speech_at = received_at

        await self._broadcast(
            session,
            'TRANSCRIPT_UPDATE',
            {
                'transcriptId': transcript_id,
                'seqNo': seq_no,
                'speakerLabel': broadcast_speaker,
                'content': broadcast_content,
                'startMs': broadcast_start_ms,
                'endMs': broadcast_end_ms,
                'isFinal': chunk.is_final,
            },
        )

        if not chunk.is_final:
            return

        # 唤醒词检测与追问免唤醒窗口判定（若唤醒词本身被切在前后两段，合并后也应正常唤醒）
        woke, extracted_question = detect_wake_word(chunk.content, wake_word)
        if not woke and merged_from_prev_content is not None and not detect_wake_word(merged_from_prev_content, wake_word)[0]:
            woke, extracted_question = detect_wake_word(broadcast_content, wake_word)
        if woke:
            await self._launch_fast_brain_query(
                session,
                question=extracted_question,
                asker=chunk.speaker_label,
                input_type='voice',
                received_at=received_at,
            )
        elif session.state == 'FOLLOWUP':
            if is_followup_exit(chunk.content):
                await self._cancel_followup_timer(session)
                await self._set_state(
                    session,
                    'LISTENING',
                    emotion='neutral',
                    reason='followup_exit_phrase',
                    turn_id='',
                    followup_remain_sec=0,
                )
            else:
                await self._launch_fast_brain_query(
                    session,
                    question=chunk.content,
                    asker=chunk.speaker_label,
                    input_type='followup',
                    received_at=received_at,
                )

    async def _launch_fast_brain_query(
        self,
        session: MeetingSession,
        *,
        question: str,
        asker: str,
        input_type: str,
        received_at: float | None = None,
    ) -> None:
        started_at = time.perf_counter() if received_at is None else received_at
        await self._cancel_followup_timer(session)
        await self._cancel_alert_reset(session)
        await self._cancel_playback_timers(session)
        self._archive_playback_afterglow(session)

        # 若上一轮仍在执行，先取消之
        if session.active_fast_task is not None and not session.active_fast_task.done():
            session.active_fast_task.cancel()
            try:
                await session.active_fast_task
            except (asyncio.CancelledError, Exception):
                pass

        turn_id = f't_{uuid.uuid4().hex[:10]}'
        active_turn = ActiveTurn(
            turn_id=turn_id,
            question=question,
            asker=asker,
            input_type=input_type,
            start_ts=started_at,
        )
        session.active_turn = active_turn
        session.last_turn = active_turn
        session.playback_turn_id = turn_id
        session.playback_is_proactive = False
        session.playback_script = ''
        session.playback_started_at = time.perf_counter()

        async def _emit_fast(mtype: str, data: dict[str, Any]) -> None:
            if mtype == 'QA_DELTA':
                acc = str(data.get('accumulatedText') or '')
                if acc and session.playback_turn_id == turn_id:
                    session.playback_script = acc
            elif mtype == 'TTS_AUDIO':
                chunk_text = str(data.get('text') or '')
                if chunk_text and session.playback_turn_id == turn_id and chunk_text not in session.playback_script:
                    session.playback_script = f'{session.playback_script}{chunk_text}'
            await self._broadcast(session, mtype, data)

        async def _runner() -> None:
            try:
                # 先给所有参会端一个稳定的轮次，再等待配置、模型和上下文。
                await self._broadcast(
                    session,
                    'QA_STARTED',
                    {
                        'turnId': turn_id,
                        'question': question or session.meeting_meta.get('wake_word') or '小美同学',
                        'askerLabel': asker,
                        'inputType': input_type,
                    },
                )
                cfg = await self._load_ai_config(session)
                session.playback_followup_window = cfg.followup_window
                session.playback_followup_reason = 'awaiting_followup'
                tts_provider = AIProviderFactory.get_tts(cfg)
                async with session.llm_clients.acquire(cfg, role='fast') as llm_provider:
                    await FastBrain.answer_query(
                        meeting_id=session.meeting_id,
                        meeting_meta=session.meeting_meta,
                        active_turn=active_turn,
                        cfg=cfg,
                        llm_provider=llm_provider,
                        tts_provider=tts_provider,
                        redis=session.redis,
                        emit=_emit_fast,
                        set_state=lambda st, **kw: self._set_state(session, st, **kw),
                        persist_qa=lambda t, spoken, interrupted, cidx, ams: self._persist_qa_log(
                            session,
                            turn=t,
                            spoken_answer=spoken,
                            was_interrupted=interrupted,
                            interrupted_char_idx=cidx,
                            interrupted_audio_ms=ams,
                        ),
                        defer_followup=True,
                    )
                if session.playback_turn_id == turn_id and active_turn.full_answer:
                    session.playback_script = active_turn.full_answer
                # 等前端真正播完扬声器音频后再进 FOLLOWUP，服务端按音频时长兜底防卡死
                if active_turn.total_tts_duration_ms > 0 and session.state == 'SPEAKING':
                    self._schedule_playback_fallback_timer(
                        session,
                        turn_id=turn_id,
                        total_duration_ms=active_turn.total_tts_duration_ms,
                        followup_window=cfg.followup_window,
                        followup_reason='awaiting_followup',
                    )
                else:
                    await self._enter_followup_after_playback(
                        session,
                        turn_id=turn_id,
                        followup_window=cfg.followup_window,
                        reason='awaiting_followup',
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception(f'快对话脑执行异常: meeting={session.meeting_id}: {exc}')
                await self._broadcast(
                    session,
                    'ERROR',
                    {'code': 'FAST_BRAIN_ERROR', 'turnId': turn_id, 'message': '小美回答时出现异常，请稍后再试。'},
                )
                await self._set_state(
                    session,
                    'LISTENING',
                    emotion='neutral',
                    reason='error_recovery',
                    turn_id=turn_id,
                    followup_remain_sec=0,
                )
            finally:
                if session.active_turn is active_turn:
                    session.active_turn = None

        session.active_fast_task = asyncio.create_task(_runner())

    def _proactive_voice_slot_free(self, session: MeetingSession, *, since_speech_ts_ms: int | None = None) -> bool:
        """
        主动插话守卫：会话仍在 LISTENING、插话开启、快问答未占用，且没有新讲话。

        :param since_speech_ts_ms: 传入守卫前的最后讲话时间戳，用于识别等待期间的新发言。
        """
        return (
            session.state == 'LISTENING'
            and str(session.meeting_meta.get('interject_mode') or '2') == '2'
            and not (session.active_fast_task is not None and not session.active_fast_task.done())
            and (since_speech_ts_ms is None or session.last_speech_ts_ms <= since_speech_ts_ms)
        )

    async def _launch_proactive_voice(self, session: MeetingSession, insight: dict[str, Any]) -> bool:
        """
        为高危主动观点（notifyType='2'）启动可被打断的语音插话协程。

        最后一次 await 是把卡片升级为语音态的落库（mark_voice_confirmed），落库返回后
        必须再复核一次守卫：期间可能新到快问答或新讲话，此时让路并把卡片降回弹窗态；
        守卫通过后才写语音标记、写冷却锁并广播 INSIGHT_VOICE_CONFIRMED，避免误标。
        """
        cfg = await self._load_ai_config(session)
        # 快问答优先：等待喘气间隙期间可能已有快问答在播，或主持人已关闭插话
        if not self._proactive_voice_slot_free(session):
            return False

        tts_provider = AIProviderFactory.get_tts(cfg)
        turn_id = f't_ins_{uuid.uuid4().hex[:8]}'
        script = str(insight.get('spokenScript') or '').strip()
        if not script:
            return False

        insight_id = int(insight.get('insightId') or 0)
        if not insight_id:
            return False
        # 安排成功前的最后一步落库升级：卡片已被采纳/忽略时不再插话，也不误标
        speech_ts_before_mark = session.last_speech_ts_ms
        if not await SlowBrain.mark_voice_confirmed(session.meeting_id, insight_id):
            return False
        # 落库窗口内快问答可能抢先进场：让路时不覆盖用户轮次，也不写冷却锁与确认广播，
        # 并把刚升级的本卡片降回弹窗态（仅限本会议本卡片且当前仍为语音态）。
        if not self._proactive_voice_slot_free(session, since_speech_ts_ms=speech_ts_before_mark):
            await SlowBrain.restore_voice_pending(session.meeting_id, insight_id)
            return False

        active_turn = ActiveTurn(
            turn_id=turn_id,
            question=f'主动预警：{insight.get("title") or ""}',
            asker='小美后台巡检',
            input_type='voice',
            start_ts=time.perf_counter(),
            is_proactive=True,
            insight_id=insight_id,
        )
        await self._cancel_playback_timers(session)
        session.active_turn = active_turn
        session.last_turn = active_turn
        session.playback_turn_id = turn_id
        session.playback_is_proactive = True
        session.playback_script = script
        session.playback_started_at = time.perf_counter()
        session.playback_followup_window = cfg.followup_window
        session.playback_followup_reason = 'post_proactive_followup'

        async def _runner() -> None:
            try:
                await FastBrain.speak_proactive_script(
                    script=script,
                    active_turn=active_turn,
                    tts_provider=tts_provider,
                    emit=lambda mtype, data: self._broadcast(session, mtype, data),
                    set_state=lambda st, **kw: self._set_state(session, st, **kw),
                    followup_window=cfg.followup_window,
                    defer_followup=True,
                )
                if active_turn.total_tts_duration_ms > 0 and session.state == 'SPEAKING':
                    self._schedule_playback_fallback_timer(
                        session,
                        turn_id=turn_id,
                        total_duration_ms=active_turn.total_tts_duration_ms,
                        followup_window=cfg.followup_window,
                        followup_reason='post_proactive_followup',
                    )
                else:
                    await self._enter_followup_after_playback(
                        session,
                        turn_id=turn_id,
                        followup_window=cfg.followup_window,
                        reason='post_proactive_followup',
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f'主动插话播报异常: {exc}')
                await self._set_state(
                    session,
                    'LISTENING',
                    emotion='neutral',
                    reason='proactive_error',
                    turn_id=turn_id,
                    followup_remain_sec=0,
                )
            finally:
                if session.active_turn is active_turn:
                    session.active_turn = None

        session.active_fast_task = asyncio.create_task(_runner())
        # 冷却锁与确认广播都放在播报任务安排成功之后，避免取消任务导致误标
        if session.redis is not None:
            try:
                await session.redis.set(
                    f'meeting:{session.meeting_id}:cooldown',
                    '1',
                    ex=max(10, int(insight.get('cooldownSeconds') or 0)),
                )
            except Exception as exc:
                logger.debug(f'写入冷却锁异常: {exc}')
        await self._broadcast(session, 'INSIGHT_VOICE_CONFIRMED', {'insightId': insight_id, 'notifyType': '2'})
        return True

    def _schedule_pending_voice(self, session: MeetingSession, candidate: dict[str, Any]) -> None:
        """把待语音确认候选交给后台任务：每场最多一个，较新高危可取代旧候选。"""
        severity = int(candidate.get('severity') or 0)
        old_task = session.pending_voice_task
        if old_task is not None and not old_task.done():
            if severity <= session.pending_voice_severity:
                # 只播最高分：旧候选仍优先，低分新候选直接丢弃
                return
            old_task.cancel()
        session.pending_voice_severity = severity
        session.pending_voice_task = asyncio.create_task(self._pending_voice_runner(session, candidate))

    async def _pending_voice_runner(self, session: MeetingSession, candidate: dict[str, Any]) -> None:
        """后台待播检查：等插话空隙成功后才安排语音并标记，不占用巡检协程。"""
        current = asyncio.current_task()
        try:
            slot_ok = await SlowBrain.wait_voice_slot(
                meeting_id=session.meeting_id,
                meeting_meta=session.meeting_meta,
                candidate=candidate,
                redis=session.redis,
                get_state=lambda: session.state,
                get_last_speech_ts_ms=lambda: session.last_speech_ts_ms,
            )
            if not slot_ok:
                # 未拿到插话空隙：与旧版“确认失败”一致，降级为弹窗举手提醒
                if session.state == 'LISTENING':
                    await self._set_state(
                        session,
                        'ALERT',
                        emotion='alert',
                        reason='proactive_card_alert',
                        turn_id='',
                        followup_remain_sec=0,
                    )
                    self._schedule_alert_reset(session, delay_sec=5.0)
                return
            await self._launch_proactive_voice(session, candidate)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f'待播语音确认异常: meeting={session.meeting_id}: {type(exc).__name__}: {exc}')
        finally:
            if session.pending_voice_task is current:
                session.pending_voice_task = None

    async def _slow_brain_loop(self, session: MeetingSession) -> None:
        """每场会议只有一个巡检协程。推理期间的新发言合并为下一批，避免乱序覆盖摘要。"""
        while session.websockets:
            if session.slow_first_pending_at is None:
                await session.slow_changed.wait()
            session.slow_changed.clear()
            queued_at = session.slow_first_pending_at
            if queued_at is None:
                continue
            delay = session.inspection_delay(time.perf_counter())
            if delay > 0:
                try:
                    await asyncio.wait_for(session.slow_changed.wait(), timeout=delay)
                except TimeoutError:
                    pass
                # 超时后重新核对临时字幕是否延长了等待，新定稿或手动巡检会提前唤醒。
                continue

            session.reset_inspection()
            try:
                await self._run_slow_brain_once(session, queued_at=queued_at)
            except Exception as exc:
                logger.warning(f'慢思考单次巡检异常: meeting={session.meeting_id}: {type(exc).__name__}')

    async def _run_slow_brain_once(self, session: MeetingSession, *, queued_at: float) -> None:
        started_at = time.perf_counter()

        async def emit(msg_type: str, payload: dict[str, Any]) -> None:
            await self._broadcast(session, msg_type, payload)
            if msg_type == 'PROACTIVE_INSIGHT':
                sent_at = time.perf_counter()
                logger.info(
                    f'慢脑卡片 meeting={session.meeting_id} insight={payload.get("insightId")} '
                    f'queue_ms={int((started_at - queued_at) * 1000)} '
                    f'inspect_ms={int((sent_at - started_at) * 1000)} total_ms={int((sent_at - queued_at) * 1000)}'
                )

        cfg = await self._load_ai_config(session)
        async with session.llm_clients.acquire(cfg, role='strong') as strong_llm:
            outcome = await SlowBrain.inspect(
                meeting_id=session.meeting_id,
                meeting_meta=session.meeting_meta,
                cfg=cfg,
                llm_provider=strong_llm,
                redis=session.redis,
                emit=emit,
                get_state=lambda: session.state,
                get_last_speech_ts_ms=lambda: session.last_speech_ts_ms,
                defer_voice=True,
            )
        voice_candidate = outcome.get('voice_candidate')
        insights = outcome.get('insights') or []
        if voice_candidate is not None:
            # 语音等待已移出巡检协程：下轮模型分析或手动巡检可立即开始
            self._schedule_pending_voice(session, voice_candidate)
        elif session.state == 'LISTENING' and any(str(item.get('notifyType')) == '1' for item in insights):
            await self._set_state(
                session,
                'ALERT',
                emotion='alert',
                reason='proactive_card_alert',
                turn_id='',
                followup_remain_sec=0,
            )
            self._schedule_alert_reset(session, delay_sec=5.0)

    # ------------------------------------------------------------------
    # ASR 流式监听管线与在线双轨录音留存
    # ------------------------------------------------------------------

    async def _probe_and_broadcast_service_status(self, session: MeetingSession) -> None:
        """探测云端 ASR / LLM 可达性，并将结果推送给会议室前端以决定是否提示进入离线录音模式。"""
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                health = await AIProviderFactory.check_service_health(db)
        except Exception as exc:
            logger.debug(f'会议 {session.meeting_id} 服务健康探测异常: {exc}')
            return

        session.asr_available = bool(health.get('asrOk', True))
        session.llm_available = bool(health.get('llmOk', True))
        reasons: list[str] = []
        if not session.asr_available and health.get('asrMessage'):
            reasons.append(str(health['asrMessage']))
        if not session.llm_available and health.get('llmMessage'):
            reasons.append(str(health['llmMessage']))
        session.service_status_reason = '；'.join(reasons)

        await self._broadcast(
            session,
            'SERVICE_STATUS',
            {
                'effectiveMode': health.get('effectiveMode', 'mock'),
                'asrAvailable': session.asr_available,
                'llmAvailable': session.llm_available,
                'allAvailable': bool(session.asr_available and session.llm_available),
                'asrMessage': health.get('asrMessage', ''),
                'llmMessage': health.get('llmMessage', ''),
                'reason': session.service_status_reason,
                'recordingOnlyMode': not session.asr_available or not session.llm_available,
            },
        )

    async def _ensure_recording_segment_open(self, session: MeetingSession, sample_rate: int = 16000) -> None:
        async with session.recording_lock:
            if session.recording_writer is not None:
                return
            rel_path, abs_path = allocate_recording_path(session.meeting_id, '.wav')
            wf = wave.open(str(abs_path), 'wb')
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            session.recording_writer = wf
            session.recording_rel_path = rel_path
            session.recording_abs_path = abs_path
            session.recording_pcm_bytes = 0
            session.recording_sample_rate = sample_rate
            session.recording_live_turns = 0

    async def _write_recording_pcm(
        self, session: MeetingSession, pcm_bytes: bytes, *, sample_rate: int = 16000
    ) -> None:
        if not pcm_bytes:
            return
        async with session.recording_lock:
            if session.recording_writer is None:
                rel_path, abs_path = allocate_recording_path(session.meeting_id, '.wav')
                wf = wave.open(str(abs_path), 'wb')
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sample_rate)
                session.recording_writer = wf
                session.recording_rel_path = rel_path
                session.recording_abs_path = abs_path
                session.recording_pcm_bytes = 0
                session.recording_sample_rate = sample_rate
                session.recording_live_turns = 0
            try:
                session.recording_writer.writeframes(pcm_bytes)
                session.recording_pcm_bytes += len(pcm_bytes)
            except Exception as exc:
                logger.warning(f'会议 {session.meeting_id} 写入录音 WAV 帧失败: {exc}')

    async def _finalize_recording_segment(
        self,
        session: MeetingSession,
        *,
        title: str = '',
        broadcast: bool = True,
    ) -> dict[str, Any] | None:
        """将当前在线录制的 WAV 音频封口并落库到 mt_meeting_recording。"""
        async with session.recording_lock:
            writer = session.recording_writer
            rel_path = session.recording_rel_path
            abs_path = session.recording_abs_path
            pcm_bytes = session.recording_pcm_bytes
            sample_rate = session.recording_sample_rate or 16000
            live_turns = session.recording_live_turns

            session.recording_writer = None
            session.recording_rel_path = ''
            session.recording_abs_path = None
            session.recording_pcm_bytes = 0
            session.recording_live_turns = 0

            if writer is None:
                return None
            try:
                writer.close()
            except Exception:
                pass

        if abs_path is None or pcm_bytes < _MIN_RECORDING_PCM_BYTES or not abs_path.is_file():
            if abs_path is not None and abs_path.is_file():
                try:
                    abs_path.unlink()
                except OSError:
                    pass
            return None

        duration_ms = int((pcm_bytes / 2) * 1000 / max(1, sample_rate))
        file_size = abs_path.stat().st_size
        session.recording_segment_no += 1
        now_utc = TimezoneUtil.utc_now()
        beijing_now = TimezoneUtil.to_business_time(now_utc, 'Asia/Shanghai')
        seg_title = title.strip()[:128] if title and title.strip() else (
            f'在线录音 #{session.recording_segment_no} ({beijing_now.strftime("%H:%M:%S")})'
        )
        file_name = f'meeting_{session.meeting_id}_seg{session.recording_segment_no}_{beijing_now.strftime("%H%M%S")}.wav'

        # 若本段录制期间实时 ASR 正常产出了定稿逐字稿，标记 completed；否则标记 pending 供事后一键转写
        transcribe_status = 'completed' if (session.asr_available and live_turns > 0) else 'pending'
        transcribed_at = now_utc if transcribe_status == 'completed' else None

        rec_id = 0
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'INSERT INTO mt_meeting_recording ('
                    'meeting_id, title, source_type, file_name, file_path, file_size, mime_type, '
                    'duration_ms, transcribe_status, transcribe_error, transcript_count, transcribed_at, '
                    'del_flag, create_by, create_time, update_by, update_time'
                    ') VALUES ('
                    ':meeting_id, :title, :source_type, :file_name, :file_path, :file_size, :mime_type, '
                    ':duration_ms, :transcribe_status, :transcribe_error, :transcript_count, :transcribed_at, '
                    ':del_flag, :create_by, :now, :update_by, :now'
                    ')'
                ).bindparams(
                    bindparam('now', type_=DbUtcDateTime()),
                    bindparam('transcribed_at', type_=DbUtcDateTime()),
                )
                res = await db.execute(
                    stmt,
                    {
                        'meeting_id': session.meeting_id,
                        'title': seg_title,
                        'source_type': 'online_recording',
                        'file_name': file_name,
                        'file_path': rel_path,
                        'file_size': file_size,
                        'mime_type': 'audio/wav',
                        'duration_ms': duration_ms,
                        'transcribe_status': transcribe_status,
                        'transcribe_error': '',
                        'transcript_count': live_turns,
                        'transcribed_at': transcribed_at,
                        'del_flag': '0',
                        'create_by': session.recording_operator[:64],
                        'update_by': session.recording_operator[:64],
                        'now': now_utc,
                    },
                )
                await db.commit()
                rec_id = int(res.lastrowid or 0)
        except Exception as exc:
            logger.warning(f'会议 {session.meeting_id} 录音段入库失败: {exc}')
            return None

        rec_count, pending_rec_count = await self._load_recording_counts(session.meeting_id)
        payload = {
            'recordingId': rec_id,
            'meetingId': session.meeting_id,
            'title': seg_title,
            'sourceType': 'online_recording',
            'fileName': file_name,
            'fileSize': file_size,
            'durationMs': duration_ms,
            'transcribeStatus': transcribe_status,
            'transcriptCount': live_turns,
            'recordingCount': rec_count,
            'pendingRecordingCount': pending_rec_count,
        }
        if broadcast and session.websockets:
            await self._broadcast(session, 'RECORDING_SAVED', payload)
        logger.info(
            f'会议 {session.meeting_id} 已保存录音段 #{rec_id} ({seg_title}, {duration_ms}ms, status={transcribe_status})'
        )
        return payload

    @staticmethod
    async def _load_recording_counts(meeting_id: int) -> tuple[int, int]:
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    "SELECT COUNT(*) AS total, "
                    "SUM(CASE WHEN transcribe_status IN ('pending', 'failed', 'transcribing') THEN 1 ELSE 0 END) AS pending "
                    "FROM mt_meeting_recording WHERE meeting_id = :meeting_id AND del_flag = '0'"
                )
                row = (await db.execute(stmt, {'meeting_id': meeting_id})).mappings().first()
                if not row:
                    return 0, 0
                return int(row.get('total') or 0), int(row.get('pending') or 0)
        except Exception:
            return 0, 0

    @staticmethod
    async def _load_known_speakers(meeting_id: int) -> list[Any]:
        """加载听声辨人声纹锚点（优先本场参会人与主持人，并合并全库已建档声纹兜底）。"""
        try:
            import json

            import numpy as np  # noqa: PLC0415
            from sqlalchemy import select  # noqa: PLC0415

            from module_admin.entity.do.user_do import SysUser  # noqa: PLC0415
            from module_ai.speaker_diarizer import (  # noqa: PLC0415
                KnownSpeakerProfile,
                format_known_speaker_label,
            )
            from module_meeting.dao.meeting_dao import MeetingDao  # noqa: PLC0415
            from module_meeting.entity.do.meeting_do import (  # noqa: PLC0415
                MtMeeting,
                MtMeetingAttendee,
                MtWeComUserBind,
            )

            async with DataSourceRegistry.session(log_sql=False) as db:
                attendees = (
                    (
                        await db.execute(
                            select(MtMeetingAttendee).where(MtMeetingAttendee.meeting_id == meeting_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                meeting = (
                    (await db.execute(select(MtMeeting).where(MtMeeting.meeting_id == meeting_id)))
                    .scalars()
                    .first()
                )
                priority_user_ids: list[int] = []
                attendee_name_by_uid: dict[int, str] = {}
                attendee_name_by_wecom: dict[str, str] = {}
                for att in attendees:
                    if att.user_id is not None:
                        uid = int(att.user_id)
                        if uid not in priority_user_ids:
                            priority_user_ids.append(uid)
                        if att.display_name:
                            attendee_name_by_uid[uid] = att.display_name.strip()
                    if att.wecom_userid and att.display_name:
                        attendee_name_by_wecom[att.wecom_userid.strip()] = att.display_name.strip()

                if meeting is not None and meeting.host_user_id is not None:
                    host_uid = int(meeting.host_user_id)
                    if host_uid not in priority_user_ids:
                        priority_user_ids.append(host_uid)

                # 先加载本场参会人/主持人声纹，再合并全库已建档声纹（临时面聊/未点名会议室也能直接认人）
                ordered_vps: list[Any] = []
                seen_uids: set[int] = set()
                if priority_user_ids:
                    for vp in await MeetingDao.get_voiceprints_by_user_ids(db, priority_user_ids):
                        uid = int(vp.user_id)
                        if uid not in seen_uids:
                            seen_uids.add(uid)
                            ordered_vps.append(vp)
                for vp in await MeetingDao.list_all_voiceprints(db, limit=200):
                    uid = int(vp.user_id)
                    if uid not in seen_uids:
                        seen_uids.add(uid)
                        ordered_vps.append(vp)

                if not ordered_vps:
                    return []

                all_uids = [int(vp.user_id) for vp in ordered_vps]
                user_map: dict[int, tuple[str, str]] = {}
                for u in (
                    (await db.execute(select(SysUser).where(SysUser.user_id.in_(all_uids))))
                    .scalars()
                    .all()
                ):
                    user_map[int(u.user_id)] = ((u.nick_name or '').strip(), (u.user_name or '').strip())

                bind_map: dict[int, tuple[str, str]] = {}
                try:
                    for b in (
                        (
                            await db.execute(
                                select(MtWeComUserBind).where(MtWeComUserBind.user_id.in_(all_uids))
                            )
                        )
                        .scalars()
                        .all()
                    ):
                        bind_map[int(b.user_id)] = ((b.wecom_userid or '').strip(), (b.wecom_name or '').strip())
                except Exception:
                    bind_map = {}

                profiles: list[Any] = []
                for vp in ordered_vps:
                    emb = vp.embedding_json
                    if isinstance(emb, str):
                        try:
                            emb = json.loads(emb)
                        except (ValueError, TypeError):
                            continue
                    if not isinstance(emb, list) or not emb:
                        continue
                    uid = int(vp.user_id)
                    nick_name, user_name = user_map.get(uid, ('', ''))
                    bind_userid, bind_name = bind_map.get(uid, ('', ''))
                    wecom_userid = (vp.wecom_userid or bind_userid or '').strip()
                    # 优先选可读的真实姓名，再拼上企微工号（如“张三 (00123)”）
                    candidates = [
                        bind_name,
                        nick_name,
                        (vp.display_name or '').strip(),
                        attendee_name_by_uid.get(uid, ''),
                        attendee_name_by_wecom.get(wecom_userid, '') if wecom_userid else '',
                        user_name,
                    ]
                    best_name = ''
                    for cand in candidates:
                        if cand and cand.lower() != wecom_userid.lower() and not cand.startswith('wecom_'):
                            best_name = cand
                            break
                    if not best_name:
                        best_name = next((c for c in candidates if c), '')
                    label = format_known_speaker_label(
                        display_name=best_name,
                        wecom_userid=wecom_userid,
                        fallback_user_id=uid,
                    )
                    profiles.append(
                        KnownSpeakerProfile(
                            user_id=uid,
                            wecom_userid=wecom_userid,
                            display_name=label,
                            embedding=np.asarray(emb, dtype=np.float32),
                        )
                    )
                if profiles:
                    preview = ', '.join(p.display_name for p in profiles[:10])
                    suffix = f' 等 {len(profiles)} 人' if len(profiles) > 10 else ''
                    logger.info(f'会议 {meeting_id} 已加载声纹锚点 ({len(profiles)}): {preview}{suffix}')
                return profiles
        except Exception as exc:
            logger.warning(f'会议 {meeting_id} 加载声纹锚点失败（已忽略）: {exc}')
            return []

    async def _ensure_asr_pipeline(self, session: MeetingSession, sample_rate: int = 16000) -> None:
        if session.asr_task is not None and not session.asr_task.done():
            return
        cfg = await self._load_ai_config(session)
        known_speakers = await self._load_known_speakers(session.meeting_id)

        async def _on_asr_status(available: bool, reason: str) -> None:
            changed = session.asr_available != available
            session.asr_available = available
            if not available:
                session.service_status_reason = reason
            elif session.llm_available:
                session.service_status_reason = ''
            if changed:
                await self._broadcast(
                    session,
                    'SERVICE_STATUS',
                    {
                        'effectiveMode': cfg.effective_mode,
                        'asrAvailable': session.asr_available,
                        'llmAvailable': session.llm_available,
                        'allAvailable': bool(session.asr_available and session.llm_available),
                        'asrMessage': reason,
                        'reason': session.service_status_reason,
                        'recordingOnlyMode': not session.asr_available or not session.llm_available,
                    },
                )

        asr_provider = AIProviderFactory.get_asr(cfg, on_status_change=_on_asr_status)
        session.audio_queue = asyncio.Queue(maxsize=200)

        # 会议已有真实开始时刻时，以它为 ASR 相对时间基准（晚开麦/重连不漂移，起点 0 合法）；
        # 不支持基准参数的 provider（如 Mock 占位实现）保持原有建流时刻基准。
        asr_origin_ms = session.meeting_start_epoch_ms
        asr_supports_origin = asr_origin_ms is not None and (
            'origin_wall_ms' in inspect.signature(asr_provider.stream_transcribe).parameters
        )

        async def _asr_loop() -> None:
            assert session.audio_queue is not None
            try:
                origin_kwargs: dict[str, Any] = {'origin_wall_ms': asr_origin_ms} if asr_supports_origin else {}
                async for chunk in asr_provider.stream_transcribe(
                    session.audio_queue, sample_rate=sample_rate, known_speakers=known_speakers, **origin_kwargs
                ):
                    if chunk.content:
                        await self._ingest_transcript_chunk(session, chunk, trigger_slow_brain=False)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f'会议 {session.meeting_id} ASR 流异常: {type(exc).__name__}: {exc}')
                await _on_asr_status(False, f'语音识别流异常（{type(exc).__name__}），已持续留存录音')

        session.asr_task = asyncio.create_task(_asr_loop())

    # ------------------------------------------------------------------
    # 状态机与定时器辅助
    # ------------------------------------------------------------------

    async def _set_state(
        self,
        session: MeetingSession,
        new_state: str,
        *,
        emotion: str = 'neutral',
        reason: str = '',
        turn_id: str = '',
        followup_remain_sec: int = 0,
        broadcast_avatar: bool = True,
    ) -> None:
        upper_state = new_state.upper()
        session.state = upper_state
        if session.redis is not None:
            try:
                await session.redis.set(f'meeting:{session.meeting_id}:state', upper_state, ex=_REDIS_STATE_TTL_SECONDS)
            except Exception:
                pass
        if broadcast_avatar:
            await self._broadcast(
                session,
                'AVATAR_STATE',
                {
                    'state': upper_state.lower(),
                    'emotion': emotion,
                    'reason': reason,
                    'turnId': turn_id,
                    'followupRemainSec': followup_remain_sec,
                },
            )

    def _schedule_followup_timer(self, session: MeetingSession, seconds: int) -> None:
        if session.followup_timer_task is not None and not session.followup_timer_task.done():
            session.followup_timer_task.cancel()

        async def _timer() -> None:
            try:
                await asyncio.sleep(max(3, seconds))
                if session.state == 'FOLLOWUP':
                    await self._set_state(
                        session,
                        'LISTENING',
                        emotion='neutral',
                        reason='followup_timeout',
                        turn_id='',
                        followup_remain_sec=0,
                    )
            except asyncio.CancelledError:
                raise

        session.followup_timer_task = asyncio.create_task(_timer())

    async def _cancel_followup_timer(self, session: MeetingSession) -> None:
        if session.followup_timer_task is not None and not session.followup_timer_task.done():
            session.followup_timer_task.cancel()
            try:
                await session.followup_timer_task
            except (asyncio.CancelledError, Exception):
                pass
        session.followup_timer_task = None

    def _schedule_alert_reset(self, session: MeetingSession, delay_sec: float = 5.0) -> None:
        if session.alert_reset_task is not None and not session.alert_reset_task.done():
            session.alert_reset_task.cancel()

        async def _reset() -> None:
            try:
                await asyncio.sleep(delay_sec)
                if session.state == 'ALERT':
                    await self._set_state(
                        session,
                        'LISTENING',
                        emotion='neutral',
                        reason='alert_reset',
                        turn_id='',
                        followup_remain_sec=0,
                    )
            except asyncio.CancelledError:
                raise

        session.alert_reset_task = asyncio.create_task(_reset())

    async def _cancel_alert_reset(self, session: MeetingSession) -> None:
        if session.alert_reset_task is not None and not session.alert_reset_task.done():
            session.alert_reset_task.cancel()
            try:
                await session.alert_reset_task
            except (asyncio.CancelledError, Exception):
                pass
        session.alert_reset_task = None

    def _archive_playback_afterglow(self, session: MeetingSession) -> None:
        """将当前播报台词归档至余音缓冲，供播完或被打断后的 2.5 秒内继续过滤尾音回声。"""
        script = (
            session.playback_script
            or (session.active_turn.full_answer if session.active_turn is not None else '')
        ).strip()
        if script:
            session.last_spoken_script = script
            session.playback_ended_at = time.perf_counter()
        session.playback_turn_id = ''
        session.playback_is_proactive = False
        session.playback_script = ''
        session.playback_started_at = 0.0

    async def _cancel_playback_timers(self, session: MeetingSession) -> None:
        for attr in ('playback_timer_task', 'playback_tail_guard_task'):
            task = getattr(session, attr, None)
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            setattr(session, attr, None)

    async def _enter_followup_after_playback(
        self,
        session: MeetingSession,
        *,
        turn_id: str,
        followup_window: int,
        reason: str,
    ) -> None:
        self._archive_playback_afterglow(session)
        await self._set_state(
            session,
            'FOLLOWUP',
            emotion='friendly',
            reason=reason,
            turn_id=turn_id,
            followup_remain_sec=followup_window,
        )
        self._schedule_followup_timer(session, followup_window)

    def _schedule_playback_fallback_timer(
        self,
        session: MeetingSession,
        *,
        turn_id: str,
        total_duration_ms: int,
        followup_window: int,
        followup_reason: str,
    ) -> None:
        """兜底超时：防止客户端断网、静音或自动化脚本不回发 tts_playback_ended 导致卡在 SPEAKING。"""
        if session.playback_timer_task is not None and not session.playback_timer_task.done():
            session.playback_timer_task.cancel()

        elapsed_sec = (
            max(0.0, time.perf_counter() - session.playback_started_at)
            if session.playback_started_at > 0
            else 0.0
        )
        expected_total_sec = (total_duration_ms / 1000.0) + _PLAYBACK_FALLBACK_BUFFER_SECONDS
        remaining_sec = max(1.5, min(_PLAYBACK_FALLBACK_MAX_SECONDS, expected_total_sec - elapsed_sec))

        async def _fallback() -> None:
            try:
                await asyncio.sleep(remaining_sec)
                if session.state == 'SPEAKING' and session.playback_turn_id == turn_id:
                    logger.debug(
                        f'播报完成回执超时，兜底切入 FOLLOWUP meeting={session.meeting_id} turn={turn_id}'
                    )
                    await self._enter_followup_after_playback(
                        session,
                        turn_id=turn_id,
                        followup_window=followup_window,
                        reason=followup_reason,
                    )
            except asyncio.CancelledError:
                raise

        session.playback_timer_task = asyncio.create_task(_fallback())

    async def _handle_playback_ended(self, session: MeetingSession, *, turn_id: str) -> None:
        """收到前端真实播完回报：取消兜底定时器，经短余音缓冲后平滑转入 FOLLOWUP。"""
        if session.state != 'SPEAKING':
            return
        if turn_id and session.playback_turn_id and turn_id != session.playback_turn_id:
            return
        active_tid = session.playback_turn_id or turn_id
        followup_window = max(3, int(session.playback_followup_window or 10))
        followup_reason = session.playback_followup_reason or 'awaiting_followup'

        if session.playback_timer_task is not None and not session.playback_timer_task.done():
            session.playback_timer_task.cancel()
            try:
                await session.playback_timer_task
            except (asyncio.CancelledError, Exception):
                pass
        session.playback_timer_task = None

        if session.playback_tail_guard_task is not None and not session.playback_tail_guard_task.done():
            return

        # 先记录余音起点，并在 0.8s 房间余音消散期间保持 SPEAKING 拦截尾音
        if session.playback_script:
            session.last_spoken_script = session.playback_script
            session.playback_ended_at = time.perf_counter()

        async def _tail_guard() -> None:
            try:
                await asyncio.sleep(_PLAYBACK_TAIL_GUARD_SECONDS)
                if session.state == 'SPEAKING' and (not active_tid or session.playback_turn_id == active_tid):
                    await self._enter_followup_after_playback(
                        session,
                        turn_id=active_tid,
                        followup_window=followup_window,
                        reason=followup_reason,
                    )
            except asyncio.CancelledError:
                raise
            finally:
                if session.playback_tail_guard_task is asyncio.current_task():
                    session.playback_tail_guard_task = None

        session.playback_tail_guard_task = asyncio.create_task(_tail_guard())

    async def _cancel_session_tasks(self, session: MeetingSession) -> None:
        if session.audio_queue is not None:
            try:
                session.audio_queue.put_nowait(None)
            except Exception:
                pass
        tasks = [
            session.active_fast_task,
            session.slow_loop_task,
            session.pending_voice_task,
            session.followup_timer_task,
            session.alert_reset_task,
            session.playback_timer_task,
            session.playback_tail_guard_task,
            session.asr_task,
        ]
        for task in tasks:
            if task is not None and not task.done():
                task.cancel()
        active_tasks = [t for t in tasks if t is not None]
        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)
        session.active_fast_task = None
        session.slow_loop_task = None
        session.pending_voice_task = None
        session.pending_voice_severity = 0
        session.reset_inspection()
        session.ai_config = None
        session.followup_timer_task = None
        session.alert_reset_task = None
        session.playback_timer_task = None
        session.playback_tail_guard_task = None
        session.asr_task = None
        session.audio_queue = None
        session.active_turn = None
        session.last_final_transcript = None
        session.playback_turn_id = ''
        session.playback_is_proactive = False
        session.playback_script = ''
        session.playback_started_at = 0.0
        session.playback_ended_at = 0.0
        session.last_spoken_script = ''
        # 模型池关闭放在所有字段复位之后，避免关闭期间读到半复位状态
        await session.llm_clients.aclose()

    # ------------------------------------------------------------------
    # WebSocket 发送与广播
    # ------------------------------------------------------------------

    @staticmethod
    async def _send_ws(websocket: WebSocket, msg_type: str, payload: dict[str, Any]) -> None:
        envelope = {
            'type': msg_type,
            'ts': _now_ms(),
            'payload': payload,
        }
        await websocket.send_text(json.dumps(envelope, ensure_ascii=False))

    async def _broadcast(self, session: MeetingSession, msg_type: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(session.websockets):
            try:
                await self._send_ws(ws, msg_type, payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            session.websockets.discard(ws)

    # ------------------------------------------------------------------
    # Redis 与数据库持久化（原生 SQLAlchemy text() 零循环依赖）
    # ------------------------------------------------------------------

    def invalidate_ai_config(self) -> None:
        for session in self._sessions.values():
            session.ai_config = None
            session.config_expires_at = 0.0

    @staticmethod
    async def _load_ai_config(session: MeetingSession) -> AIConfigBundle:
        async with session.config_lock:
            if session.ai_config is not None and time.perf_counter() < session.config_expires_at:
                return session.ai_config
            # 在读库前标记有效期，并发保存配置时清零即可使本次快照失效。
            session.ai_config = None
            session.config_expires_at = time.perf_counter() + _AI_CONFIG_TTL_SECONDS
            try:
                async with DataSourceRegistry.session(log_sql=False) as db:
                    cfg = await AIProviderFactory.load_config(db)
            except Exception as exc:
                logger.warning(f'读取 AI 配置失败，临时使用默认 mock 配置: {type(exc).__name__}')
                return AIConfigBundle()
            session.ai_config = cfg
            return cfg

    async def _load_meeting_meta(self, session: MeetingSession) -> dict[str, Any]:
        async with DataSourceRegistry.session(log_sql=False) as db:
            stmt = text(
                'SELECT meeting_id, title, description, context_rules, status, wake_word, '
                'interject_mode, severity_threshold, cooldown_seconds, feishu_chat_id, '
                'host_user_name, rolling_summary, start_time '
                'FROM mt_meeting WHERE meeting_id = :meeting_id AND del_flag = :del_flag LIMIT 1'
            ).columns(start_time=DbUtcDateTime())
            row = (await db.execute(stmt, {'meeting_id': session.meeting_id, 'del_flag': '0'})).mappings().first()
            if row is None:
                return {}
            meta = dict(row)
            session.meeting_meta = meta
            # DbUtcDateTime 统一把 SQLite 原始字符串/驱动 naive 值还原为 aware UTC，
            # 作为实时发言相对时间基准（自动开会刚写入时同样立即可用）
            session.meeting_start_utc = meta.get('start_time')

            seq_stmt = text('SELECT COALESCE(MAX(seq_no), 0) FROM mt_transcript WHERE meeting_id = :meeting_id')
            max_seq = (await db.execute(seq_stmt, {'meeting_id': session.meeting_id})).scalar_one()
            session.seq_no = max(session.seq_no, int(max_seq or 0))
            return meta

    @staticmethod
    async def _mark_meeting_in_progress(meeting_id: int) -> datetime:
        """把未开始会议流转为进行中，并返回实际生效的 start_time（原为空时即本次写入值）。"""
        now = TimezoneUtil.utc_now()
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    "UPDATE mt_meeting SET status = '1', start_time = COALESCE(start_time, :now), update_time = :now "
                    'WHERE meeting_id = :meeting_id'
                ).bindparams(bindparam('now', type_=DbUtcDateTime()))
                await db.execute(stmt, {'now': now, 'meeting_id': meeting_id})
                await db.commit()
        except Exception as exc:
            logger.warning(f'自动更新会议 {meeting_id} 状态为进行中失败: {exc}')
        return now

    @staticmethod
    async def _update_meeting_field(meeting_id: int, field_name: str, field_value: Any) -> None:
        if field_name not in {'interject_mode', 'wake_word'}:
            return
        now = TimezoneUtil.utc_now()
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    f'UPDATE mt_meeting SET {field_name} = :val, update_time = :now WHERE meeting_id = :meeting_id'
                ).bindparams(bindparam('now', type_=DbUtcDateTime()))
                await db.execute(stmt, {'val': field_value, 'now': now, 'meeting_id': meeting_id})
                await db.commit()
        except Exception as exc:
            logger.warning(f'更新会议 {meeting_id} 字段 {field_name} 失败: {exc}')

    async def _rename_speaker(
        self,
        session: MeetingSession,
        *,
        old_speaker: str,
        new_speaker: str,
        transcript_id: int | None = None,
    ) -> None:
        """支持会议中给说话人改名（全量或单条更正），同步数据库、Redis 缓存与在线客户端。"""
        if transcript_id is None and old_speaker and old_speaker != new_speaker:
            for raw_key, mapped_val in list(session.speaker_aliases.items()):
                if mapped_val == old_speaker:
                    session.speaker_aliases[raw_key] = new_speaker
            session.speaker_aliases[old_speaker] = new_speaker

        last = session.last_final_transcript
        if last is not None:
            if transcript_id is not None:
                if int(last.get('transcript_id') or 0) == transcript_id:
                    last['speaker_label'] = new_speaker
            elif last.get('speaker_label') == old_speaker:
                last['speaker_label'] = new_speaker

        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                if transcript_id is not None:
                    stmt = text(
                        'UPDATE mt_transcript SET speaker_label = :new_speaker '
                        'WHERE meeting_id = :meeting_id AND transcript_id = :transcript_id'
                    )
                    await db.execute(
                        stmt,
                        {
                            'new_speaker': new_speaker,
                            'meeting_id': session.meeting_id,
                            'transcript_id': transcript_id,
                        },
                    )
                else:
                    stmt = text(
                        'UPDATE mt_transcript SET speaker_label = :new_speaker '
                        'WHERE meeting_id = :meeting_id AND speaker_label = :old_speaker'
                    )
                    await db.execute(
                        stmt,
                        {
                            'new_speaker': new_speaker,
                            'meeting_id': session.meeting_id,
                            'old_speaker': old_speaker,
                        },
                    )
                await db.commit()
        except Exception as exc:
            logger.warning(f'更新 mt_transcript 说话人名称失败: {exc}')

        # 同步更新 Redis recent_turns 中的说话人标签
        if session.redis is not None:
            key = f'meeting:{session.meeting_id}:recent_turns'
            try:
                raw_items = await session.redis.lrange(key, 0, -1)
                if raw_items:
                    updated_items: list[str] = []
                    changed = False
                    for raw in raw_items:
                        text_raw = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
                        try:
                            item = json.loads(text_raw)
                            if transcript_id is not None:
                                if int(item.get('transcriptId') or 0) == transcript_id:
                                    item['speakerLabel'] = new_speaker
                                    changed = True
                            elif item.get('speakerLabel') == old_speaker:
                                item['speakerLabel'] = new_speaker
                                changed = True
                            updated_items.append(json.dumps(item, ensure_ascii=False))
                        except Exception:
                            updated_items.append(text_raw)
                    if changed:
                        await session.redis.delete(key)
                        await session.redis.rpush(key, *updated_items)
                        await session.redis.expire(key, _REDIS_STATE_TTL_SECONDS)
            except Exception as exc:
                logger.debug(f'同步 Redis recent_turns 说话人失败: {exc}')

        await self._broadcast(
            session,
            'SPEAKER_RENAMED',
            {
                'oldSpeaker': old_speaker,
                'newSpeaker': new_speaker,
                'transcriptId': transcript_id,
            },
        )

    @staticmethod
    async def _update_merged_transcript(
        meeting_id: int,
        transcript_id: int,
        content: str,
        end_ms: int,
    ) -> None:
        """实时碎句合并时原地更新已有逐字稿正文与结束时间。"""
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'UPDATE mt_transcript SET content = :content, end_ms = :end_ms '
                    'WHERE meeting_id = :meeting_id AND transcript_id = :transcript_id'
                )
                await db.execute(
                    stmt,
                    {
                        'content': content,
                        'end_ms': end_ms,
                        'meeting_id': meeting_id,
                        'transcript_id': transcript_id,
                    },
                )
                await db.commit()
        except Exception as exc:
            logger.warning(f'更新合并后 mt_transcript 失败: {exc}')

    @staticmethod
    async def _update_recent_turn_redis(
        session: MeetingSession,
        transcript_id: int,
        content: str,
        end_ms: int,
    ) -> None:
        """同步更新 Redis recent_turns 中对应合并条目的正文与结束时间。"""
        if session.redis is None or transcript_id <= 0:
            return
        key = f'meeting:{session.meeting_id}:recent_turns'
        try:
            raw_items = await session.redis.lrange(key, 0, -1)
            if not raw_items:
                return
            for idx, raw in enumerate(raw_items):
                text_raw = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
                try:
                    item = json.loads(text_raw)
                except Exception:
                    continue
                if int(item.get('transcriptId') or 0) != transcript_id:
                    continue
                item['content'] = content
                item['endMs'] = end_ms
                await session.redis.lset(key, idx, json.dumps(item, ensure_ascii=False))
                await session.redis.expire(key, _REDIS_STATE_TTL_SECONDS)
                break
        except Exception as exc:
            logger.debug(f'更新 Redis recent_turns 合并条目失败: {exc}')

    @staticmethod
    async def _persist_transcript(meeting_id: int, seq_no: int, chunk: TranscriptChunk) -> int:
        now = TimezoneUtil.utc_now()
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'INSERT INTO mt_transcript ('
                    'meeting_id, seq_no, speaker_label, content, start_ms, end_ms, '
                    'is_final, source_type, confidence, create_time'
                    ') VALUES ('
                    ':meeting_id, :seq_no, :speaker_label, :content, :start_ms, :end_ms, '
                    ':is_final, :source_type, :confidence, :now'
                    ')'
                ).bindparams(bindparam('now', type_=DbUtcDateTime()))
                res = await db.execute(
                    stmt,
                    {
                        'meeting_id': meeting_id,
                        'seq_no': seq_no,
                        'speaker_label': chunk.speaker_label[:64],
                        'content': chunk.content,
                        'start_ms': chunk.start_ms,
                        'end_ms': chunk.end_ms,
                        'is_final': 1 if chunk.is_final else 0,
                        'source_type': chunk.source_type[:16],
                        'confidence': chunk.confidence,
                        'now': now,
                    },
                )
                await db.commit()
                return int(res.lastrowid or 0)
        except Exception as exc:
            logger.warning(f'落盘 mt_transcript 失败: {exc}')
            return 0

    @staticmethod
    async def _persist_qa_log(
        session: MeetingSession,
        *,
        turn: ActiveTurn,
        spoken_answer: str,
        was_interrupted: bool,
        interrupted_char_idx: int | None,
        interrupted_audio_ms: int | None,
    ) -> int:
        now = TimezoneUtil.utc_now()
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'INSERT INTO mt_qa_log ('
                    'meeting_id, turn_id, input_type, asker_label, question, full_answer, spoken_answer, '
                    'was_interrupted, interrupted_char_idx, interrupted_audio_ms, first_token_ms, create_time'
                    ') VALUES ('
                    ':meeting_id, :turn_id, :input_type, :asker_label, :question, :full_answer, :spoken_answer, '
                    ':was_interrupted, :interrupted_char_idx, :interrupted_audio_ms, :first_token_ms, :now'
                    ')'
                ).bindparams(bindparam('now', type_=DbUtcDateTime()))
                res = await db.execute(
                    stmt,
                    {
                        'meeting_id': session.meeting_id,
                        'turn_id': turn.turn_id[:64],
                        'input_type': turn.input_type[:16],
                        'asker_label': turn.asker[:64],
                        'question': turn.question or '（唤醒应答）',
                        'full_answer': turn.full_answer,
                        'spoken_answer': spoken_answer,
                        'was_interrupted': 1 if was_interrupted else 0,
                        'interrupted_char_idx': interrupted_char_idx,
                        'interrupted_audio_ms': interrupted_audio_ms,
                        'first_token_ms': turn.first_token_ms,
                        'now': now,
                    },
                )
                await db.commit()
                qa_id = int(res.lastrowid or 0)
                turn.persisted = True
                session.last_qa_id = qa_id
                return qa_id
        except Exception as exc:
            logger.warning(f'落盘 mt_qa_log 失败: {exc}')
            return 0

    async def _persist_or_update_interrupted_qa(
        self,
        session: MeetingSession,
        *,
        turn: ActiveTurn,
        spoken_answer: str,
        interrupted_char_idx: int,
        interrupted_audio_ms: int,
    ) -> int:
        if not turn.persisted:
            return await self._persist_qa_log(
                session,
                turn=turn,
                spoken_answer=spoken_answer,
                was_interrupted=True,
                interrupted_char_idx=interrupted_char_idx,
                interrupted_audio_ms=interrupted_audio_ms,
            )
        # 若 LLM 已刚落库，则按 turn_id 回补更新打断状态与已播报截断正文
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                stmt = text(
                    'UPDATE mt_qa_log '
                    'SET spoken_answer = :spoken_answer, was_interrupted = 1, '
                    'interrupted_char_idx = :cidx, interrupted_audio_ms = :ams '
                    'WHERE meeting_id = :meeting_id AND turn_id = :turn_id'
                )
                await db.execute(
                    stmt,
                    {
                        'spoken_answer': spoken_answer,
                        'cidx': interrupted_char_idx,
                        'ams': interrupted_audio_ms,
                        'meeting_id': session.meeting_id,
                        'turn_id': turn.turn_id,
                    },
                )
                await db.commit()
        except Exception as exc:
            logger.warning(f'更新 mt_qa_log 打断状态失败: {exc}')
        return session.last_qa_id or 0

    @staticmethod
    async def _touch_last_speech_ts(session: MeetingSession) -> None:
        now_ms = _now_ms()
        session.last_speech_ts_ms = now_ms
        if session.redis is not None:
            try:
                await session.redis.set(
                    f'meeting:{session.meeting_id}:last_speech_ts',
                    str(now_ms),
                    ex=_REDIS_STATE_TTL_SECONDS,
                )
            except Exception:
                pass

    @staticmethod
    async def _push_recent_turn_redis(
        session: MeetingSession,
        seq_no: int,
        transcript_id: int,
        chunk: TranscriptChunk,
    ) -> None:
        if session.redis is None:
            return
        key = f'meeting:{session.meeting_id}:recent_turns'
        item = json.dumps(
            {
                'transcriptId': transcript_id,
                'seqNo': seq_no,
                'speakerLabel': chunk.speaker_label,
                'content': chunk.content,
                'startMs': chunk.start_ms,
                'endMs': chunk.end_ms,
            },
            ensure_ascii=False,
        )
        try:
            await session.redis.rpush(key, item)
            await session.redis.ltrim(key, -_RECENT_TURNS_MAX_ITEMS, -1)
            await session.redis.expire(key, _REDIS_STATE_TTL_SECONDS)
        except Exception as exc:
            logger.debug(f'写入 recent_turns Redis 失败: {exc}')

    @staticmethod
    async def _get_rolling_summary(session: MeetingSession) -> str:
        if session.redis is not None:
            try:
                raw = await session.redis.get(f'meeting:{session.meeting_id}:rolling_summary')
                if raw:
                    return raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw)
            except Exception:
                pass
        return str(session.meeting_meta.get('rolling_summary') or '')


meeting_session_manager = MeetingSessionManager()
