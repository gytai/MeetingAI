"""
v0.2 M4：会议计划开始时间 + 纪要企微推送状态。

- mt_meeting.planned_start_time：计划开始时间（UTC，可空），供会前 10 分钟提醒；
  实际开始时间 start_time 仍是开始会议时才写，两者语义不同。
- mt_minutes.wecom_push_status / wecom_push_time / wecom_push_message：
  持久化企微推送状态，刷新或重启后不再回退为「尚未推送」。

时间列使用与实体一致的 DbUtcDateTime：PostgreSQL 为 TIMESTAMP(3) WITH TIME ZONE（不丢时区），
MySQL 为 DATETIME(3)（不丢毫秒），与 0001–0003 的 sa.DateTime(timezone=True) 相比补齐了毫秒精度。

Revision ID: 0006_v02_planned_start_and_wecom_push
Revises: 0005_v02_meeting_owner_backfill
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from common.types import DbUtcDateTime

# revision identifiers, used by Alembic.
revision: str = '0006_v02_planned_start_and_wecom_push'
down_revision: str | None = '0005_v02_meeting_owner_backfill'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'mt_meeting',
        sa.Column('planned_start_time', DbUtcDateTime(), nullable=True, comment='计划开始时间（UTC）'),
    )
    op.add_column(
        'mt_minutes',
        sa.Column('wecom_push_status', sa.CHAR(1), nullable=False, server_default='0', comment='企微推送状态'),
    )
    op.add_column(
        'mt_minutes',
        sa.Column('wecom_push_time', DbUtcDateTime(), nullable=True, comment='最近一次推送企微时间（UTC）'),
    )
    op.add_column(
        'mt_minutes',
        sa.Column('wecom_push_message', sa.String(255), nullable=True, server_default="''", comment='企微推送回执说明'),
    )


def downgrade() -> None:
    op.drop_column('mt_minutes', 'wecom_push_message')
    op.drop_column('mt_minutes', 'wecom_push_time')
    op.drop_column('mt_minutes', 'wecom_push_status')
    op.drop_column('mt_meeting', 'planned_start_time')
