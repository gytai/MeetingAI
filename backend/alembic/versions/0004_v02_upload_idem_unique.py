"""
v0.2 桌面客户端分片上传：mt_upload_session 幂等键改为账号内唯一约束。

原 idx_mt_upload_idem 是普通索引，并发同键 init 会产生两个 uploadId；
改为 (create_by, idempotency_key) 唯一约束后由数据库拦截并发冲突，服务层捕获后回读已提交会话。
MySQL 唯一约束允许多个 NULL，未带幂等键的会话不受影响。

Revision ID: 0004_v02_upload_idem_unique
Revises: 0003_v02_meeting_idem
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0004_v02_upload_idem_unique'
down_revision: str | None = '0003_v02_meeting_idem'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index('idx_mt_upload_idem', table_name='mt_upload_session')
    op.create_unique_constraint('uk_mt_upload_idem', 'mt_upload_session', ['create_by', 'idempotency_key'])


def downgrade() -> None:
    op.drop_constraint('uk_mt_upload_idem', 'mt_upload_session', type_='unique')
    op.create_index('idx_mt_upload_idem', 'mt_upload_session', ['create_by', 'idempotency_key'])
