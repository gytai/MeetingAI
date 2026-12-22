"""
v0.2 会议归属收紧后的存量数据回填。

背景：整文件与分片上传都收紧为「仅会议创建者或主持人可写」（MEETING_ACCESS_DENIED）。
存量会议若 create_by 为空，会对所有人（含原创建者）拒绝写入。

回填规则：
- create_by 为空且 update_by 非空 → 用 update_by 回填（最后一次维护者视为归属人）；
- create_by 与 update_by 都为空 → **不做猜测**，保持为空，由运维按部署文档手工指定归属，
  否则该会议对任何账号都不可写入录音。

Revision ID: 0005_v02_meeting_owner_backfill
Revises: 0004_v02_upload_idem_unique
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0005_v02_meeting_owner_backfill'
down_revision: str | None = '0004_v02_upload_idem_unique'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE mt_meeting
        SET create_by = update_by
        WHERE (create_by IS NULL OR create_by = '')
          AND update_by IS NOT NULL
          AND update_by <> ''
        """
    )


def downgrade() -> None:
    # 回填不可逆：无法区分哪些 create_by 是本次回填写入的，保持幂等不做还原
    pass
