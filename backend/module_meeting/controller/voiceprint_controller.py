"""员工声纹建档与听声辨人接口。

- GET  /meeting/voiceprint/me        查询当前用户声纹状态
- POST /meeting/voiceprint/enroll    上传音频建档（EMA 增量合并）
- DELETE /meeting/voiceprint/me      删除个人声纹
- POST /meeting/{meetingId}/speakers/bind  逐字稿说话人批量绑定真实姓名

本文件位于 module_meeting/controller/ 下，会被路由自动注册机制扫描到。
"""

import asyncio
from typing import Annotated, Any

from fastapi import Body, File, Path, Request, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from common.annotation.log_annotation import Log
from common.aspect.db_session import DBSessionDependency
from common.aspect.interface_auth import UserInterfaceAuthDependency
from common.aspect.pre_auth import CurrentUserDependency, PreAuthDependency
from common.enums import BusinessType
from common.router import APIRouterPro
from common.vo import DataResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.service.meeting_service import MeetingService
from utils.log_util import logger
from utils.response_util import ResponseUtil

voiceprint_controller = APIRouterPro(
    prefix='/meeting/voiceprint',
    order_num=26,
    tags=['智能会议-声纹建档'],
    dependencies=[PreAuthDependency()],
)

# 说话人绑定接口使用 /meeting 前缀（独立 router）
speaker_bind_controller = APIRouterPro(
    prefix='/meeting',
    order_num=27,
    tags=['智能会议-听声辨人'],
    dependencies=[PreAuthDependency()],
)


def _decode_audio_to_pcm16(data: bytes) -> bytes:
    """尽力把上传音频解码为 16kHz 单声道 PCM16；无 ffmpeg 时按裸 PCM 处理。"""
    if not data:
        return b''
    # WAV: 尝试用 wave 读取并转单声道 16kHz
    import io
    import wave

    try:
        with wave.open(io.BytesIO(data), 'rb') as wf:
            frames = wf.readframes(wf.getnframes())
            import numpy as np

            samples = np.frombuffer(frames, dtype='<i2').astype(np.float32)
            if wf.getnchannels() > 1:
                samples = samples.reshape(-1, wf.getnchannels()).mean(axis=1)
            src_rate = wf.getframerate()
            if src_rate != 16000:
                # 线性重采样（建档场景够用）
                n_target = int(len(samples) * 16000 / src_rate)
                idx = (np.arange(n_target) * src_rate / 16000).astype(int)
                idx = idx[idx < len(samples)]
                samples = samples[idx]
            return samples.astype('<i2').tobytes()
    except Exception:
        pass
    # WebM/PCM 等：尝试 ffmpeg 解码为 16k 单声道
    import subprocess
    import tempfile

    try:
        with tempfile.NamedTemporaryFile(suffix='.audio') as tmp:
            tmp.write(data)
            tmp.flush()
            out = subprocess.run(
                [
                    'ffmpeg', '-y', '-i', tmp.name, '-ar', '16000', '-ac', '1',
                    '-f', 's16le', '-',
                ],
                capture_output=True,
                timeout=20,
                check=True,
            )
            return out.stdout
    except Exception as exc:
        logger.debug(f'音频解码失败，按裸 PCM 处理: {exc}')
        return data


async def _resolve_voiceprint_identity(
    query_db: AsyncSession,
    current_user: CurrentUserModel,
    row: Any | None = None,
) -> tuple[str, str]:
    """解析当前用户最新的真实姓名与企微 userid（优先绑定信息与声纹档案，再回退系统用户）。"""
    user_id = int(current_user.user.user_id)
    bind = await MeetingDao.get_bind_by_user_id(query_db, user_id)
    wecom_userid = ''
    real_name = ''
    if bind is not None:
        wecom_userid = (bind.wecom_userid or '').strip()
        candidate = (bind.wecom_name or '').strip()
        if candidate and candidate.lower() != wecom_userid.lower():
            real_name = candidate
    if row is not None:
        if not wecom_userid:
            wecom_userid = (row.wecom_userid or '').strip()
        if not real_name:
            candidate = (row.display_name or '').strip()
            if candidate and candidate.lower() != wecom_userid.lower() and not candidate.startswith('wecom_'):
                real_name = candidate
    if not real_name:
        user = current_user.user
        for candidate in (
            (getattr(user, 'nick_name', '') or '').strip(),
            (getattr(user, 'user_name', '') or '').strip(),
        ):
            if candidate:
                real_name = candidate
                break
    return real_name, wecom_userid


@voiceprint_controller.get(
    '/me',
    summary='查询当前用户声纹状态',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:query')],
)
async def get_my_voiceprint(
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    from module_ai.speaker_diarizer import format_known_speaker_label  # noqa: PLC0415
    from module_meeting.entity.vo.meeting_vo import VoiceprintStatusModel  # noqa: PLC0415

    user_id = int(current_user.user.user_id)
    row = await MeetingDao.get_voiceprint_by_user(query_db, user_id)
    display_name, wecom_userid = await _resolve_voiceprint_identity(query_db, current_user, row)
    speaker_label = format_known_speaker_label(
        display_name, wecom_userid, fallback_user_id=user_id
    )
    if row is None:
        model = VoiceprintStatusModel(
            enrolled=False,
            user_id=user_id,
            wecom_userid=wecom_userid,
            display_name=display_name,
            speaker_label=speaker_label,
        )
        return ResponseUtil.success(data=model.model_dump(by_alias=True))
    emb = row.embedding_json if isinstance(row.embedding_json, list) else []
    model = VoiceprintStatusModel(
        enrolled=True,
        user_id=user_id,
        wecom_userid=wecom_userid or (row.wecom_userid or ''),
        display_name=display_name or (row.display_name or ''),
        speaker_label=speaker_label,
        sample_count=int(row.sample_count or 0),
        engine_version=row.engine_version or '',
        dimension=len(emb),
        updated_at=row.update_time,
    )
    return ResponseUtil.success(data=model.model_dump(by_alias=True))


@voiceprint_controller.post(
    '/enroll',
    summary='上传音频建档/增量合并声纹',
    description='支持 WAV/PCM/WebM 等，解码为 16kHz 单声道后提取声纹向量并 EMA 增量合并',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='声纹建档', business_type=BusinessType.UPDATE, request_log_mode='summary', response_log_mode='summary')
async def enroll_voiceprint(
    request: Request,
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    file: Annotated[UploadFile, File(description='声纹音频文件')],
) -> Response:
    from module_ai.speaker_diarizer import extract_voiceprint_embedding, format_known_speaker_label  # noqa: PLC0415

    user_id = int(current_user.user.user_id)
    raw = await file.read()
    if len(raw) > 15 * 1024 * 1024:
        return ResponseUtil.failure(msg='声纹音频文件过大，请控制在 15MB 以内')
    pcm = await asyncio.to_thread(_decode_audio_to_pcm16, raw)
    if len(pcm) < 1600:
        return ResponseUtil.failure(msg='音频过短，无法提取声纹（至少需要约 0.1 秒有效语音）')
    embedding = await asyncio.to_thread(extract_voiceprint_embedding, pcm, 16000)
    import numpy as np

    vec = [float(v) for v in np.asarray(embedding).tolist()]
    if not vec or all(abs(v) < 1e-8 for v in vec):
        return ResponseUtil.failure(msg='未检测到有效人声，无法建档')

    # 优先采用企微真实姓名，否则回退当前系统用户昵称 / 账号
    display_name, wecom_userid = await _resolve_voiceprint_identity(query_db, current_user)

    row = await MeetingDao.upsert_voiceprint(
        query_db,
        user_id=user_id,
        embedding=vec,
        wecom_userid=wecom_userid,
        display_name=display_name,
        engine_version='campplus-v1',
    )
    await query_db.commit()
    speaker_label = format_known_speaker_label(
        display_name, wecom_userid, fallback_user_id=user_id
    )
    return ResponseUtil.success(
        msg='声纹建档成功',
        data={
            'enrolled': True,
            'sample_count': int(row.sample_count or 1),
            'dimension': len(vec),
            'speaker_label': speaker_label,
            'speakerLabel': speaker_label,
            'display_name': display_name,
            'displayName': display_name,
            'wecom_userid': wecom_userid,
            'wecomUserid': wecom_userid,
        },
    )


@voiceprint_controller.delete(
    '/me',
    summary='删除当前用户声纹',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
async def delete_my_voiceprint(
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
) -> Response:
    user_id = int(current_user.user.user_id)
    deleted = await MeetingDao.delete_voiceprint_by_user(query_db, user_id)
    await query_db.commit()
    return ResponseUtil.success(msg='声纹已删除', data={'deleted': deleted})


@speaker_bind_controller.post(
    '/{meeting_id}/speakers/bind',
    summary='逐字稿说话人批量绑定真实姓名',
    description='把会议逐字稿中指定 speakerLabel 批量重命名为真实企微同事姓名（可选反哺声纹档案）',
    response_model=DataResponseModel[dict[str, Any]],
    dependencies=[UserInterfaceAuthDependency('meeting:meeting:edit')],
)
@Log(title='说话人绑定', business_type=BusinessType.UPDATE)
async def bind_meeting_speaker(
    request: Request,
    meeting_id: Annotated[int, Path(description='会议ID')],
    query_db: Annotated[AsyncSession, DBSessionDependency()],
    current_user: Annotated[CurrentUserModel, CurrentUserDependency()],
    payload: dict[str, Any] = Body(...),
) -> Response:
    from exceptions.exception import ServiceException  # noqa: PLC0415
    from module_meeting.service.meeting_access import (  # noqa: PLC0415
        assert_meeting_manageable,
        resolve_meeting_actor,
    )

    meeting = await MeetingDao.get_meeting_by_id(query_db, meeting_id)
    if meeting is None:
        return ResponseUtil.failure(msg='会议不存在或已被删除')
    actor = await resolve_meeting_actor(query_db, current_user)
    try:
        assert_meeting_manageable(meeting, actor, action_label='绑定说话人')
    except ServiceException as exc:
        return ResponseUtil.failure(msg=exc.message)

    speaker_label = str(payload.get('speaker_label') or payload.get('speakerLabel') or '').strip()
    display_name = str(payload.get('display_name') or payload.get('displayName') or '').strip()
    if not speaker_label or not display_name:
        return ResponseUtil.failure(msg='speakerLabel 与 displayName 不能为空')

    updated = await MeetingDao.rename_transcript_speaker_dao(
        query_db, meeting_id, new_speaker=display_name, old_speaker=speaker_label
    )
    await query_db.commit()
    return ResponseUtil.success(
        msg='说话人已绑定',
        data={'speaker_label': speaker_label, 'display_name': display_name, 'updated': updated},
    )
