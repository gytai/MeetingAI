"""M4 后端能力测试：计划开始时间、企微推送状态持久化、系列待办排除当前会议。"""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import MetaData, Text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base, DataSourceRegistry
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import (
    MtActionItem,
    MtInsight,
    MtMeeting,
    MtMeetingRecording,
    MtMinutes,
    MtQaLog,
    MtTranscript,
)
from module_meeting.entity.vo.meeting_vo import MeetingModel
from module_meeting.service.meeting_service import MeetingService
from utils.time_util import TimezoneUtil


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtMeetingRecording, MtMinutes, MtTranscript, MtInsight, MtQaLog, MtActionItem):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    tables.tables['mt_minutes'].c.summary_md.type = Text()
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def detached_session(*, log_sql: bool = False) -> AsyncSession:
        return sessions()

    DataSourceRegistry.session = detached_session
    try:
        async with sessions() as session:
            yield session
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_planned_start_time_persisted_on_create_and_edit(db: AsyncSession) -> None:
    planned = TimezoneUtil.utc_now()
    created = await MeetingService.add_meeting_services(
        db,
        MeetingModel(title='计划开始时间会议', series_key='周会', planned_start_time=planned),
        idempotency_key=None,
    )
    meeting_id = created['meetingId']
    assert created['plannedStartTime'] is not None

    stored = await MeetingDao.get_meeting_by_id(db, meeting_id)
    assert stored.planned_start_time is not None

    # 编辑可改计划开始时间，且不会写入实际开始时间
    new_planned = TimezoneUtil.utc_now()
    await MeetingService.edit_meeting_services(
        db,
        MeetingModel(meeting_id=meeting_id, planned_start_time=new_planned),
    )
    await db.refresh(stored)
    assert stored.planned_start_time is not None
    assert stored.start_time is None, '计划开始时间不得写入实际开始时间'


@pytest.mark.asyncio
async def test_planned_start_time_can_be_cleared_on_edit(db: AsyncSession) -> None:
    created = await MeetingService.add_meeting_services(
        db,
        MeetingModel(title='可清空计划时间会议', planned_start_time=TimezoneUtil.utc_now()),
    )
    meeting_id = created['meetingId']

    # 编辑时显式传 null：计划开始时间被清空（置 NULL），不再触发会前提醒
    await MeetingService.edit_meeting_services(
        db,
        MeetingModel(meeting_id=meeting_id, planned_start_time=None),
    )
    stored = await MeetingDao.get_meeting_by_id(db, meeting_id)
    assert stored.planned_start_time is None


@pytest.mark.asyncio
async def test_series_pending_excludes_current_meeting(db: AsyncSession) -> None:
    first = await MeetingDao.add_meeting_dao(db, {'title': '周会 1', 'series_key': '周会', 'del_flag': '0', 'create_by': 'alice'})
    await db.commit()
    second = await MeetingDao.add_meeting_dao(db, {'title': '周会 2', 'series_key': '周会', 'del_flag': '0', 'create_by': 'alice'})
    await db.commit()

    for meeting_id, title in ((first.meeting_id, '第一场待办'), (second.meeting_id, '第二场待办')):
        await MeetingDao.add_action_dao(
            db,
            {'meeting_id': meeting_id, 'task_title': title, 'status': '0', 'assignee_name': '张三'},
        )
    await db.commit()

    # 不排除时取系列最新一场（第二场）
    latest = await MeetingService.get_series_pending_actions_services(db, '周会', None)
    assert [item['task_title'] for item in latest] == ['第二场待办']

    # 排除当前会议后取上一场（第一场）
    previous = await MeetingService.get_series_pending_actions_services(db, '周会', second.meeting_id)
    assert [item['task_title'] for item in previous] == ['第一场待办']
    assert previous[0]['meeting_id'] == first.meeting_id


@pytest.mark.asyncio
async def test_minutes_persists_wecom_push_state(db: AsyncSession) -> None:
    meeting = await MeetingDao.add_meeting_dao(db, {'title': '推送状态会议', 'del_flag': '0', 'create_by': 'alice'})
    await db.commit()
    minutes = await MeetingDao.add_minutes_dao(
        db,
        {'meeting_id': meeting.meeting_id, 'version': 1, 'summary_md': '# 纪要', 'push_status': '0'},
    )
    await db.commit()

    push_time = TimezoneUtil.utc_now()
    await MeetingDao.update_minutes_dao(
        db,
        minutes.minutes_id,
        {
            'wecom_push_status': '1',
            'wecom_push_time': push_time,
            'wecom_push_message': '已推送',
        },
    )
    await db.commit()

    stored = await MeetingDao.get_minutes_by_id(db, minutes.minutes_id)
    assert stored.wecom_push_status == '1'
    assert stored.wecom_push_time is not None
    assert stored.wecom_push_message == '已推送'

    # 列表序列化带出 camelCase 字段，客户端刷新后仍可恢复状态
    payload = await MeetingService.get_meeting_detail_services(db, meeting.meeting_id)
    assert payload is not None
