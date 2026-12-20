"""P0 待办闭环：mt_meeting 加系列归属字段，新建催办记录表 mt_action_reminder。

Revision ID: 0001_p0_push
Revises:
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0001_p0_push'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'mt_meeting',
        sa.Column('series_key', sa.String(length=64), nullable=True, comment='会议系列归属键（同系列复盘带出未完成待办）'),
    )
    op.create_table(
        'mt_action_reminder',
        sa.Column(
            'reminder_id',
            sa.BigInteger().with_variant(sa.Integer, 'sqlite'),
            primary_key=True,
            autoincrement=True,
            comment='催办记录ID',
        ),
        sa.Column('action_id', sa.BigInteger(), nullable=False, comment='待办ID'),
        sa.Column('channel', sa.String(length=16), nullable=False, comment='推送通道（feishu/wecom）'),
        sa.Column('target', sa.String(length=128), nullable=True, comment='推送目标标识（msgId/mode）'),
        sa.Column('remind_status', sa.CHAR(length=1), nullable=False, comment='催办结果（1已发送 2失败）'),
        sa.Column('error_msg', sa.String(length=500), nullable=True, comment='失败原因'),
        sa.Column('create_time', sa.DateTime(timezone=True), nullable=True, comment='催办时间（UTC）'),
        sa.ForeignKeyConstraint(['action_id'], ['mt_action_item.action_id'], ondelete='CASCADE'),
        comment='会议待办催办记录表',
    )
    op.create_index('idx_mt_reminder_action', 'mt_action_reminder', ['action_id'])


def downgrade() -> None:
    op.drop_index('idx_mt_reminder_action', table_name='mt_action_reminder')
    op.drop_table('mt_action_reminder')
    op.drop_column('mt_meeting', 'series_key')