"""
会议写入归属校验（分片上传与整文件上传共用同一口径）。

仅会议创建者或主持人可向该会议写入录音，越权返回 MEETING_ACCESS_DENIED。
单独成模块，避免 recording_service 与 upload_service 相互导入。
"""

from typing import Any

from exceptions.exception import ServiceException


def assert_meeting_writable(meeting: Any, *, operator_name: str, operator_user_id: int | None) -> None:
    """
    校验当前账号是否可向该会议写入录音：仅创建者或主持人可写。

    :param meeting: 会议实体
    :param operator_name: 当前账号
    :param operator_user_id: 当前用户ID（用于主持人判定）
    :raises ServiceException: 无权写入该会议
    """
    if (meeting.create_by or '') == (operator_name or ''):
        return
    if operator_user_id is not None and meeting.host_user_id == operator_user_id:
        return
    raise ServiceException(message='MEETING_ACCESS_DENIED：无权向该会议上传录音')
