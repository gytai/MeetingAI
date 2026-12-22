import io
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Body, File, Form, Path as ApiPath, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel
from exceptions.exception import ServiceException
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.vo.meeting_vo import (
    MeetingRecordingModel,
    RenameTranscriptSpeakerRequestModel,
    ReprocessRecordingsRequestModel,
)
from module_meeting.service.meeting_access import (
    assert_meeting_readable,
    is_admin_user,
    resolve_meeting_actor,
)
from module_meeting.service.recording_service import RecordingService
from utils.log_util import logger
from utils.response_util import ResponseUtil

# order_num=22 早于 meeting_controller(25)，防止 /meeting/recordings/* 被 /meeting/{meeting_id} 抢占
recording_controller = APIRouterPro(
    prefix='/meeting',
    order_num=22,
    tags=['智能会议-录音管理与原文导出'],
    dependencies=[PreAuthDependency()],
)


def _iter_file_range(file_path: Path, start: int, length: int, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
    with file_path.open('rb') as f:
        f.seek(start)
        remaining = length
        while remaining > 0:
            data = f.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


@recording_controller.post(
    '/recordings/import',
    summary='离线导入录音并自动创建会议',
    description='从会议列表直接上传一个或多个音频文件，自动新建会议并保存多段录音（待后续手动转写与汇总）',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:add')],
)
@Log(title='离线导入录音建会', business_type=BusinessType.INSERT, request_log_mode='summary', response_log_mode='summary')
async def import_recordings_as_meeting(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    files: Annotated[list[UploadFile], File(description='一个或多个离线录音文件')],
    title: Annotated[str, Form(description='可选：自定义会议主题')] = '',
    description: Annotated[str, Form(description='可选：会议说明')] = '',
) -> Response:
    result = await RecordingService.import_recordings_as_meeting_services(
        query_db,
        files=files,
        title=title,
        description=description,
        operator_name=current_user.user.user_name,
        host_user_id=current_user.user.user_id,
        host_user_name=current_user.user.nick_name or current_user.user.user_name,
        dept_id=current_user.user.dept_id,
    )
    logger.info(
        f'离线导入录音建会成功: meetingId={result["meeting"].get("meetingId")}, count={len(result["recordings"])}'
    )
    return ResponseUtil.success(msg='离线录音导入成功', data=result)


@recording_controller.get(
    '/recordings/{recording_id}/stream',
    summary='在线试听/下载会议录音文件',
    description='支持 HTTP Range 断点拖动播放会议原始录音文件',
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def stream_meeting_recording(
    request: Request,
    recording_id: Annotated[int, ApiPath(description='录音ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> StreamingResponse:
    actor = await resolve_meeting_actor(query_db, current_user)
    abs_path, file_name, mime_type = await RecordingService.get_recording_file_services(
        query_db, recording_id, actor=actor
    )
    file_size = abs_path.stat().st_size
    encoded_name = quote(file_name)
    range_header = request.headers.get('range')

    if range_header and range_header.startswith('bytes='):
        spec = range_header.removeprefix('bytes=').split(',')[0].strip()
        start_str, _, end_str = spec.partition('-')
        start = int(start_str) if start_str.isdigit() else 0
        end = int(end_str) if end_str.isdigit() else file_size - 1
        start = max(0, min(start, max(0, file_size - 1)))
        end = max(start, min(end, max(0, file_size - 1)))
        length = end - start + 1
        headers = {
            'Content-Range': f'bytes {start}-{end}/{file_size}',
            'Accept-Ranges': 'bytes',
            'Content-Length': str(length),
            'Content-Disposition': f"inline; filename=\"recording_{recording_id}{abs_path.suffix}\"; filename*=UTF-8''{encoded_name}",
        }
        return StreamingResponse(
            _iter_file_range(abs_path, start, length),
            status_code=206,
            media_type=mime_type,
            headers=headers,
        )

    headers = {
        'Accept-Ranges': 'bytes',
        'Content-Length': str(file_size),
        'Content-Disposition': f"inline; filename=\"recording_{recording_id}{abs_path.suffix}\"; filename*=UTF-8''{encoded_name}",
    }
    return StreamingResponse(
        _iter_file_range(abs_path, 0, file_size),
        status_code=200,
        media_type=mime_type,
        headers=headers,
    )


@recording_controller.delete(
    '/recordings/{recording_id}',
    summary='删除单段会议录音',
    description='逻辑删除单段录音记录并清理服务端音频文件',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='删除会议录音', business_type=BusinessType.DELETE)
async def delete_meeting_recording(
    request: Request,
    recording_id: Annotated[int, ApiPath(description='录音ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await RecordingService.delete_recording_services(
        query_db, recording_id, operator_name=current_user.user.user_name, actor=actor
    )
    logger.info(f'删除会议录音成功: recordingId={recording_id}')
    return ResponseUtil.success(msg='录音已删除', data=result)


@recording_controller.get(
    '/{meeting_id}/recordings',
    summary='获取会议全部录音段列表',
    description='返回该场会议下的全部在线留存录音与离线导入录音',
    response_model=DataResponseModel[list[MeetingRecordingModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def list_meeting_recordings(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    rows = await RecordingService.list_recordings_services(query_db, meeting_id, actor=actor)
    return ResponseUtil.success(data=rows)


@recording_controller.post(
    '/{meeting_id}/recordings/upload',
    summary='向已有会议追加导入多段离线录音',
    description='支持一次性上传一个或多个音频文件到指定会议下',
    response_model=DataResponseModel[list[MeetingRecordingModel]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='追加导入会议录音', business_type=BusinessType.INSERT, request_log_mode='summary', response_log_mode='summary')
async def upload_meeting_recordings(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    files: Annotated[list[UploadFile], File(description='一个或多个录音音频文件')],
) -> Response:
    created = await RecordingService.upload_recordings_services(
        query_db,
        meeting_id,
        files,
        operator_name=current_user.user.user_name,
        operator_user_id=current_user.user.user_id,
        is_admin=is_admin_user(current_user),
        source_type='offline_import',
    )
    logger.info(f'会议 {meeting_id} 追加导入 {len(created)} 段录音成功')
    return ResponseUtil.success(msg=f'成功导入 {len(created)} 段录音', data=created)


@recording_controller.post(
    '/{meeting_id}/recordings/reprocess',
    summary='手动重新转写录音并重新汇总纪要',
    description='在语音与大模型服务恢复后，手动触发转写待处理录音并重新汇总生成会议纪要与分享卡片',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:minutes:edit')],
)
@Log(title='重新转写并汇总纪要', business_type=BusinessType.OTHER, response_log_mode='summary')
async def reprocess_meeting_recordings(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: Annotated[ReprocessRecordingsRequestModel | None, Body()] = None,
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    req = payload or ReprocessRecordingsRequestModel()
    status = await RecordingService.reprocess_recordings_services(
        query_db,
        meeting_id,
        req,
        operator_name=current_user.user.user_name,
        actor=actor,
    )
    return ResponseUtil.success(msg=status.get('message') or '已启动重新转写并汇总', data=status)


@recording_controller.get(
    '/{meeting_id}/recordings/reprocess-status',
    summary='查询重新转写与汇总任务进度',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_meeting_reprocess_status(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
    if not meeting:
        raise ServiceException(message='会议不存在或已被删除')
    actor = await resolve_meeting_actor(query_db, current_user)
    await assert_meeting_readable(query_db, meeting, actor)
    return ResponseUtil.success(data=RecordingService.get_reprocess_status(meeting_id))


@recording_controller.get(
    '/{meeting_id}/transcripts/export',
    summary='导出原始对话转写原文',
    description='将会议一字不差的原始对话逐字稿导出为 UTF-8 纯文本（.txt）',
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def export_meeting_transcripts(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> StreamingResponse:
    actor = await resolve_meeting_actor(query_db, current_user)
    filename, content_bytes = await RecordingService.export_transcripts_text_services(
        query_db, meeting_id, actor=actor
    )
    encoded_name = quote(filename)
    headers = {
        'Content-Disposition': f"attachment; filename=\"transcripts_{meeting_id}.txt\"; filename*=UTF-8''{encoded_name}",
    }
    return StreamingResponse(
        io.BytesIO(content_bytes),
        media_type='text/plain; charset=utf-8',
        headers=headers,
    )


@recording_controller.patch(
    '/{meeting_id}/transcripts/speaker',
    summary='在原文界面重命名说话人',
    description='批量或单条修改对话原文中的说话人名称并持久化',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='重命名对话说话人', business_type=BusinessType.UPDATE)
async def rename_transcript_speaker(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    payload: RenameTranscriptSpeakerRequestModel,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    actor = await resolve_meeting_actor(query_db, current_user)
    result = await RecordingService.rename_transcript_speaker_services(query_db, meeting_id, payload, actor=actor)
    return ResponseUtil.success(msg='说话人名称已更新', data=result)
