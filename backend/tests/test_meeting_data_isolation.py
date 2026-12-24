"""
会议与待办数据权限隔离（越权防护）全链路回归测试。

覆盖核心场景：
1. 企微登录的普通用户绝不能看到管理员或其他同事发起的会议与待办（无论 scope 传参为何）；
2. 本人发起（create_by / host_user_id）、参会（user_id / wecom_userid）、被指派待办的会议可见；
3. 普通参会人仅具备只读/协作权（看详情/纪要/逐字稿/录音、反馈观点、更新指派给自己的待办状态），
   无权执行管理写操作（编辑/删除/批量夹带删除/开始/结束/改参会人/编辑推送纪要/删录音/重命名说话人/新增删待办）；
4. 超级管理员（方案 A）：PC 默认 scope=all 可看全库，企微传 scope=mine 仅看与本人相关；
5. 待办列表隔离（企微 scope=mine 仅指派给我，PC 仅本人可见会议 + 指派给我）；
6. 同系列遗留待办按可见会议隔离；
7. WebSocket 实时会议室越权关闭 4003，且普通参会人连入未开始会议不篡改状态。
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault(
    'DB_SOURCES',
    json.dumps(
        {
            'primary': {
                'db_type': 'mysql',
                'db_host': 'localhost',
                'db_port': 3306,
                'db_username': 'test',
                'db_password': 'test',
                'db_database': 'test',
            }
        }
    ),
)
os.environ.setdefault('DB_DEFAULT_SOURCE', 'primary')

from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from sqlalchemy import Integer, MetaData
from sqlalchemy.dialects.mysql import LONGTEXT, TINYINT
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from config.database import Base
from exceptions.exception import ServiceException
from module_admin.entity.do.role_do import SysRole
from module_admin.entity.do.user_do import SysUser, SysUserRole
from module_meeting.controller import ws_controller
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import (
    MtActionItem,
    MtInsight,
    MtMeeting,
    MtMeetingAttendee,
    MtMeetingRecording,
    MtMinutes,
    MtQaLog,
    MtTranscript,
    MtWeComUserBind,
)
from module_meeting.entity.vo.meeting_vo import (
    ActionItemModel,
    ActionItemPageQueryModel,
    InsightFeedbackModel,
    MeetingEndRequestModel,
    MeetingModel,
    MeetingPageQueryModel,
    MinutesUpdateModel,
    PushFeishuRequestModel,
    RenameTranscriptSpeakerRequestModel,
    ReprocessRecordingsRequestModel,
)
from module_meeting.service.action_service import ActionService
from module_meeting.service.meeting_access import (
    MeetingActor,
    assert_meeting_writable,
    resolve_actor_from_user_id,
    resolve_meeting_actor,
)
from module_meeting.service.meeting_service import MeetingService
from module_meeting.service.minutes_service import MinutesService
from module_meeting.service.recording_service import RecordingService

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


@compiles(LONGTEXT, 'sqlite')
def _compile_longtext_sqlite(type_, compiler, **kw):  # noqa: ANN001, ANN202
    return 'TEXT'


@compiles(TINYINT, 'sqlite')
def _compile_tinyint_sqlite(type_, compiler, **kw):  # noqa: ANN001, ANN202
    return 'INTEGER'


_MODELS = [
    SysUser,
    SysRole,
    SysUserRole,
    MtMeeting,
    MtTranscript,
    MtInsight,
    MtQaLog,
    MtMinutes,
    MtActionItem,
    MtMeetingRecording,
    MtMeetingAttendee,
    MtWeComUserBind,
]


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    tables = MetaData()
    for model in _MODELS:
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    tables.tables['sys_user'].c.user_id.type = Integer()
    tables.tables['sys_role'].c.role_id.type = Integer()
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed_world(db: AsyncSession) -> dict[str, object]:
    """造齐管理员、两位企微普通员工与多种归属关系的会议/纪要/录音/待办。"""
    admin_user = SysUser(user_id=1, user_name='admin', nick_name='超级管理员', status='0', del_flag='0')
    bob_user = SysUser(user_id=20, user_name='wecom_bob01', nick_name='张三', status='0', del_flag='0')
    carol_user = SysUser(user_id=21, user_name='wecom_carol', nick_name='李四', status='0', del_flag='0')
    admin_role = SysRole(role_id=1, role_name='超级管理员', role_key='admin', role_sort=1, status='0', del_flag='0')
    common_role = SysRole(role_id=2, role_name='普通角色', role_key='common', role_sort=2, status='0', del_flag='0')
    db.add_all(
        [
            admin_user,
            bob_user,
            carol_user,
            admin_role,
            common_role,
            SysUserRole(user_id=1, role_id=1),
            SysUserRole(user_id=20, role_id=2),
            SysUserRole(user_id=21, role_id=2),
            MtWeComUserBind(user_id=20, corp_id='ww_test', wecom_userid='wx_bob', wecom_name='张三'),
            MtWeComUserBind(user_id=21, corp_id='ww_test', wecom_userid='wx_carol', wecom_name='李四'),
        ]
    )
    await db.flush()

    # M1: 管理员私人会议（普通员工绝不可见）
    m_admin = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': '管理员高管机密会议',
            'status': '0',
            'host_user_id': 1,
            'host_user_name': '超级管理员',
            'create_by': 'admin',
            'update_by': 'admin',
            'series_key': '周会',
            'del_flag': '0',
        },
    )
    # M2: 管理员发起，但拉了张三的企微 userid（user_id 刻意留空，模拟“先被预定进会、后企微登录”）
    m_bob_attendee = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': '产品评审会（张三参会）',
            'status': '0',
            'host_user_id': 1,
            'host_user_name': '超级管理员',
            'create_by': 'admin',
            'update_by': 'admin',
            'del_flag': '0',
        },
    )
    db.add(
        MtMeetingAttendee(
            meeting_id=m_bob_attendee.meeting_id,
            user_id=None,
            wecom_userid='wx_bob',
            display_name='张三',
            role='attendee',
        )
    )
    # M3: 管理员离线导入录音（无参会人名册），但生成了一条指派给张三企微的待办
    m_bob_action = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': '离线录音会（指派待办给张三）',
            'status': '3',
            'host_user_id': 1,
            'host_user_name': '超级管理员',
            'create_by': 'admin',
            'update_by': 'admin',
            'del_flag': '0',
        },
    )
    # M4: 张三自己发起的会议
    m_bob_own = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': '张三自己的临时面聊',
            'status': '0',
            'host_user_id': 20,
            'host_user_name': '张三',
            'create_by': 'wecom_bob01',
            'update_by': 'wecom_bob01',
            'del_flag': '0',
        },
    )

    # 给 M1（管理员私会）和 M2（张三参会）挂载逐字稿、观点、纪要、录音、待办
    db.add_all(
        [
            MtTranscript(meeting_id=m_admin.meeting_id, seq_no=1, speaker_label='管理员', content='机密预算'),
            MtTranscript(meeting_id=m_bob_attendee.meeting_id, seq_no=1, speaker_label='Speaker_1', content='评审开始'),
        ]
    )
    insight_admin = MtInsight(
        meeting_id=m_admin.meeting_id, category='missing_risk', severity=8, title='机密预警', content='预算超标'
    )
    insight_m2 = MtInsight(
        meeting_id=m_bob_attendee.meeting_id, category='missing_risk', severity=7, title='排期预警', content='工期偏紧'
    )
    db.add_all([insight_admin, insight_m2])

    minutes_admin = await MeetingDao.add_minutes_dao(
        db,
        {
            'meeting_id': m_admin.meeting_id,
            'version': 1,
            'summary_md': '# 机密纪要',
            'create_by': 'admin',
            'update_by': 'admin',
        },
    )
    minutes_m2 = await MeetingDao.add_minutes_dao(
        db,
        {
            'meeting_id': m_bob_attendee.meeting_id,
            'version': 1,
            'summary_md': '# 产品评审纪要',
            'create_by': 'admin',
            'update_by': 'admin',
        },
    )
    rec_admin = await MeetingDao.add_recording_dao(
        db,
        {
            'meeting_id': m_admin.meeting_id,
            'title': '机密录音',
            'file_name': 'secret.wav',
            'file_path': 'meeting_recordings/secret.wav',
            'create_by': 'admin',
            'update_by': 'admin',
        },
    )
    rec_m2 = await MeetingDao.add_recording_dao(
        db,
        {
            'meeting_id': m_bob_attendee.meeting_id,
            'title': '评审录音',
            'file_name': 'review.wav',
            'file_path': 'meeting_recordings/review.wav',
            'create_by': 'admin',
            'update_by': 'admin',
        },
    )
    action_admin = await MeetingDao.add_action_dao(
        db,
        {
            'meeting_id': m_admin.meeting_id,
            'task_title': '管理员机密待办',
            'assignee_name': '超级管理员',
            'assignee_user_id': 1,
            'status': '0',
            'create_by': 'admin',
        },
    )
    action_m2_carol = await MeetingDao.add_action_dao(
        db,
        {
            'meeting_id': m_bob_attendee.meeting_id,
            'task_title': '李四在评审会的待办',
            'assignee_name': '李四',
            'assignee_user_id': 21,
            'wecom_userid': 'wx_carol',
            'status': '0',
            'create_by': 'admin',
        },
    )
    action_m3_bob = await MeetingDao.add_action_dao(
        db,
        {
            'meeting_id': m_bob_action.meeting_id,
            'task_title': '张三跟进离线录音行动项',
            'assignee_name': '张三',
            'assignee_user_id': None,
            'wecom_userid': 'wx_bob',
            'status': '0',
            'create_by': 'admin',
        },
    )
    await db.commit()

    admin_actor = await resolve_meeting_actor(
        db, SimpleNamespace(user=SimpleNamespace(user_id=1, user_name='admin', admin=True), permissions=['*:*:*'])
    )
    bob_actor = await resolve_meeting_actor(
        db, SimpleNamespace(user=SimpleNamespace(user_id=20, user_name='wecom_bob01', admin=False), permissions=['meeting:meeting:list'])
    )
    carol_actor = await resolve_meeting_actor(
        db, SimpleNamespace(user=SimpleNamespace(user_id=21, user_name='wecom_carol', admin=False), permissions=['meeting:meeting:list'])
    )

    return {
        'admin_actor': admin_actor,
        'bob_actor': bob_actor,
        'carol_actor': carol_actor,
        'm_admin': m_admin,
        'm_bob_attendee': m_bob_attendee,
        'm_bob_action': m_bob_action,
        'm_bob_own': m_bob_own,
        'insight_admin': insight_admin,
        'insight_m2': insight_m2,
        'minutes_admin': minutes_admin,
        'minutes_m2': minutes_m2,
        'rec_admin': rec_admin,
        'rec_m2': rec_m2,
        'action_admin': action_admin,
        'action_m2_carol': action_m2_carol,
        'action_m3_bob': action_m3_bob,
    }


@pytest.mark.asyncio
async def test_wecom_user_cannot_see_admin_meetings_even_with_scope_all(db: AsyncSession) -> None:
    """致命 Bug 核心回归：企微普通用户无论传什么 scope，都看不到管理员的私人会议。"""
    w = await _seed_world(db)
    bob: MeetingActor = w['bob_actor']  # type: ignore[assignment]
    carol: MeetingActor = w['carol_actor']  # type: ignore[assignment]
    m_admin: MtMeeting = w['m_admin']  # type: ignore[assignment]
    m_bob_attendee: MtMeeting = w['m_bob_attendee']  # type: ignore[assignment]
    m_bob_action: MtMeeting = w['m_bob_action']  # type: ignore[assignment]
    m_bob_own: MtMeeting = w['m_bob_own']  # type: ignore[assignment]

    # 张三：只能看到自己发起(M4) + 企微参会(M2) + 指派待办(M3)，绝不能看到管理员私会(M1)
    for scope in (None, 'mine', 'all'):
        page = await MeetingService.get_meeting_list_services(
            db, MeetingPageQueryModel(page_num=1, page_size=50, scope=scope), is_page=True, actor=bob
        )
        ids = {row['meetingId'] for row in page.rows}
        assert ids == {m_bob_attendee.meeting_id, m_bob_action.meeting_id, m_bob_own.meeting_id}
        assert m_admin.meeting_id not in ids
        assert page.total == len(ids)

    # 李四：只在 M2 有待办，没参与 M1/M3/M4
    carol_page = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=50, scope='all'), is_page=True, actor=carol
    )
    assert {row['meetingId'] for row in carol_page.rows} == {m_bob_attendee.meeting_id}


@pytest.mark.asyncio
async def test_admin_scope_all_vs_mine(db: AsyncSession) -> None:
    """方案 A：管理员 PC 默认/all 看全库；企微传 scope=mine 仅看与管理员相关的会议。"""
    w = await _seed_world(db)
    admin: MeetingActor = w['admin_actor']  # type: ignore[assignment]
    m_bob_own: MtMeeting = w['m_bob_own']  # type: ignore[assignment]

    all_page = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=50), is_page=True, actor=admin
    )
    all_ids = {row['meetingId'] for row in all_page.rows}
    assert all_page.total == len(all_ids)
    assert m_bob_own.meeting_id in all_ids

    mine_page = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=50, scope='mine'), is_page=True, actor=admin
    )
    mine_ids = {row['meetingId'] for row in mine_page.rows}
    assert mine_page.total == len(mine_ids)
    assert len(mine_ids) == len(all_ids) - 1
    assert m_bob_own.meeting_id not in mine_ids


@pytest.mark.asyncio
async def test_idor_blocked_for_unrelated_user(db: AsyncSession) -> None:
    """无关用户猜出管理员会议/纪要/录音/观点 ID，全链路单条接口一律 MEETING_ACCESS_DENIED。"""
    w = await _seed_world(db)
    bob: MeetingActor = w['bob_actor']  # type: ignore[assignment]
    m_admin: MtMeeting = w['m_admin']  # type: ignore[assignment]
    minutes_admin: MtMinutes = w['minutes_admin']  # type: ignore[assignment]
    rec_admin: MtMeetingRecording = w['rec_admin']  # type: ignore[assignment]
    insight_admin: MtInsight = w['insight_admin']  # type: ignore[assignment]

    checks = [
        MeetingService.get_meeting_detail_services(db, m_admin.meeting_id, actor=bob),
        MeetingService.get_transcripts_services(db, m_admin.meeting_id, actor=bob),
        MeetingService.get_insights_services(db, m_admin.meeting_id, actor=bob),
        MeetingService.get_qa_logs_services(db, m_admin.meeting_id, actor=bob),
        MeetingService.get_attendees_services(db, m_admin.meeting_id, actor=bob),
        MeetingService.update_insight_feedback_services(
            db, insight_admin.insight_id, InsightFeedbackModel(user_feedback='1'), actor=bob
        ),
        MinutesService.get_minutes_list_services(db, m_admin.meeting_id, actor=bob),
        MinutesService.get_minutes_analysis_services(db, m_admin.meeting_id, actor=bob),
        MinutesService.export_minutes_markdown_services(db, minutes_admin.minutes_id, actor=bob),
        RecordingService.list_recordings_services(db, m_admin.meeting_id, actor=bob),
        RecordingService.get_recording_file_services(db, rec_admin.recording_id, actor=bob),
        RecordingService.export_transcripts_text_services(db, m_admin.meeting_id, actor=bob),
    ]
    for coro in checks:
        with pytest.raises(ServiceException) as exc:
            await coro
        assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)


@pytest.mark.asyncio
async def test_attendee_can_read_and_give_feedback_but_cannot_manage(db: AsyncSession) -> None:
    """普通参会人可读/可反馈观点，但所有管理类写操作一律拒绝（含批量夹带删除）。"""
    w = await _seed_world(db)
    bob: MeetingActor = w['bob_actor']  # type: ignore[assignment]
    m_bob_attendee: MtMeeting = w['m_bob_attendee']  # type: ignore[assignment]
    m_bob_own: MtMeeting = w['m_bob_own']  # type: ignore[assignment]
    minutes_m2: MtMinutes = w['minutes_m2']  # type: ignore[assignment]
    rec_m2: MtMeetingRecording = w['rec_m2']  # type: ignore[assignment]
    insight_m2: MtInsight = w['insight_m2']  # type: ignore[assignment]
    action_m2_carol: MtActionItem = w['action_m2_carol']  # type: ignore[assignment]

    # 读权限放行
    detail = await MeetingService.get_meeting_detail_services(db, m_bob_attendee.meeting_id, actor=bob)
    assert detail.meeting_id == m_bob_attendee.meeting_id
    minutes_res = await MinutesService.get_minutes_list_services(db, m_bob_attendee.meeting_id, actor=bob)
    assert minutes_res['meetingId'] == m_bob_attendee.meeting_id
    recs = await RecordingService.list_recordings_services(db, m_bob_attendee.meeting_id, actor=bob)
    assert len(recs) == 1
    fb = await MeetingService.update_insight_feedback_services(
        db, insight_m2.insight_id, InsightFeedbackModel(user_feedback='1'), actor=bob
    )
    assert fb.is_success

    # 管理类写权限全部拒绝
    denied_ops = [
        MeetingService.edit_meeting_services(
            db, MeetingModel(meeting_id=m_bob_attendee.meeting_id, title='被篡改标题'), actor=bob
        ),
        MeetingService.delete_meeting_services(
            db, f'{m_bob_own.meeting_id},{m_bob_attendee.meeting_id}', update_by='wecom_bob01', actor=bob
        ),
        MeetingService.start_meeting_services(db, m_bob_attendee.meeting_id, redis=None, operator_name='wecom_bob01', actor=bob),  # type: ignore[arg-type]
        MeetingService.end_meeting_services(
            db, m_bob_attendee.meeting_id, MeetingEndRequestModel(), redis=None, operator_name='wecom_bob01', actor=bob  # type: ignore[arg-type]
        ),
        MeetingService.replace_attendees_services(db, m_bob_attendee.meeting_id, [], actor=bob),
        MinutesService.generate_minutes_services(db, m_bob_attendee.meeting_id, operator_name='wecom_bob01', actor=bob),
        MinutesService.update_minutes_services(
            db, minutes_m2.minutes_id, MinutesUpdateModel(summary_md='篡改纪要'), operator_name='wecom_bob01', actor=bob
        ),
        MinutesService.push_minutes_to_feishu_services(
            db, minutes_m2.minutes_id, PushFeishuRequestModel(), operator_name='wecom_bob01', actor=bob
        ),
        MinutesService.dispatch_wecom_services(db, minutes_m2.minutes_id, operator_name='wecom_bob01', actor=bob),
        RecordingService.delete_recording_services(db, rec_m2.recording_id, operator_name='wecom_bob01', actor=bob),
        RecordingService.reprocess_recordings_services(
            db, m_bob_attendee.meeting_id, ReprocessRecordingsRequestModel(), operator_name='wecom_bob01', actor=bob
        ),
        RecordingService.rename_transcript_speaker_services(
            db,
            m_bob_attendee.meeting_id,
            RenameTranscriptSpeakerRequestModel(old_speaker='Speaker_1', new_speaker='张三'),
            actor=bob,
        ),
        ActionService.add_action_services(
            db, ActionItemModel(meeting_id=m_bob_attendee.meeting_id, task_title='越权加待办'), actor=bob
        ),
        ActionService.delete_action_services(db, str(action_m2_carol.action_id), actor=bob),
    ]
    for coro in denied_ops:
        with pytest.raises(ServiceException) as exc:
            await coro
        assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)

    # 批量删除因夹带他人会议整批拒绝，自己的会议不得被误删
    own_still_there = await MeetingDao.get_meeting_by_id(db, m_bob_own.meeting_id)
    assert own_still_there is not None and own_still_there.del_flag == '0'


@pytest.mark.asyncio
async def test_action_isolation_and_assignee_status_only_edit(db: AsyncSession) -> None:
    """待办隔离 + 责任人只能更新自己的待办状态，不可篡改标题/负责人，也不能改别人待办。"""
    w = await _seed_world(db)
    admin: MeetingActor = w['admin_actor']  # type: ignore[assignment]
    bob: MeetingActor = w['bob_actor']  # type: ignore[assignment]
    action_admin: MtActionItem = w['action_admin']  # type: ignore[assignment]
    action_m2_carol: MtActionItem = w['action_m2_carol']  # type: ignore[assignment]
    action_m3_bob: MtActionItem = w['action_m3_bob']  # type: ignore[assignment]

    # 企微「我的待办」(scope=mine)：张三只能看到指派给自己的 action_m3_bob
    bob_mine = await ActionService.get_action_list_services(
        db, ActionItemPageQueryModel(page_num=1, page_size=50, scope='mine'), is_page=True, actor=bob
    )
    assert {row['actionId'] for row in bob_mine.rows} == {action_m3_bob.action_id}

    # PC 待办中心(scope=all)：张三看到自己可见会议里的待办（M2 的李四待办 + M3 自己的待办），看不到管理员私会的待办
    bob_all = await ActionService.get_action_list_services(
        db, ActionItemPageQueryModel(page_num=1, page_size=50, scope='all'), is_page=True, actor=bob
    )
    assert {row['actionId'] for row in bob_all.rows} == {action_m2_carol.action_id, action_m3_bob.action_id}
    assert action_admin.action_id not in {row['actionId'] for row in bob_all.rows}

    # 管理员 scope=all 看全部 3 条；scope=mine 只看指派给管理员的 1 条
    admin_all = await ActionService.get_action_list_services(
        db, ActionItemPageQueryModel(page_num=1, page_size=50, scope='all'), is_page=True, actor=admin
    )
    admin_all_ids = {row['actionId'] for row in admin_all.rows}
    assert admin_all_ids == {action_admin.action_id, action_m2_carol.action_id, action_m3_bob.action_id}
    assert admin_all.total == len(admin_all_ids)
    admin_mine = await ActionService.get_action_list_services(
        db, ActionItemPageQueryModel(page_num=1, page_size=50, scope='mine'), is_page=True, actor=admin
    )
    assert {row['actionId'] for row in admin_mine.rows} == {action_admin.action_id}

    # 张三不能修改指派给李四的待办
    with pytest.raises(ServiceException) as exc:
        await ActionService.edit_action_services(
            db, ActionItemModel(action_id=action_m2_carol.action_id, status='2'), actor=bob
        )
    assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)

    # 张三企图修改非状态字段（如标题/负责人）必须明确拒绝，不静默返回成功
    with pytest.raises(ServiceException) as exc:
        await ActionService.edit_action_services(
            db,
            ActionItemModel(
                action_id=action_m3_bob.action_id,
                task_title='企图篡改标题',
                assignee_name='甩锅给别人',
                status='2',
                update_by='wecom_bob01',
            ),
            actor=bob,
        )
    assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)

    # 张三带上原值仅修改状态（兼容移动端整表提交）应放行并记录完成时间
    res = await ActionService.edit_action_services(
        db,
        ActionItemModel(
            action_id=action_m3_bob.action_id,
            task_title='张三跟进离线录音行动项',
            assignee_name='张三',
            status='2',
            update_by='wecom_bob01',
        ),
        actor=bob,
    )
    assert res.is_success
    updated = await MeetingDao.get_action_by_id(db, action_m3_bob.action_id)
    assert updated is not None
    assert updated.status == '2'
    assert updated.completed_time is not None

    # 管理者改派待办给李四（仅传 assignee_user_id=21）后，必须同步清空旧企微责任人 wx_bob，防止旧责任人残留访问权
    reassign = await ActionService.edit_action_services(
        db,
        ActionItemModel(
            action_id=action_m3_bob.action_id,
            assignee_user_id=21,
            assignee_name='李四',
            update_by='admin',
        ),
        actor=admin,
    )
    assert reassign.is_success
    carol: MeetingActor = w['carol_actor']  # type: ignore[assignment]
    reassigned = await MeetingDao.get_action_by_id(db, action_m3_bob.action_id)
    assert reassigned is not None
    assert reassigned.assignee_user_id == carol.user_id
    assert reassigned.wecom_userid == 'wx_carol'
    with pytest.raises(ServiceException) as exc:
        await ActionService.edit_action_services(
            db, ActionItemModel(action_id=action_m3_bob.action_id, status='0'), actor=bob
        )
    assert 'MEETING_ACCESS_DENIED' in str(exc.value.message)

    # 管理者手动新增带 wecom_userid 的待办时必须持久化并自动回填 user_id，企微 scope=mine 可见
    created_action = await ActionService.add_action_services(
        db,
        ActionItemModel(
            meeting_id=w['m_admin'].meeting_id,  # type: ignore[union-attr]
            task_title='新指派给张三的待办',
            assignee_name='张三',
            wecom_userid='wx_bob',
            status='0',
            create_by='admin',
            update_by='admin',
        ),
        actor=admin,
    )
    assert created_action['wecomUserid'] == 'wx_bob'
    assert created_action['assigneeUserId'] == bob.user_id
    bob_mine_after = await ActionService.get_action_list_services(
        db, ActionItemPageQueryModel(page_num=1, page_size=50, scope='mine'), is_page=True, actor=bob
    )
    assert created_action['actionId'] in {row['actionId'] for row in bob_mine_after.rows}


@pytest.mark.asyncio
async def test_series_pending_actions_isolated_by_visibility(db: AsyncSession) -> None:
    """同系列名（如都叫“周会”）不得跨用户泄露管理员的未完成待办。"""
    w = await _seed_world(db)
    admin: MeetingActor = w['admin_actor']  # type: ignore[assignment]
    bob: MeetingActor = w['bob_actor']  # type: ignore[assignment]

    bob_pending = await MeetingService.get_series_pending_actions_services(db, '周会', actor=bob)
    assert bob_pending == []

    admin_pending = await MeetingService.get_series_pending_actions_services(db, '周会', actor=admin)
    assert len(admin_pending) == 1
    assert admin_pending[0]['task_title'] == '管理员机密待办'


@pytest.mark.asyncio
async def test_admin_allowed_in_assert_meeting_writable(db: AsyncSession) -> None:
    """超级管理员允许覆盖写入校验，但普通非创建者/非主持人依然拒绝。"""
    w = await _seed_world(db)
    m_bob_own: MtMeeting = w['m_bob_own']  # type: ignore[assignment]

    assert_meeting_writable(m_bob_own, operator_name='admin', operator_user_id=1, is_admin=True)
    with pytest.raises(ServiceException):
        assert_meeting_writable(m_bob_own, operator_name='wecom_carol', operator_user_id=21, is_admin=False)


@pytest.mark.asyncio
async def test_ws_rejects_unauthorized_and_attendee_does_not_auto_start(db: AsyncSession) -> None:
    """WebSocket：无关用户 4003 拒绝；普通参会人可连入但不篡改未开始会议状态；发起人连入自动开始。"""
    w = await _seed_world(db)
    m_admin: MtMeeting = w['m_admin']  # type: ignore[assignment]
    m_bob_attendee: MtMeeting = w['m_bob_attendee']  # type: ignore[assignment]
    m_bob_own: MtMeeting = w['m_bob_own']  # type: ignore[assignment]

    # 校验 resolve_actor_from_user_id 能准确识别角色、企微绑定，并拒绝已停用账号
    resolved_admin = await resolve_actor_from_user_id(db, 1)
    assert resolved_admin is not None and resolved_admin.is_admin is True
    resolved_bob = await resolve_actor_from_user_id(db, 20)
    assert resolved_bob is not None and resolved_bob.is_admin is False
    assert resolved_bob.wecom_userid == 'wx_bob'

    disabled_user = SysUser(user_id=22, user_name='disabled_u', nick_name='停用账号', status='1', del_flag='0')
    db.add(disabled_user)
    await db.commit()
    assert await resolve_actor_from_user_id(db, 22) is None

    class _FakeSessionCtx:
        async def __aenter__(self) -> AsyncSession:
            return db

        async def __aexit__(self, *args: object) -> None:
            return None

    def _fake_ws() -> SimpleNamespace:
        return SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(redis=None)),
            close=AsyncMock(),
            accept=AsyncMock(),
        )

    # 0. 已停用账号连入 -> 4001 拒绝
    ws0 = _fake_ws()
    with (
        patch.object(ws_controller, '_authenticate_ws_token', new=AsyncMock(return_value={'user_id': 22, 'user_name': 'disabled_u'})),
        patch.object(ws_controller.DataSourceRegistry, 'session', return_value=_FakeSessionCtx()),
    ):
        await ws_controller.meeting_room_websocket(ws0, m_bob_own.meeting_id)  # type: ignore[arg-type]
    ws0.close.assert_awaited_once_with(code=4001, reason='Unauthorized')
    ws0.accept.assert_not_awaited()

    # 1. 张三连入管理员私人会议 M1 -> 4003 拒绝，不 accept
    ws1 = _fake_ws()
    with (
        patch.object(ws_controller, '_authenticate_ws_token', new=AsyncMock(return_value={'user_id': 20, 'user_name': 'wecom_bob01'})),
        patch.object(ws_controller.DataSourceRegistry, 'session', return_value=_FakeSessionCtx()),
    ):
        await ws_controller.meeting_room_websocket(ws1, m_admin.meeting_id)  # type: ignore[arg-type]
    ws1.close.assert_awaited_once_with(code=4003, reason='Forbidden')
    ws1.accept.assert_not_awaited()

    # 2. 张三作为普通参会人连入未开始会议 M2 -> accept 放行，状态保持 '0'，且 can_manage=False
    ws2 = _fake_ws()
    handle_ws_mock = AsyncMock()
    with (
        patch.object(ws_controller, '_authenticate_ws_token', new=AsyncMock(return_value={'user_id': 20, 'user_name': 'wecom_bob01'})),
        patch.object(ws_controller.DataSourceRegistry, 'session', return_value=_FakeSessionCtx()),
        patch('module_ai.session_manager.meeting_session_manager.handle_websocket', new=handle_ws_mock),
    ):
        await ws_controller.meeting_room_websocket(ws2, m_bob_attendee.meeting_id)  # type: ignore[arg-type]
    ws2.accept.assert_awaited_once()
    assert handle_ws_mock.await_args is not None
    assert handle_ws_mock.await_args.kwargs['user_info']['can_manage'] is False
    refreshed_m2 = await MeetingDao.get_meeting_by_id(db, m_bob_attendee.meeting_id)
    assert refreshed_m2 is not None and refreshed_m2.status == '0'

    # 3. 张三作为发起人连入自己未开始的会议 M4 -> accept 并自动切为 '1'，且 can_manage=True
    ws3 = _fake_ws()
    handle_ws_mock_own = AsyncMock()
    with (
        patch.object(ws_controller, '_authenticate_ws_token', new=AsyncMock(return_value={'user_id': 20, 'user_name': 'wecom_bob01'})),
        patch.object(ws_controller.DataSourceRegistry, 'session', return_value=_FakeSessionCtx()),
        patch('module_ai.session_manager.meeting_session_manager.handle_websocket', new=handle_ws_mock_own),
    ):
        await ws_controller.meeting_room_websocket(ws3, m_bob_own.meeting_id)  # type: ignore[arg-type]
    ws3.accept.assert_awaited_once()
    assert handle_ws_mock_own.await_args is not None
    assert handle_ws_mock_own.await_args.kwargs['user_info']['can_manage'] is True
    refreshed_m4 = await MeetingDao.get_meeting_by_id(db, m_bob_own.meeting_id)
    assert refreshed_m4 is not None and refreshed_m4.status == '1'


@pytest.mark.asyncio
async def test_ws_control_blocks_manage_actions_for_non_manager() -> None:
    """WebSocket 会话层对普通参会人（can_manage=False）拒绝管理类 CONTROL 指令。"""
    from module_ai.session_manager import MeetingSession, MeetingSessionManager  # noqa: PLC0415

    mgr = MeetingSessionManager()
    dummy_session = MeetingSession(meeting_id=999)
    dummy_ws = SimpleNamespace()
    sent_frames: list[tuple[str, dict[str, object]]] = []

    async def _capture_send(_ws: object, ev: str, pl: dict[str, object]) -> None:
        sent_frames.append((ev, pl))

    with (
        patch.object(mgr, '_send_ws', side_effect=_capture_send),
        patch.object(mgr, '_update_meeting_field', new=AsyncMock()) as update_field_mock,
    ):
        await mgr._handle_control(
            dummy_session,
            {'action': 'set_wake_word', 'value': '黑客唤醒词'},
            websocket=dummy_ws,  # type: ignore[arg-type]
            can_manage=False,
        )
    update_field_mock.assert_not_awaited()
    assert sent_frames and sent_frames[0][0] == 'ERROR'
    assert sent_frames[0][1]['code'] == 'MEETING_ACCESS_DENIED'


@pytest.mark.asyncio
async def test_meeting_list_creator_name_resolution(db: AsyncSession) -> None:
    """会议列表 creatorName：批量解析创建人姓名，主持人与创建人区分，缺失/查无此人回退 —。"""
    w = await _seed_world(db)
    admin: MeetingActor = w['admin_actor']  # type: ignore[assignment]
    bob: MeetingActor = w['bob_actor']  # type: ignore[assignment]
    m_bob_own: MtMeeting = w['m_bob_own']  # type: ignore[assignment]
    m_bob_attendee: MtMeeting = w['m_bob_attendee']  # type: ignore[assignment]
    m_bob_action: MtMeeting = w['m_bob_action']  # type: ignore[assignment]

    # 已逻辑删除的用户：姓名不应再被解析
    db.add(SysUser(user_id=23, user_name='deleted_u', nick_name='已删用户', status='0', del_flag='2'))
    # 主持人（张三）与创建人（admin）不同的会议：creatorName 不得用 host_user_name 冒充
    m_host_diff = await MeetingDao.add_meeting_dao(
        db,
        {
            'title': '主持人张三但创建人是管理员',
            'status': '0',
            'host_user_id': 20,
            'host_user_name': '张三',
            'create_by': 'admin',
            'update_by': 'admin',
            'del_flag': '0',
        },
    )
    # 创建人账号在 sys_user 中不存在
    m_ghost = await MeetingDao.add_meeting_dao(
        db,
        {'title': '创建人账号不存在', 'status': '0', 'create_by': 'ghost_user', 'del_flag': '0'},
    )
    # 创建人账号已逻辑删除
    m_deleted = await MeetingDao.add_meeting_dao(
        db,
        {'title': '创建人账号已删除', 'status': '0', 'create_by': 'deleted_u', 'del_flag': '0'},
    )
    # 创建人账号缺失
    m_nobody = await MeetingDao.add_meeting_dao(
        db,
        {'title': '创建人账号缺失', 'status': '0', 'del_flag': '0'},
    )
    await db.commit()

    # 管理员全量列表：分页与非分页一致地携带 creatorName
    page = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=50), is_page=True, actor=admin
    )
    by_id = {row['meetingId']: row for row in page.rows}
    assert by_id[m_host_diff.meeting_id]['creatorName'] == '超级管理员'
    assert by_id[m_host_diff.meeting_id]['createBy'] == 'admin'  # 原账号保留，不用 host_user_name 冒充
    assert by_id[m_ghost.meeting_id]['creatorName'] == '—'
    assert by_id[m_ghost.meeting_id]['createBy'] == 'ghost_user'
    assert by_id[m_deleted.meeting_id]['creatorName'] == '—'
    assert by_id[m_deleted.meeting_id]['createBy'] == 'deleted_u'
    assert by_id[m_nobody.meeting_id]['creatorName'] == '—'
    assert by_id[m_bob_own.meeting_id]['creatorName'] == '张三'  # wecom_bob01 -> 张三

    # 分页切片后每页仍带 creatorName（分页与非分页一致）
    page_small = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=2), is_page=True, actor=admin
    )
    assert page_small.rows and all('creatorName' in row for row in page_small.rows)
    full_list = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=50), is_page=False, actor=admin
    )
    assert all('creatorName' in row for row in full_list)
    assert {row['meetingId']: row['creatorName'] for row in full_list} == {
        row['meetingId']: row['creatorName'] for row in page.rows
    }

    # 权限隔离不受影响：张三仍只看到自己的可见会议，且 creatorName 正确
    bob_page = await MeetingService.get_meeting_list_services(
        db, MeetingPageQueryModel(page_num=1, page_size=50, scope='all'), is_page=True, actor=bob
    )
    assert {row['meetingId'] for row in bob_page.rows} == {
        m_bob_attendee.meeting_id,
        m_bob_action.meeting_id,
        m_bob_own.meeting_id,
        m_host_diff.meeting_id,
    }
    bob_by_id = {row['meetingId']: row for row in bob_page.rows}
    assert bob_by_id[m_bob_own.meeting_id]['creatorName'] == '张三'
    assert bob_by_id[m_host_diff.meeting_id]['creatorName'] == '超级管理员'
