"""
会议写入归属校验（meeting_access.assert_meeting_writable）单元测试。

覆盖：空账号一律拒绝、创建者匹配要求 create_by 非空、
主持人匹配要求两侧 ID 都非空、正常创建者与主持人放行。
"""

from types import SimpleNamespace

import pytest

from exceptions.exception import ServiceException
from module_meeting.service.meeting_access import assert_meeting_writable


def _meeting(create_by: str = 'alice', host_user_id: int | None = 7) -> SimpleNamespace:
    return SimpleNamespace(create_by=create_by, host_user_id=host_user_id)


# ========================== 放行 ==========================


def test_creator_allowed() -> None:
    assert_meeting_writable(_meeting(create_by='alice'), operator_name='alice', operator_user_id=1)


def test_host_allowed() -> None:
    assert_meeting_writable(_meeting(create_by='alice', host_user_id=42), operator_name='bob', operator_user_id=42)


# ========================== 拒绝 ==========================


@pytest.mark.parametrize('operator_name', ['', '   ', None])
def test_empty_account_denied_even_if_host_matches(operator_name: str | None) -> None:
    """空账号一律拒绝，即使主持人 ID 命中也不放行。"""
    with pytest.raises(ServiceException) as exc:
        assert_meeting_writable(_meeting(create_by='', host_user_id=42), operator_name=operator_name, operator_user_id=42)
    assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)


def test_empty_create_by_not_matched_as_creator() -> None:
    """会议 create_by 为空时不得按创建者放行。"""
    with pytest.raises(ServiceException) as exc:
        assert_meeting_writable(_meeting(create_by='', host_user_id=None), operator_name='alice', operator_user_id=1)
    assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)


def test_none_host_ids_never_match() -> None:
    """operator_user_id 或 host_user_id 为 None 时不得相等放行。"""
    with pytest.raises(ServiceException):
        assert_meeting_writable(_meeting(create_by='alice', host_user_id=None), operator_name='bob', operator_user_id=None)
    with pytest.raises(ServiceException):
        assert_meeting_writable(_meeting(create_by='alice', host_user_id=7), operator_name='bob', operator_user_id=None)


def test_other_user_denied() -> None:
    with pytest.raises(ServiceException) as exc:
        assert_meeting_writable(_meeting(create_by='alice', host_user_id=7), operator_name='bob', operator_user_id=9)
    assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)


def test_creator_name_is_trimmed() -> None:
    """账号两侧空白差异不影响创建者匹配。"""
    assert_meeting_writable(_meeting(create_by=' alice '), operator_name=' alice ', operator_user_id=1)
