"""
v0.2 桌面客户端分片上传五接口（协议 docs/desktop-client-upload-protocol.md 第 1.3/5 节）。

路径统一挂在 /meeting 下；order_num=21 早于 recording_controller(22) 与 meeting_controller(25)，
防止 /meeting/uploads/* 被 /meeting/{meeting_id} 抢占。整文件上传接口保持原样，作为兼容路径。
"""

from typing import Annotated, Any

from fastapi import Body, Header, Request, Response
from fastapi import Path as ApiPath
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.entity.vo.meeting_vo import (
    AbortUploadRequestModel,
    CompleteUploadRequestModel,
    InitUploadRequestModel,
)
from module_meeting.service.meeting_access import is_admin_user
from module_meeting.service.upload_service import ChunkedUploadService
from utils.log_util import logger
from utils.response_util import ResponseUtil

upload_controller = APIRouterPro(
    prefix='/meeting',
    order_num=21,
    tags=['智能会议-桌面客户端分片上传'],
    dependencies=[PreAuthDependency()],
)


@upload_controller.post(
    '/{meeting_id}/uploads/init',
    summary='分片上传初始化（initUpload）',
    description='校验会议权限、扩展名/MIME、单文件 500MB 上限并创建上传会话；X-Idempotency-Key 或文件身份命中活跃会话时复用同一 uploadId',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='分片上传初始化', business_type=BusinessType.INSERT, request_log_mode='summary', response_log_mode='summary')
async def init_meeting_upload(
    request: Request,
    meeting_id: Annotated[int, ApiPath(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: Annotated[InitUploadRequestModel, Body()],
    idempotency_key: Annotated[str | None, Header(alias='X-Idempotency-Key')] = None,
) -> Response:
    result = await ChunkedUploadService.init_upload_services(
        query_db,
        meeting_id,
        payload,
        operator_name=current_user.user.user_name,
        operator_user_id=current_user.user.user_id,
        is_admin=is_admin_user(current_user),
        idempotency_key=idempotency_key,
    )
    logger.info(f'分片上传会话初始化: meetingId={meeting_id}, uploadId={result["uploadId"]}')
    return ResponseUtil.success(msg='上传会话已初始化', data=result)


@upload_controller.put(
    '/uploads/{upload_id}/chunks/{seq}',
    summary='上传单个分片（uploadChunk）',
    description='请求体为 application/octet-stream 分片字节；X-Chunk-SHA256 必填，先校验片长与摘要再落盘；相同摘要重试幂等，不同摘要覆盖旧片；X-Meeting-Id 与会话归属交叉校验',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
async def upload_meeting_chunk(
    request: Request,
    upload_id: Annotated[str, ApiPath(description='上传会话ID')],
    seq: Annotated[int, ApiPath(ge=0, description='分片序号（0 起连续）')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    chunk_sha256: Annotated[str, Header(alias='X-Chunk-SHA256', description='分片内容 SHA-256（小写hex）')],
    meeting_id_header: Annotated[int | None, Header(alias='X-Meeting-Id', description='会议ID（与会话归属交叉校验）')] = None,
) -> Response:
    body = await request.body()
    result = await ChunkedUploadService.upload_chunk_services(
        query_db,
        upload_id,
        seq,
        body,
        chunk_sha256=chunk_sha256,
        operator_name=current_user.user.user_name,
        meeting_id_header=meeting_id_header,
    )
    return ResponseUtil.success(msg='分片已接收', data=result)


@upload_controller.get(
    '/uploads/{upload_id}/chunks',
    summary='查询已收分片清单（queryChunks）',
    description='按 seq 升序返回 receivedChunks（含 size/sha256/receivedAt），客户端只补传缺失或摘要不同的片段',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def query_meeting_upload_chunks(
    request: Request,
    upload_id: Annotated[str, ApiPath(description='上传会话ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    result = await ChunkedUploadService.query_chunks_services(query_db, upload_id, operator_name=current_user.user.user_name)
    return ResponseUtil.success(data=result)


@upload_controller.post(
    '/uploads/{upload_id}/complete',
    summary='完成分片上传（completeUpload）',
    description='校验全部分片后按序合并为单文件并写入录音段（与整文件上传同口径），建立唯一转写触发记录；重复 complete 返回同一 transcriptionJobId',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='分片上传完成', business_type=BusinessType.INSERT, request_log_mode='summary', response_log_mode='summary')
async def complete_meeting_upload(
    request: Request,
    upload_id: Annotated[str, ApiPath(description='上传会话ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: Annotated[CompleteUploadRequestModel, Body()],
) -> Response:
    result = await ChunkedUploadService.complete_upload_services(
        query_db,
        upload_id,
        payload,
        operator_name=current_user.user.user_name,
    )
    logger.info(f'分片上传完成: uploadId={upload_id}, jobId={result.get("transcriptionJobId")}')
    return ResponseUtil.success(msg='上传完成', data=result)


@upload_controller.post(
    '/uploads/{upload_id}/abort',
    summary='中止分片上传（abortUpload）',
    description='校验归属后把会话标为 aborted 并删除未合并分片；重复 abort 幂等成功；已完成会话返回 UPLOAD_ALREADY_COMPLETED',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='分片上传中止', business_type=BusinessType.OTHER, response_log_mode='summary')
async def abort_meeting_upload(
    request: Request,
    upload_id: Annotated[str, ApiPath(description='上传会话ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: Annotated[AbortUploadRequestModel, Body()],
) -> Response:
    result = await ChunkedUploadService.abort_upload_services(
        query_db,
        upload_id,
        payload,
        operator_name=current_user.user.user_name,
    )
    logger.info(f'分片上传中止: uploadId={upload_id}')
    return ResponseUtil.success(msg='上传会话已中止', data=result)
