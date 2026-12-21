"""
v0.2 桌面客户端分片上传：新增 mt_upload_session 会话表与 mt_upload_chunk 分片表。

Revision ID: 0002_v02_upload
Revises: 0001_p0_push
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0002_v02_upload'
down_revision: str | None = '0001_p0_push'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'mt_upload_session',
        sa.Column('upload_id', sa.String(length=64), primary_key=True, comment='上传会话ID（upl_前缀）'),
        sa.Column('meeting_id', sa.BigInteger(), nullable=False, comment='会议ID'),
        sa.Column(
            'local_recording_id',
            sa.String(length=128),
            nullable=False,
            server_default="''",
            comment='客户端本地录音ID（幂等身份之一）',
        ),
        sa.Column(
            'file_name', sa.String(length=255), nullable=False, server_default="''", comment='原始文件名'
        ),
        sa.Column(
            'content_type',
            sa.String(length=64),
            nullable=False,
            server_default="'audio/wav'",
            comment='规范化MIME类型',
        ),
        sa.Column('file_size', sa.BigInteger(), nullable=False, server_default='0', comment='文件总字节数'),
        sa.Column('file_sha256', sa.String(length=64), nullable=True, comment='整文件SHA-256（可选，complete 时校验）'),
        sa.Column(
            'chunk_size',
            sa.Integer(),
            nullable=False,
            server_default='4194304',
            comment='分片大小（字节，默认4MB）',
        ),
        sa.Column(
            'total_chunks', sa.Integer(), nullable=False, server_default='0', comment='总分片数 ceil(fileSize/4MB)'
        ),
        sa.Column(
            'received_bytes', sa.BigInteger(), nullable=False, server_default='0', comment='已收分片字节数'
        ),
        sa.Column(
            'status',
            sa.String(length=16),
            nullable=False,
            server_default="'uploading'",
            comment='会话状态（uploading上传中 / completed已完成 / aborted已中止）',
        ),
        sa.Column(
            'idempotency_key',
            sa.String(length=128),
            nullable=True,
            comment='客户端 X-Idempotency-Key（同账号内唯一复用会话）',
        ),
        sa.Column(
            'transcription_job_id',
            sa.String(length=64),
            nullable=True,
            comment='唯一转写触发记录ID（首次 complete 生成，重复 complete 复用）',
        ),
        sa.Column(
            'recording_id', sa.BigInteger(), nullable=True, comment='complete 合并后生成的录音段ID'
        ),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True, comment='会话过期时间（UTC）'),
        sa.Column('create_by', sa.String(length=64), nullable=True, server_default="''", comment='创建者'),
        sa.Column('create_time', sa.DateTime(timezone=True), nullable=True, comment='创建时间（UTC）'),
        sa.Column('update_by', sa.String(length=64), nullable=True, server_default="''", comment='更新者'),
        sa.Column('update_time', sa.DateTime(timezone=True), nullable=True, comment='更新时间（UTC）'),
        sa.ForeignKeyConstraint(['meeting_id'], ['mt_meeting.meeting_id'], ondelete='CASCADE'),
        comment='桌面客户端分片上传会话表',
    )
    op.create_index('idx_mt_upload_meeting_status', 'mt_upload_session', ['meeting_id', 'status'])
    op.create_index('idx_mt_upload_idem', 'mt_upload_session', ['create_by', 'idempotency_key'])

    op.create_table(
        'mt_upload_chunk',
        sa.Column(
            'chunk_id',
            sa.BigInteger().with_variant(sa.Integer, 'sqlite'),
            primary_key=True,
            autoincrement=True,
            comment='分片记录ID',
        ),
        sa.Column('upload_id', sa.String(length=64), nullable=False, comment='上传会话ID'),
        sa.Column('seq', sa.Integer(), nullable=False, comment='分片序号（0 起连续）'),
        sa.Column('size', sa.BigInteger(), nullable=False, server_default='0', comment='分片字节数'),
        sa.Column(
            'sha256', sa.String(length=64), nullable=False, server_default="''", comment='分片内容SHA-256（小写hex）'
        ),
        sa.Column(
            'storage_path', sa.String(length=500), nullable=False, server_default="''", comment='分片字节服务端相对存储路径'
        ),
        sa.Column('create_time', sa.DateTime(timezone=True), nullable=True, comment='入库时间（UTC）'),
        sa.ForeignKeyConstraint(['upload_id'], ['mt_upload_session.upload_id'], ondelete='CASCADE'),
        sa.UniqueConstraint('upload_id', 'seq', name='uk_mt_upload_chunk_seq'),
        comment='分片上传分片表（按 uploadId+seq 唯一）',
    )


def downgrade() -> None:
    op.drop_table('mt_upload_chunk')
    op.drop_index('idx_mt_upload_idem', table_name='mt_upload_session')
    op.drop_index('idx_mt_upload_meeting_status', table_name='mt_upload_session')
    op.drop_table('mt_upload_session')
