"""推送通道与待办闭环单元测试的内存 SQLite 会话夹具。"""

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

import pytest_asyncio
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base
from module_admin.entity.do.config_do import SysConfig as _sys_config_model  # noqa: F401
from module_meeting.entity.do.meeting_do import (  # noqa: F401
    MtActionItem,
    MtActionReminder,
    MtMeeting,
    MtMinutes,
)

@compiles(LONGTEXT, 'sqlite')
def _compile_longtext_sqlite(type_, compiler, **kw):  # noqa: ANN001, ANN202
    """内存 SQLite 不支持 mysql.LONGTEXT，编译为 TEXT。"""
    return 'TEXT'


_TABLES = [
    _sys_config_model.__table__,
    MtMeeting.__table__,
    MtActionItem.__table__,
    MtActionReminder.__table__,
    MtMinutes.__table__,
]


@pytest_asyncio.fixture
async def data_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=_TABLES))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
