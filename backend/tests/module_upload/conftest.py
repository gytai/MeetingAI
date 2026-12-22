"""分片上传单元测试的内存 SQLite 会话夹具与录音临时目录夹具。"""

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path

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

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base
from config.env import UploadConfig
from module_meeting.entity.do.meeting_do import (
    MtMeeting,
    MtMeetingIdempotency,
    MtMeetingRecording,
    MtUploadChunk,
    MtUploadSession,
)

_TABLES = [
    MtMeeting.__table__,
    MtMeetingIdempotency.__table__,
    MtMeetingRecording.__table__,
    MtUploadSession.__table__,
    MtUploadChunk.__table__,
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


@pytest.fixture
def upload_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """把录音私有目录指到 tmp_path，分片与合并文件都落在测试目录内。"""
    monkeypatch.setattr(UploadConfig, 'PRIVATE_UPLOAD_PATH', str(tmp_path))
    return tmp_path
