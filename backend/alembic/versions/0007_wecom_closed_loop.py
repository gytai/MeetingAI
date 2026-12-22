"""
方案 1：企业微信全闭环（身份/日程/卡片/回调/声纹）。

- mt_meeting 增列：planned_end_time、location、wecom_schedule_id、pre_remind_sent；
- mt_action_item 增列：wecom_userid、wecom_card_task_id、completed_time；
- 新建 mt_wecom_user_bind / mt_meeting_attendee / mt_user_voiceprint。

所有时间列统一使用 DbUtcDateTime（PG TIMESTAMP(3) WITH TIME ZONE / MySQL DATETIME(3)），
与实体定义保持一致。

Revision ID: 0007_wecom_closed_loop
Revises: 0006_v02_planned_start_and_wecom_push
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from common.types import DbUtcDateTime

revision: str = '0007_wecom_closed_loop'
down_revision: str | None = '0006_v02_planned_start_and_wecom_push'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
        existing_cols = {col['name'] for col in inspector.get_columns(table_name)}
        if column.name not in existing_cols:
            op.add_column(table_name, column)

    _add_column_if_missing(
        'mt_meeting',
        sa.Column('planned_end_time', DbUtcDateTime(), nullable=True, comment='计划结束时间（UTC）'),
    )
    _add_column_if_missing(
        'mt_meeting',
        sa.Column(
            'location', sa.String(length=128), nullable=False, server_default='', comment='会议地点'
        ),
    )
    _add_column_if_missing(
        'mt_meeting',
        sa.Column(
            'wecom_schedule_id',
            sa.String(length=128),
            nullable=False,
            server_default='',
            comment='企微日程ID',
        ),
    )
    _add_column_if_missing(
        'mt_meeting',
        sa.Column(
            'pre_remind_sent', sa.CHAR(length=1), nullable=False, server_default='0', comment='会前提醒已发标记'
        ),
    )

    _add_column_if_missing(
        'mt_action_item',
        sa.Column(
            'wecom_userid', sa.String(length=128), nullable=False, server_default='', comment='责任人企微 userid'
        ),
    )
    _add_column_if_missing(
        'mt_action_item',
        sa.Column(
            'wecom_card_task_id',
            sa.String(length=128),
            nullable=False,
            server_default='',
            comment='企微交互卡片 task_id',
        ),
    )
    _add_column_if_missing(
        'mt_action_item',
        sa.Column('completed_time', DbUtcDateTime(), nullable=True, comment='实际完成时间（UTC）'),
    )

    if 'mt_wecom_user_bind' not in existing_tables:
        op.create_table(
            'mt_wecom_user_bind',
            sa.Column(
                'bind_id',
                sa.BigInteger().with_variant(sa.Integer(), 'sqlite'),
                nullable=False,
                autoincrement=True,
                comment='绑定ID',
            ),
            sa.Column(
                'user_id',
                sa.BigInteger().with_variant(sa.Integer(), 'sqlite'),
                nullable=False,
                comment='系统用户ID',
            ),
            sa.Column('corp_id', sa.String(length=128), nullable=False, server_default='', comment='企业微信 CorpID'),
            sa.Column('wecom_userid', sa.String(length=128), nullable=False, comment='企微 userid'),
            sa.Column('wecom_name', sa.String(length=64), nullable=False, server_default='', comment='企微姓名'),
            sa.Column('avatar_url', sa.String(length=500), nullable=False, server_default='', comment='头像URL'),
            sa.Column('dept_name', sa.String(length=128), nullable=False, server_default='', comment='部门名称'),
            sa.Column('create_time', DbUtcDateTime(), nullable=True, comment='绑定时间（UTC）'),
            sa.Column('update_time', DbUtcDateTime(), nullable=True, comment='更新时间（UTC）'),
            sa.PrimaryKeyConstraint('bind_id'),
            sa.UniqueConstraint('user_id', name='uk_mt_wecom_bind_user'),
            sa.UniqueConstraint('corp_id', 'wecom_userid', name='uk_mt_wecom_bind_corp_userid'),
            sa.Index('idx_mt_wecom_bind_user', 'user_id'),
            sa.Index('idx_mt_wecom_bind_userid', 'wecom_userid'),
        )
    if 'mt_meeting_attendee' not in existing_tables:
        op.create_table(
            'mt_meeting_attendee',
            sa.Column(
                'attendee_id',
                sa.BigInteger().with_variant(sa.Integer(), 'sqlite'),
                nullable=False,
                autoincrement=True,
                comment='参会人ID',
            ),
            sa.Column(
                'meeting_id',
                sa.BigInteger().with_variant(sa.Integer(), 'sqlite'),
                nullable=False,
                comment='会议ID',
            ),
            sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True, comment='系统用户ID'),
            sa.Column('wecom_userid', sa.String(length=128), nullable=False, server_default='', comment='企微 userid'),
            sa.Column('display_name', sa.String(length=64), nullable=False, server_default='', comment='显示姓名'),
            sa.Column(
                'role',
                sa.String(length=16),
                nullable=False,
                server_default='attendee',
                comment='角色（host/attendee/cc）',
            ),
            sa.Column('create_time', DbUtcDateTime(), nullable=True, comment='入库时间（UTC）'),
            sa.ForeignKeyConstraint(['meeting_id'], ['mt_meeting.meeting_id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('attendee_id'),
            sa.Index('idx_mt_attendee_meeting', 'meeting_id'),
            sa.Index('idx_mt_attendee_userid', 'wecom_userid'),
        )
    if 'mt_user_voiceprint' not in existing_tables:
        op.create_table(
            'mt_user_voiceprint',
            sa.Column(
                'voiceprint_id',
                sa.BigInteger().with_variant(sa.Integer(), 'sqlite'),
                nullable=False,
                autoincrement=True,
                comment='声纹ID',
            ),
            sa.Column(
                'user_id',
                sa.BigInteger().with_variant(sa.Integer(), 'sqlite'),
                nullable=False,
                comment='系统用户ID',
            ),
            sa.Column('wecom_userid', sa.String(length=128), nullable=False, server_default='', comment='企微 userid'),
            sa.Column('display_name', sa.String(length=64), nullable=False, server_default='', comment='显示姓名'),
            sa.Column('embedding_json', sa.JSON(), nullable=True, comment='归一化声纹向量'),
            sa.Column('sample_count', sa.Integer(), nullable=False, server_default='1', comment='累计样本数'),
            sa.Column(
                'engine_version',
                sa.String(length=32),
                nullable=False,
                server_default='campplus-v1',
                comment='声纹引擎版本',
            ),
            sa.Column('create_time', DbUtcDateTime(), nullable=True, comment='建档时间（UTC）'),
            sa.Column('update_time', DbUtcDateTime(), nullable=True, comment='更新时间（UTC）'),
            sa.PrimaryKeyConstraint('voiceprint_id'),
            sa.UniqueConstraint('user_id', name='uk_mt_voiceprint_user'),
            sa.Index('idx_mt_voiceprint_userid', 'wecom_userid'),
        )


def downgrade() -> None:
    op.drop_table('mt_user_voiceprint')
    op.drop_table('mt_meeting_attendee')
    op.drop_table('mt_wecom_user_bind')
    op.drop_column('mt_action_item', 'completed_time')
    op.drop_column('mt_action_item', 'wecom_card_task_id')
    op.drop_column('mt_action_item', 'wecom_userid')
    op.drop_column('mt_meeting', 'pre_remind_sent')
    op.drop_column('mt_meeting', 'wecom_schedule_id')
    op.drop_column('mt_meeting', 'location')
    op.drop_column('mt_meeting', 'planned_end_time')
