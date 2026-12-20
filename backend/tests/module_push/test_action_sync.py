"""飞书待办状态回写对账：幂等与失败重试。"""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from module_meeting.entity.do.meeting_do import MtActionItem, MtMeeting
from module_meeting.jobs import run_sync_feishu_action_status


async def _seed_action(session, *, guid: str, status: str = '0') -> MtActionItem:
    meeting = MtMeeting(title='测试会议', status='2')
    session.add(meeting)
    await session.flush()
    action = MtActionItem(
        meeting_id=meeting.meeting_id,
        task_title='跟进事项',
        feishu_task_guid=guid,
        status=status,
        due_date=date(2026, 12, 1),
    )
    session.add(action)
    await session.commit()
    return action


@pytest.mark.asyncio
async def test_sync_writes_back_only_on_change(data_session):
    action = await _seed_action(data_session, guid='task_guid_1', status='0')

    with patch(
        'module_feishu.feishu_service.FeishuService.fetch_task_status',
        new=AsyncMock(return_value='2'),
    ) as fetch:
        res1 = await run_sync_feishu_action_status(data_session)
    assert res1 == {'checked': 1, 'updated': 1, 'failed': 0}
    await data_session.refresh(action)
    assert action.status == '2'
    assert action.update_by == 'system:feishu-sync'

    # 已完成待办不再进入对账轮询
    res2 = await run_sync_feishu_action_status(data_session)
    assert res2 == {'checked': 0, 'updated': 0, 'failed': 0}
    assert fetch.await_count == 1

    # 幂等：远端状态与本地一致时不再更新
    action.status = '0'
    await data_session.commit()
    with patch(
        'module_feishu.feishu_service.FeishuService.fetch_task_status',
        new=AsyncMock(return_value='0'),
    ) as fetch2:
        res3 = await run_sync_feishu_action_status(data_session)
    assert res3 == {'checked': 1, 'updated': 0, 'failed': 0}
    assert fetch2.await_count == 1
    await data_session.refresh(action)
    assert action.status == '0'


@pytest.mark.asyncio
async def test_sync_failure_keeps_status_and_logs(data_session):
    action = await _seed_action(data_session, guid='task_guid_2', status='0')

    with patch(
        'module_feishu.feishu_service.FeishuService.fetch_task_status',
        new=AsyncMock(side_effect=RuntimeError('网络抖动')),
    ):
        res = await run_sync_feishu_action_status(data_session)
    assert res == {'checked': 0, 'updated': 0, 'failed': 1}
    await data_session.refresh(action)
    assert action.status == '0'


@pytest.mark.asyncio
async def test_sync_skips_mock_mode_and_finished(data_session):
    await _seed_action(data_session, guid='task_guid_3', status='2')
    await _seed_action(data_session, guid='', status='0')

    with patch(
        'module_feishu.feishu_service.FeishuService.fetch_task_status',
        new=AsyncMock(return_value='1'),
    ) as fetch:
        res = await run_sync_feishu_action_status(data_session)
    # 仅 guid 非空且未完成的进入对账；这里 status='2' 与 guid='' 均被过滤
    assert res['checked'] == 0
    assert fetch.await_count == 0