"""
v0.2 桌面客户端离线建会：新增 mt_meeting_idempotency 幂等键映射表。

同账号同 X-Idempotency-Key 唯一，映射到首次建会返回的真实 meetingId；
建会响应丢失后客户端用同一键重试或反查都不会产生重复会议。

Revision ID: 0003_v02_meeting_idem
Revises: 0002_v02_upload
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0003_v02_meeting_idem'
down_revision: str | None = '0002_v02_upload'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'mt_meeting_idempotency',
        sa.Column(
            'id',
            sa.BigInteger().with_variant(sa.Integer, 'sqlite'),
            primary_key=True,
            autoincrement=True,
            comment='映射ID',
        ),
        sa.Column(
            'idempotency_key',
            sa.String(length=128),
            nullable=False,
            comment='客户端 X-Idempotency-Key（约定传 localMeetingId）',
        ),
        sa.Column('meeting_id', sa.BigInteger(), nullable=False, comment='首次建会成功返回的真实会议ID'),
        sa.Column(
            'create_by',
            sa.String(length=64),
            nullable=False,
            server_default="''",
            comment='创建者（账号隔离维度）',
        ),
        sa.Column('create_time', sa.DateTime(timezone=True), nullable=True, comment='创建时间（UTC）'),
        sa.ForeignKeyConstraint(['meeting_id'], ['mt_meeting.meeting_id'], ondelete='CASCADE'),
        sa.UniqueConstraint('create_by', 'idempotency_key', name='uk_mt_meeting_idem'),
        comment='建会幂等键映射表（按账号隔离，同键重试返回同一真实 meetingId）',
    )
    op.create_index('idx_mt_meeting_idem_meeting', 'mt_meeting_idempotency', ['meeting_id'])


def downgrade() -> None:
    op.drop_index('idx_mt_meeting_idem_meeting', table_name='mt_meeting_idempotency')
    op.drop_table('mt_meeting_idempotency')
