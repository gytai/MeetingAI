"""企业微信方案 1 全闭环单元测试的内存 SQLite 会话夹具。"""

import json
import os
from collections.abc import AsyncIterator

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

import pytest_asyncio  # noqa: E402
from sqlalchemy import Integer, MetaData  # noqa: E402
from sqlalchemy.dialects.mysql import LONGTEXT  # noqa: E402
from sqlalchemy.ext.compiler import compiles  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from config.database import Base  # noqa: E402
from module_admin.entity.do.config_do import SysConfig as _sys_config_model  # noqa: E402,F401
from module_admin.entity.do.user_do import SysUser, SysUserRole  # noqa: E402,F401
from module_identity.entity.do.identity_subject_do import SysIdentitySubject  # noqa: E402,F401
from module_identity.entity.do.oauth_audit_do import SysOAuthAuditLog  # noqa: E402,F401
from module_identity.entity.do.oauth_client_do import SysOAuthClient  # noqa: E402,F401
from module_identity.entity.do.oauth_grant_do import SysOAuthGrant, SysOAuthRefreshToken, SysSsoSession  # noqa: E402,F401
from module_meeting.entity.do.meeting_do import (  # noqa: E402,F401
    MtActionItem,
    MtActionReminder,
    MtMeeting,
    MtMeetingAttendee,
    MtMinutes,
    MtUserVoiceprint,
    MtWeComUserBind,
)


@compiles(LONGTEXT, 'sqlite')
def _compile_longtext_sqlite(type_, compiler, **kw):  # noqa: ANN001, ANN202
    return 'TEXT'


_MODELS = [
    _sys_config_model,
    SysUser,
    SysUserRole,
    SysIdentitySubject,
    SysOAuthClient,
    SysOAuthGrant,
    SysSsoSession,
    SysOAuthRefreshToken,
    SysOAuthAuditLog,
    MtMeeting,
    MtActionItem,
    MtActionReminder,
    MtMinutes,
    MtMeetingAttendee,
    MtWeComUserBind,
    MtUserVoiceprint,
]


def _build_tables() -> MetaData:
    """重建表元数据：SQLite 下 BigInteger 主键改为 Integer 以便自增。"""
    tables = MetaData()
    for model in _MODELS:
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    # sys_user.user_id 与 sys_identity_subject.identity_id 等在 SQLite 下需自增主键
    tables.tables['sys_user'].c.user_id.type = Integer()
    tables.tables['sys_identity_subject'].c.identity_id.type = Integer()
    return tables


@pytest_asyncio.fixture
async def data_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    tables = _build_tables()
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
