"""
会议写入归属校验（分片上传与整文件上传共用同一口径）。

仅会议创建者或主持人可向该会议写入录音，越权返回 MEETING_ACCESS_DENIED。
单独成模块，避免 recording_service 与 upload_service 相互导入。

纵深防御：空账号一律拒绝；创建者匹配要求会议 create_by 非空；
主持人匹配要求 operator_user_id 与 meeting.host_user_id 都非空且相等。
"""

from typing import Any

from exceptions.exception import ServiceException

_DENIED = 'MEETING_ACCESS_DENIED：无权向该会议上传录音'


def assert_meeting_writable(meeting: Any, *, operator_name: str, operator_user_id: int | None) -> None:
    """
    校验当前账号是否可向该会议写入录音：仅创建者或主持人可写。

    :param meeting: 会议实体
    :param operator_name: 当前账号（strip 后必须非空）
    :param operator_user_id: 当前用户ID（用于主持人判定，可为 None）
    :raises ServiceException: 账号为空或无权写入该会议
    """
    account = (operator_name or '').strip()
    if not account:
        raise ServiceException(message='MEETING_ACCESS_DENIED：缺少操作账号，拒绝写入')

    creator = str(getattr(meeting, 'create_by', '') or '').strip()
    if creator and creator == account:
        return

    host_user_id = getattr(meeting, 'host_user_id', None)
    if operator_user_id is not None and host_user_id is not None and host_user_id == operator_user_id:
        return

    raise ServiceException(message=_DENIED)
