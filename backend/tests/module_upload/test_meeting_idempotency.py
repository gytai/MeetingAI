"""
v0.2 桌面客户端离线建会幂等（M1 补齐）单元测试。

覆盖：同账号同键重试返回同一真实 meetingId、幂等键按账号隔离、
无键建会不受影响、响应丢失后按幂等键反查、绑定会议被删除时明确拒绝、
POST /meeting 与 GET /meeting/idempotency 路由注册。
"""

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from exceptions.exception import ServiceException
from module_meeting.controller.meeting_controller import meeting_controller
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtMeeting, MtMeetingIdempotency
from module_meeting.entity.vo.meeting_vo import MeetingModel
from module_meeting.service.meeting_service import MeetingService


def _meeting_model(title: str = '数据工程部周会', *, create_by: str = 'alice') -> MeetingModel:
    return MeetingModel(title=title, create_by=create_by, update_by=create_by)


# ========================== 路由注册 ==========================


def test_meeting_idempotency_routes_registered() -> None:
    app = FastAPI()
    app.include_router(meeting_controller)
    paths = app.openapi()['paths']
    assert 'post' in paths['/meeting'], 'POST /meeting 必须保留'
    assert '/meeting/idempotency' in paths, '缺少按幂等键反查接口'
    assert 'get' in paths['/meeting/idempotency']


# ========================== 建会幂等 ==========================


@pytest.mark.asyncio
async def test_same_key_retry_returns_same_meeting_id(data_session: AsyncSession) -> None:
    """同账号同键重试（含响应丢失后重试）必须返回同一真实 meetingId，不产生重复会议。"""
    first = await MeetingService.add_meeting_services(
        data_session, _meeting_model(), idempotency_key='local_mtg_001'
    )
    second = await MeetingService.add_meeting_services(
        data_session, _meeting_model(title='重试时标题可能不同'), idempotency_key='local_mtg_001'
    )
    assert second['meetingId'] == first['meetingId']
    rows = await data_session.execute(select(func.count()).select_from(MtMeeting))
    assert rows.scalar_one() == 1, '同键重试不得新建第二条会议'


@pytest.mark.asyncio
async def test_idempotency_key_isolated_per_account(data_session: AsyncSession) -> None:
    """幂等键按账号隔离：bob 用同一个键不会命中 alice 的会议。"""
    alice = await MeetingService.add_meeting_services(
        data_session, _meeting_model(create_by='alice'), idempotency_key='local_mtg_001'
    )
    bob = await MeetingService.add_meeting_services(
        data_session, _meeting_model(create_by='bob'), idempotency_key='local_mtg_001'
    )
    assert bob['meetingId'] != alice['meetingId']
    rows = await data_session.execute(select(func.count()).select_from(MtMeeting))
    assert rows.scalar_one() == 2  # noqa: PLR2004


@pytest.mark.asyncio
async def test_without_key_creates_new_meeting_each_time(data_session: AsyncSession) -> None:
    """不带幂等键时保持原有行为：每次都新建会议。"""
    first = await MeetingService.add_meeting_services(data_session, _meeting_model())
    second = await MeetingService.add_meeting_services(data_session, _meeting_model())
    assert first['meetingId'] != second['meetingId']
    rows = await data_session.execute(select(func.count()).select_from(MtMeetingIdempotency))
    assert rows.scalar_one() == 0, '无键建会不得写入幂等映射'


@pytest.mark.asyncio
async def test_lookup_by_idempotency_key(data_session: AsyncSession) -> None:
    """建会响应丢失后按幂等键反查：命中返回真实会议，未命中返回 None 且不新建会议。"""
    created = await MeetingService.add_meeting_services(
        data_session, _meeting_model(), idempotency_key='local_mtg_002'
    )
    found = await MeetingService.get_meeting_by_idempotency_key_services(
        data_session, idempotency_key='local_mtg_002', operator_name='alice'
    )
    assert found is not None
    assert found['meetingId'] == created['meetingId']

    missing = await MeetingService.get_meeting_by_idempotency_key_services(
        data_session, idempotency_key='local_mtg_404', operator_name='alice'
    )
    assert missing is None
    # 其他账号用同一个键也查不到
    other = await MeetingService.get_meeting_by_idempotency_key_services(
        data_session, idempotency_key='local_mtg_002', operator_name='bob'
    )
    assert other is None
    rows = await data_session.execute(select(func.count()).select_from(MtMeeting))
    assert rows.scalar_one() == 1, '反查不得新建会议'


@pytest.mark.asyncio
async def test_key_bound_to_deleted_meeting_is_rejected(data_session: AsyncSession) -> None:
    """幂等键绑定的会议已被删除时明确拒绝，不复用该键再造重复会议。"""
    created = await MeetingService.add_meeting_services(
        data_session, _meeting_model(), idempotency_key='local_mtg_003'
    )
    await MeetingDao.soft_delete_meetings_dao(data_session, [created['meetingId']], update_by='alice')
    await data_session.commit()

    with pytest.raises(ServiceException) as exc:
        await MeetingService.add_meeting_services(
            data_session, _meeting_model(), idempotency_key='local_mtg_003'
        )
    assert 'IDEMPOTENCY_KEY_BOUND_TO_DELETED_MEETING' in str(exc.value.message)
    rows = await data_session.execute(select(func.count()).select_from(MtMeeting))
    assert rows.scalar_one() == 1, '被拒绝的重试不得新建会议'


@pytest.mark.asyncio
async def test_empty_title_still_rejected(data_session: AsyncSession) -> None:
    """幂等键不改变原有校验：标题为空仍然拒绝。"""
    with pytest.raises(ServiceException) as exc:
        await MeetingService.add_meeting_services(
            data_session, _meeting_model(title='   '), idempotency_key='local_mtg_004'
        )
    assert '会议主题不能为空' in str(exc.value.message)
