"""上期复盘：同系列未完成待办带出。"""

from datetime import date

import pytest

from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtActionItem, MtMeeting


async def _seed_meeting(session, title: str, series: str) -> MtMeeting:
    meeting = MtMeeting(title=title, series_key=series, status='2')
    session.add(meeting)
    await session.flush()
    return meeting


@pytest.mark.asyncio
async def test_series_carryover_returns_only_unfinished_from_latest(data_session):
    old = await _seed_meeting(data_session, '周会第1次', 'weekly')
    new = await _seed_meeting(data_session, '周会第2次', 'weekly')
    data_session.add_all(
        [
            MtActionItem(meeting_id=old.meeting_id, task_title='未完成A', status='0', due_date=date(2026, 12, 1)),
            MtActionItem(meeting_id=old.meeting_id, task_title='进行中B', status='1'),
            MtActionItem(meeting_id=old.meeting_id, task_title='已完成C', status='2'),
            MtActionItem(meeting_id=old.meeting_id, task_title='已取消D', status='3'),
            MtActionItem(meeting_id=new.meeting_id, task_title='新会待办', status='0'),
        ]
    )
    await data_session.commit()

    rows = await MeetingDao.get_series_pending_actions(data_session, 'weekly', exclude_meeting_id=new.meeting_id)
    titles = {r['task_title'] for r in rows}
    assert titles == {'未完成A', '进行中B'}
    assert all(r['meeting_id'] == old.meeting_id for r in rows)

    # 空系列键返回空
    assert await MeetingDao.get_series_pending_actions(data_session, '', None) == []