from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import Column, Integer, MetaData, Table

from config.database import Base
from config.lifecycle import init_create_table, repair_missing_identity_subjects, sync_wecom_oauth_usernames


@pytest.mark.asyncio
async def test_init_create_table_uses_registry_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """使用注册表连接初始化建表。"""
    connection = SimpleNamespace(run_sync=AsyncMock())

    @asynccontextmanager
    async def connection_context() -> AsyncGenerator[object, None]:
        """
        为生命周期测试提供受控连接。

        :yield: 当前操作使用的连接
        """
        yield connection

    registry = SimpleNamespace(connection=connection_context)
    monkeypatch.setattr('config.lifecycle.DataSourceRegistry', registry)

    await init_create_table(log_success_enabled=False)

    connection.run_sync.assert_awaited_once_with(Base.metadata.create_all)


@pytest.mark.asyncio
async def test_startup_excludes_artifact_tables_from_implicit_schema_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    """启动时从隐式建表清单排除产物表。"""
    metadata = MetaData()
    platform_table = Table('platform', metadata, Column('id', Integer, primary_key=True, comment='平台记录标识'))
    Table(
        'signed_plugin_data',
        metadata,
        Column('id', Integer, primary_key=True, comment='插件记录标识'),
        info={'plugin_artifact': 'demo'},
    )
    connection = SimpleNamespace(run_sync=AsyncMock())

    @asynccontextmanager
    async def connection_context() -> AsyncGenerator[object, None]:
        """
        为生命周期测试提供受控连接。

        :yield: 当前操作使用的连接
        """
        yield connection

    monkeypatch.setattr('config.lifecycle.DataSourceRegistry', SimpleNamespace(connection=connection_context))
    monkeypatch.setattr('config.lifecycle.Base', SimpleNamespace(metadata=metadata))
    await init_create_table(stage='plugin_entities', log_success_enabled=False)
    connection.run_sync.assert_awaited_once_with(metadata.create_all, tables=[platform_table])


@pytest.mark.asyncio
async def test_repair_missing_identity_subjects_commits_when_repaired(monkeypatch: pytest.MonkeyPatch) -> None:
    """启动补齐发现缺失主体映射时应提交事务并返回补齐数量。"""
    db = SimpleNamespace(commit=AsyncMock())

    @asynccontextmanager
    async def session_context() -> AsyncGenerator[object, None]:
        """
        为测试提供受控数据库会话。

        :yield: 受控数据库会话
        """
        yield db

    repaired_rows = [object(), object()]
    repair_mock = AsyncMock(return_value=repaired_rows)
    monkeypatch.setattr('config.lifecycle.DataSourceRegistry', SimpleNamespace(session=session_context))
    monkeypatch.setattr(
        'module_identity.service.identity_service.IdentitySubjectService.repair_missing_subjects',
        repair_mock,
    )

    count = await repair_missing_identity_subjects()

    assert count == len(repaired_rows)
    repair_mock.assert_awaited_once_with(db, create_by='startup-backfill')
    db.commit.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_sync_wecom_oauth_usernames_commits_when_updated(monkeypatch: pytest.MonkeyPatch) -> None:
    """启动同步历史企微账号名时发现变更应提交事务并返回数量。"""
    db = SimpleNamespace(commit=AsyncMock())

    @asynccontextmanager
    async def session_context() -> AsyncGenerator[object, None]:
        """
        为测试提供受控数据库会话。

        :yield: 受控数据库会话
        """
        yield db

    sync_mock = AsyncMock(return_value=1)
    pwd_mock = AsyncMock(return_value=1)
    monkeypatch.setattr('config.lifecycle.DataSourceRegistry', SimpleNamespace(session=session_context))
    monkeypatch.setattr('module_wecom.auth_service.WeComAuthService.sync_legacy_usernames', sync_mock)
    monkeypatch.setattr('module_wecom.auth_service.WeComAuthService.backfill_empty_passwords', pwd_mock)

    count = await sync_wecom_oauth_usernames()

    expected_count = 2
    assert count == expected_count
    sync_mock.assert_awaited_once_with(db)
    pwd_mock.assert_awaited_once_with(db)
    db.commit.assert_awaited_once_with()
