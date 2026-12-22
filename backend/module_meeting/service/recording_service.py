"""
会议录音管理、离线音频导入、事后手动重新转写并汇总纪要，以及原始对话导出服务层。
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import DataSourceRegistry
from exceptions.exception import ServiceException
from module_ai.offline_transcriber import (
    ALLOWED_AUDIO_EXTENSIONS,
    OfflineTranscriber,
    allocate_recording_path,
    guess_audio_mime,
    probe_audio_duration_ms,
    resolve_recording_path,
)
from module_ai.providers.base import TranscriptChunk
from module_ai.providers.factory import AIProviderFactory
from module_ai.speaker_diarizer import RealtimeSpeakerDiarizer
from module_ai.transcript_merger import merge_transcript_chunks
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.vo.meeting_vo import RenameTranscriptSpeakerRequestModel, ReprocessRecordingsRequestModel
from module_meeting.service.meeting_access import (
    MeetingActor,
    assert_meeting_manageable,
    assert_meeting_readable,
    assert_meeting_writable,
)
from utils.common_util import CamelCaseUtil
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_MAX_AUDIO_FILE_BYTES = 500 * 1024 * 1024  # 单文件最大 500MB


class RecordingService:
    """会议多段录音留存、离线导入与事后重新转写汇总服务。"""

    _reprocess_tasks: dict[int, asyncio.Task[dict[str, Any]]] = {}
    _reprocess_progress: dict[int, dict[str, Any]] = {}

    @classmethod
    def is_reprocessing(cls, meeting_id: int) -> bool:
        task = cls._reprocess_tasks.get(meeting_id)
        return task is not None and not task.done()

    @classmethod
    def get_reprocess_status(cls, meeting_id: int) -> dict[str, Any]:
        progress = cls._reprocess_progress.get(meeting_id)
        running = cls.is_reprocessing(meeting_id)
        if progress is None:
            return {
                'meetingId': meeting_id,
                'running': running,
                'stage': 'running' if running else 'idle',
                'totalRecordings': 0,
                'completedRecordings': 0,
                'failedRecordings': 0,
                'currentRecordingTitle': '',
                'transcriptCountAdded': 0,
                'minutesGenerated': False,
                'minutesId': None,
                'minutesVersion': None,
                'error': '',
                'message': '',
            }
        return {**progress, 'running': running}

    @classmethod
    async def list_recordings_services(
        cls, query_db: AsyncSession, meeting_id: int, *, actor: MeetingActor | None = None
    ) -> list[dict[str, Any]]:
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        rows = await MeetingDao.get_recordings_by_meeting(query_db, meeting_id)
        return [CamelCaseUtil.transform_result(item) for item in rows]

    @classmethod
    async def _save_upload_file_to_disk(
        cls, meeting_id: int, upload: UploadFile
    ) -> tuple[str, Path, str, str, int, int]:
        raw_name = Path(upload.filename or 'recording.wav').name
        ext = Path(raw_name).suffix.lower()
        if ext not in ALLOWED_AUDIO_EXTENSIONS:
            allowed_str = ' / '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))
            raise ServiceException(message=f'不支持的音频格式（{ext or "无后缀"}），支持：{allowed_str}')

        rel_path, abs_path = allocate_recording_path(meeting_id, ext)
        total_size = 0
        try:
            with abs_path.open('wb') as f:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > _MAX_AUDIO_FILE_BYTES:
                        raise ServiceException(message='单个录音文件不能超过 500MB')
                    f.write(chunk)
        except Exception:
            if abs_path.is_file():
                try:
                    abs_path.unlink()
                except OSError:
                    pass
            raise

        if total_size == 0:
            if abs_path.is_file():
                try:
                    abs_path.unlink()
                except OSError:
                    pass
            raise ServiceException(message=f'上传的音频文件为空：{raw_name}')

        mime_type = (upload.content_type or '').strip()
        if not mime_type or mime_type == 'application/octet-stream':
            mime_type = guess_audio_mime(raw_name)
        duration_ms = await probe_audio_duration_ms(abs_path)
        return rel_path, abs_path, raw_name, mime_type[:64], total_size, duration_ms

    @classmethod
    async def upload_recordings_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        files: list[UploadFile],
        *,
        operator_name: str = '',
        operator_user_id: int | None = None,
        is_admin: bool = False,
        source_type: str = 'offline_import',
    ) -> list[dict[str, Any]]:
        """
        向已有会议上传/追加一段或多段录音文件。

        :param query_db: 异步数据库会话
        :param meeting_id: 会议ID
        :param files: 待上传的音频文件
        :param operator_name: 操作账号
        :param operator_user_id: 操作用户ID（主持人判定用）
        :param is_admin: 是否超级管理员
        :param source_type: 录音来源
        :return: 新增录音段列表
        :raises ServiceException: 会议不存在、无权写入或未选择文件
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        # 与分片上传同一口径：仅创建者、主持人或超级管理员可写
        assert_meeting_writable(
            meeting, operator_name=operator_name, operator_user_id=operator_user_id, is_admin=is_admin
        )
        if not files:
            raise ServiceException(message='请至少选择一个录音文件')

        saved_paths: list[Path] = []
        created_items: list[dict[str, Any]] = []
        try:
            for upload in files:
                rel_path, abs_path, raw_name, mime_type, file_size, duration_ms = (
                    await cls._save_upload_file_to_disk(meeting_id, upload)
                )
                saved_paths.append(abs_path)
                title = Path(raw_name).stem[:128] or '离线导入录音'
                rec = await MeetingDao.add_recording_dao(
                    query_db,
                    {
                        'meeting_id': meeting_id,
                        'title': title,
                        'source_type': source_type,
                        'file_name': raw_name[:255],
                        'file_path': rel_path,
                        'file_size': file_size,
                        'mime_type': mime_type,
                        'duration_ms': duration_ms,
                        'transcribe_status': 'pending',
                        'transcribe_error': '',
                        'transcript_count': 0,
                        'del_flag': '0',
                        'create_by': operator_name[:64],
                        'update_by': operator_name[:64],
                    },
                )
                created_items.append(CamelCaseUtil.transform_result(rec))
            await query_db.commit()
            return created_items
        except Exception as exc:
            await query_db.rollback()
            for p in saved_paths:
                if p.is_file():
                    try:
                        p.unlink()
                    except OSError:
                        pass
            raise exc

    @classmethod
    async def import_recordings_as_meeting_services(
        cls,
        query_db: AsyncSession,
        *,
        files: list[UploadFile],
        title: str = '',
        description: str = '',
        operator_name: str = '',
        host_user_id: int | None = None,
        host_user_name: str = '',
        dept_id: int | None = None,
    ) -> dict[str, Any]:
        """从会议列表离线导入一个或多个音频文件并自动创建一场会议。"""
        if not files:
            raise ServiceException(message='请至少选择一个要导入的录音文件')

        first_stem = Path(files[0].filename or '离线导入会议').stem
        meeting_title = (title or '').strip()[:128] or first_stem[:128] or '离线导入会议'
        now = TimezoneUtil.utc_now()

        try:
            db_meeting = await MeetingDao.add_meeting_dao(
                query_db,
                {
                    'title': meeting_title,
                    'description': (description or f'离线导入 {len(files)} 段录音文件')[:500],
                    'status': '2',  # 离线导入会议直接置为“已结束”，等待手动点击“重新转写并汇总”
                    'wake_word': '小美同学',
                    'interject_mode': '1',
                    'severity_threshold': 8,
                    'cooldown_seconds': 180,
                    'host_user_id': host_user_id,
                    'host_user_name': host_user_name[:64],
                    'dept_id': dept_id,
                    'start_time': now,
                    'end_time': now,
                    'del_flag': '0',
                    'create_by': operator_name[:64],
                    'update_by': operator_name[:64],
                },
            )
            await query_db.commit()
            await query_db.refresh(db_meeting)
        except Exception as exc:
            await query_db.rollback()
            raise exc

        try:
            recordings = await cls.upload_recordings_services(
                query_db,
                db_meeting.meeting_id,
                files,
                operator_name=operator_name,
                operator_user_id=host_user_id,
                source_type='offline_import',
            )
        except Exception:
            # 录音保存失败时自动清理刚创建的空会议，保持数据干净
            await MeetingDao.soft_delete_meetings_dao(query_db, [db_meeting.meeting_id], update_by=operator_name)
            await query_db.commit()
            raise

        meeting_data = CamelCaseUtil.transform_result(db_meeting)
        meeting_data['recordingCount'] = len(recordings)
        meeting_data['pendingRecordingCount'] = len(recordings)
        return {
            'meeting': meeting_data,
            'recordings': recordings,
        }

    @classmethod
    async def get_recording_file_services(
        cls, query_db: AsyncSession, recording_id: int, *, actor: MeetingActor | None = None
    ) -> tuple[Path, str, str]:
        rec = await MeetingDao.get_recording_by_id(query_db, recording_id)
        if not rec:
            raise ServiceException(message='录音记录不存在或已被删除')
        meeting = await MeetingDao.get_meeting_by_id(query_db, rec.meeting_id)
        if not meeting:
            raise ServiceException(message='关联会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        try:
            abs_path = resolve_recording_path(rec.file_path)
        except ValueError as exc:
            raise ServiceException(message=str(exc)) from exc
        if not abs_path.is_file():
            raise ServiceException(message='录音音频文件不存在或已被清理')
        mime_type = rec.mime_type or guess_audio_mime(rec.file_name or abs_path.name)
        return abs_path, rec.file_name or abs_path.name, mime_type

    @classmethod
    async def delete_recording_services(
        cls,
        query_db: AsyncSession,
        recording_id: int,
        *,
        operator_name: str = '',
        actor: MeetingActor | None = None,
    ) -> dict[str, Any]:
        rec = await MeetingDao.get_recording_by_id(query_db, recording_id)
        if not rec:
            raise ServiceException(message='录音记录不存在或已被删除')
        meeting = await MeetingDao.get_meeting_by_id(query_db, rec.meeting_id)
        if not meeting:
            raise ServiceException(message='关联会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='删除会议录音')
        file_path_str = rec.file_path
        meeting_id = rec.meeting_id
        try:
            await MeetingDao.soft_delete_recording_dao(query_db, recording_id, update_by=operator_name)
            await query_db.commit()
        except Exception as exc:
            await query_db.rollback()
            raise exc

        try:
            abs_path = resolve_recording_path(file_path_str)
            if abs_path.is_file():
                abs_path.unlink()
        except Exception:
            pass
        return {'recordingId': recording_id, 'meetingId': meeting_id}

    @classmethod
    async def reprocess_recordings_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        request_model: ReprocessRecordingsRequestModel,
        *,
        operator_name: str = '',
        actor: MeetingActor | None = None,
    ) -> dict[str, Any]:
        """
        手动触发「重新转写并汇总」：
        1. 校验会议与待处理内容存在；
        2. 探测语音（如需转写）和大模型（如需汇总）服务可达性，若云端不可达直接返回清晰提示；
        3. 启动独立后台协程依次转写录音 -> 落盘逐字稿 -> 生成最新纪要和分享卡片。
        """
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='重新转写与汇总录音')

        if cls.is_reprocessing(meeting_id):
            return cls.get_reprocess_status(meeting_id)

        all_recordings = await MeetingDao.get_recordings_by_meeting(query_db, meeting_id)
        target_recordings = cls._select_target_recordings(all_recordings, request_model)
        existing_transcripts = await MeetingDao.get_transcripts_by_meeting(query_db, meeting_id, is_final=True)

        if not target_recordings and not existing_transcripts:
            raise ServiceException(message='当前会议既没有待转写录音，也没有对话原文，请先录音或导入音频文件')

        # 在启动前先探测对应服务是否可达，避免云端断开时静默失败或生成假数据
        health = await AIProviderFactory.check_service_health(query_db)
        if target_recordings and not health.get('asrOk'):
            raise ServiceException(
                message=f'语音识别服务当前不可达，暂无法转写录音：{health.get("asrMessage") or "请检查网络与 AI 配置"}'
            )
        if request_model.regenerate_minutes and not health.get('llmOk'):
            raise ServiceException(
                message=f'大模型服务当前不可达，暂无法汇总纪要：{health.get("llmMessage") or "请检查网络与 AI 配置"}'
            )

        target_ids = [int(r.recording_id) for r in target_recordings]
        cls._reprocess_progress[meeting_id] = {
            'meetingId': meeting_id,
            'running': True,
            'stage': 'transcribing' if target_ids else 'summarizing',
            'totalRecordings': len(target_ids),
            'completedRecordings': 0,
            'failedRecordings': 0,
            'currentRecordingTitle': target_recordings[0].title if target_recordings else '',
            'transcriptCountAdded': 0,
            'minutesGenerated': False,
            'minutesId': None,
            'minutesVersion': None,
            'error': '',
            'message': '已启动后台转写与纪要汇总任务...',
        }

        task = asyncio.create_task(
            cls._run_reprocess_detached(
                meeting_id=meeting_id,
                target_recording_ids=target_ids,
                retranscribe_all=request_model.retranscribe_all,
                regenerate_minutes=request_model.regenerate_minutes,
                operator_name=operator_name,
            )
        )
        cls._reprocess_tasks[meeting_id] = task

        def _cleanup(_t: asyncio.Task[Any]) -> None:
            if cls._reprocess_tasks.get(meeting_id) is _t:
                cls._reprocess_tasks.pop(meeting_id, None)

        task.add_done_callback(_cleanup)

        if request_model.background:
            return cls.get_reprocess_status(meeting_id)
        return await asyncio.shield(task)

    @staticmethod
    def _select_target_recordings(
        all_recordings: list[Any], request_model: ReprocessRecordingsRequestModel
    ) -> list[Any]:
        if request_model.recording_ids:
            id_set = set(request_model.recording_ids)
            return [r for r in all_recordings if int(r.recording_id) in id_set]
        if request_model.retranscribe_all:
            return list(all_recordings)
        return [r for r in all_recordings if str(r.transcribe_status or 'pending') in {'pending', 'failed'}]

    @classmethod
    async def _run_reprocess_detached(
        cls,
        *,
        meeting_id: int,
        target_recording_ids: list[int],
        retranscribe_all: bool,
        regenerate_minutes: bool,
        operator_name: str,
    ) -> dict[str, Any]:
        from module_meeting.service.minutes_service import MinutesService  # noqa: PLC0415

        progress = cls._reprocess_progress[meeting_id]
        try:
            async with DataSourceRegistry.session(log_sql=False) as db:
                if retranscribe_all and target_recording_ids:
                    await MeetingDao.delete_offline_transcripts_dao(db, meeting_id)
                    await db.commit()

                seq_no = await MeetingDao.get_max_transcript_seq_no(db, meeting_id)
                existing_turns = await MeetingDao.get_transcripts_by_meeting(db, meeting_id, is_final=True)
                time_offset_ms = max((int(t.end_ms or 0) for t in existing_turns), default=0)
                if time_offset_ms > 0:
                    time_offset_ms += 1000

                from module_ai.session_manager import MeetingSessionManager  # noqa: PLC0415

                known_speakers = await MeetingSessionManager._load_known_speakers(meeting_id)
                diarizer = RealtimeSpeakerDiarizer(sample_rate=16000, known_speakers=known_speakers)

                for rec_id in target_recording_ids:
                    rec = await MeetingDao.get_recording_by_id(db, rec_id)
                    if rec is None:
                        continue
                    progress['stage'] = 'transcribing'
                    progress['currentRecordingTitle'] = rec.title or rec.file_name
                    progress['message'] = f'正在转写录音「{rec.title or rec.file_name}」...'

                    await MeetingDao.update_recording_dao(
                        db,
                        rec_id,
                        {'transcribe_status': 'transcribing', 'transcribe_error': '', 'update_by': operator_name},
                    )
                    await db.commit()

                    try:
                        abs_path = resolve_recording_path(rec.file_path)
                        chunks = await OfflineTranscriber.transcribe_file(
                            db,
                            abs_path,
                            title=rec.title or rec.file_name,
                            duration_ms=int(rec.duration_ms or 0),
                            diarizer=diarizer,
                            time_offset_ms=time_offset_ms,
                        )
                        rows_to_insert: list[dict[str, Any]] = []
                        now_utc = TimezoneUtil.utc_now()
                        for ch in chunks:
                            if not ch.content.strip():
                                continue
                            seq_no += 1
                            rows_to_insert.append(
                                {
                                    'meeting_id': meeting_id,
                                    'seq_no': seq_no,
                                    'speaker_label': ch.speaker_label[:64],
                                    'content': ch.content.strip(),
                                    'start_ms': ch.start_ms,
                                    'end_ms': ch.end_ms,
                                    'is_final': True,
                                    'source_type': 'offline',
                                    'confidence': ch.confidence,
                                    'create_time': now_utc,
                                }
                            )
                        await MeetingDao.add_transcripts_batch_dao(db, rows_to_insert)
                        await MeetingDao.update_recording_dao(
                            db,
                            rec_id,
                            {
                                'transcribe_status': 'completed',
                                'transcribe_error': '',
                                'transcript_count': len(rows_to_insert),
                                'transcribed_at': now_utc,
                                'update_by': operator_name,
                            },
                        )
                        await db.commit()

                        progress['completedRecordings'] += 1
                        progress['transcriptCountAdded'] += len(rows_to_insert)
                        seg_end = max((r['end_ms'] for r in rows_to_insert), default=time_offset_ms + int(rec.duration_ms or 0))
                        time_offset_ms = max(time_offset_ms + int(rec.duration_ms or 0), seg_end) + 1000
                    except Exception as exc:
                        err_text = str(exc)[:480]
                        logger.warning(f'会议 {meeting_id} 录音 #{rec_id} 转写失败: {err_text}')
                        await MeetingDao.update_recording_dao(
                            db,
                            rec_id,
                            {
                                'transcribe_status': 'failed',
                                'transcribe_error': err_text,
                                'update_by': operator_name,
                            },
                        )
                        await db.commit()
                        progress['failedRecordings'] += 1
                        progress['error'] = err_text

                # 若所有目标录音都失败且没有可用对话原文，直接结束并报错，不生成空/假纪要
                final_turns = await MeetingDao.get_transcripts_by_meeting(db, meeting_id, is_final=True)
                if not final_turns:
                    progress['running'] = False
                    progress['stage'] = 'failed'
                    progress['message'] = progress['error'] or '录音转写未产出有效对话文本，未能生成纪要'
                    return dict(progress)

                if regenerate_minutes:
                    progress['stage'] = 'summarizing'
                    progress['currentRecordingTitle'] = ''
                    progress['message'] = '对话原文已就绪，正在调用大模型汇总会议纪要与分享卡片...'
                    minutes_res = await MinutesService.generate_minutes_services(
                        db,
                        meeting_id,
                        operator_name=operator_name,
                        background_analysis=False,
                        strict_cloud=True,
                    )
                    progress['minutesGenerated'] = True
                    progress['minutesId'] = minutes_res.get('minutesId')
                    progress['minutesVersion'] = minutes_res.get('version')

                progress['running'] = False
                progress['stage'] = 'completed'
                if progress['failedRecordings'] > 0:
                    progress['message'] = (
                        f'已完成 {progress["completedRecordings"]}/{progress["totalRecordings"]} 段录音转写'
                        f'（{progress["failedRecordings"]} 段失败），并已重新汇总纪要'
                    )
                else:
                    progress['message'] = '全部录音转写与会议纪要汇总已完成'
                return dict(progress)
        except Exception as exc:
            err_msg = str(exc)[:480]
            logger.warning(f'会议 {meeting_id} 重新转写汇总任务异常: {err_msg}')
            progress['running'] = False
            progress['stage'] = 'failed'
            progress['error'] = err_msg
            progress['message'] = f'处理中断：{err_msg}'
            return dict(progress)

    @classmethod
    async def export_transcripts_text_services(
        cls, query_db: AsyncSession, meeting_id: int, *, actor: MeetingActor | None = None
    ) -> tuple[str, bytes]:
        """导出完整原始对话转写原文（纯文本 .txt）。"""
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        await assert_meeting_readable(query_db, meeting, actor)
        transcripts = await MeetingDao.get_transcripts_by_meeting(query_db, meeting_id, is_final=True)
        merged_transcripts = merge_transcript_chunks(
            [
                TranscriptChunk(
                    speaker_label=str(item.speaker_label or ''),
                    content=str(item.content or ''),
                    start_ms=int(item.start_ms or 0),
                    end_ms=int(item.end_ms or 0),
                    is_final=True,
                    source_type='export',
                )
                for item in transcripts
            ],
            wake_word=str(meeting.wake_word or ''),
        )

        lines: list[str] = [
            f'会议主题：{meeting.title}',
            f'对话原文条数：{len(merged_transcripts)} 条',
            '=' * 56,
            '',
        ]
        if not merged_transcripts:
            lines.append('（暂无原始对话转写记录）')
        else:
            for item in merged_transcripts:
                total_sec = max(0, int(item.start_ms or 0) // 1000)
                hh, rem = divmod(total_sec, 3600)
                mm, ss = divmod(rem, 60)
                ts_label = f'{hh:02d}:{mm:02d}:{ss:02d}' if hh > 0 else f'{mm:02d}:{ss:02d}'
                lines.append(f'[{ts_label}] {item.speaker_label}：{item.content}')

        safe_title = re.sub(r'[\\/:*?"<>|\r\n]+', '_', meeting.title).strip('_') or f'meeting_{meeting_id}'
        filename = f'{safe_title}_对话原文.txt'
        return filename, '\n'.join(lines).encode('utf-8')

    @classmethod
    async def rename_transcript_speaker_services(
        cls,
        query_db: AsyncSession,
        meeting_id: int,
        payload: RenameTranscriptSpeakerRequestModel,
        *,
        actor: MeetingActor | None = None,
    ) -> dict[str, Any]:
        """在原文详情界面重命名说话人并落库。"""
        meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
        if not meeting:
            raise ServiceException(message='会议不存在或已被删除')
        assert_meeting_manageable(meeting, actor, action_label='重命名说话人')
        new_name = payload.new_speaker.strip()
        old_name = payload.old_speaker.strip()
        if not new_name:
            raise ServiceException(message='新说话人名称不能为空')
        if payload.transcript_id is None and not old_name:
            raise ServiceException(message='请指定原说话人名称或目标逐字稿ID')

        try:
            updated = await MeetingDao.rename_transcript_speaker_dao(
                query_db,
                meeting_id,
                new_speaker=new_name,
                old_speaker=old_name,
                transcript_id=payload.transcript_id,
            )
            await query_db.commit()
        except Exception as exc:
            await query_db.rollback()
            raise exc
        return {
            'meetingId': meeting_id,
            'oldSpeaker': old_name,
            'newSpeaker': new_name,
            'transcriptId': payload.transcript_id,
            'updatedCount': updated,
        }
