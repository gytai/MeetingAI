import asyncio
import os
from collections.abc import Iterable
from logging.config import fileConfig

from alembic import context
from alembic.migration import MigrationContext
from alembic.operations.ops import MigrationScript
from alembic.runtime.environment import NameFilterParentNames, NameFilterType
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

from config.database import Base, DataSourceRegistry, build_async_sqlalchemy_database_url
from config.env import DataBaseConfig
from utils.import_util import ImportUtil

# 判断vesrions目录是否存在，如果不存在则创建
alembic_veresions_path = 'alembic/versions'
if not os.path.exists(alembic_veresions_path):
    os.makedirs(alembic_veresions_path)


# 自动查找所有模型
found_models = ImportUtil.find_models(Base)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
alembic_config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if alembic_config.config_file_name is not None:
    fileConfig(alembic_config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata


def _default_source_url() -> str:
    """
    构建默认数据源的Alembic数据库连接URL

    :return: Alembic数据库连接URL
    """
    database_url = build_async_sqlalchemy_database_url(DataBaseConfig.default_source)
    return database_url.render_as_string(hide_password=False).replace('%', '%%')


ASYNC_SQLALCHEMY_DATABASE_URL = _default_source_url()

# other values from the config, defined by the needs of env.py,
alembic_config.set_main_option('sqlalchemy.url', ASYNC_SQLALCHEMY_DATABASE_URL)

# Alembic 版本表名与 version_num 长度
_VERSION_TABLE = 'alembic_version'
_VERSION_NUM_LENGTH = 64


def _ensure_version_table(connection: Connection) -> None:
    """
    确保 Alembic 版本表存在且 version_num 长度足够。

    Alembic 默认以 VARCHAR(32) 创建版本表，较长的 revision id（如
    0006_v02_planned_start_and_wecom_push）写入时会报 Data too long；MySQL 的 DDL
    又是非事务的，会出现「列已建好但版本号未记录」，重跑迁移即报重复列。
    这里在迁移前预建或加宽版本表，规避该问题。

    :param connection: 同步数据库连接
    """
    inspector = inspect(connection)
    if _VERSION_TABLE not in inspector.get_table_names():
        connection.execute(
            text(
                f'CREATE TABLE {_VERSION_TABLE} ('
                f'version_num VARCHAR({_VERSION_NUM_LENGTH}) NOT NULL, '
                f'PRIMARY KEY (version_num))'
            )
        )
        return

    column = next((item for item in inspector.get_columns(_VERSION_TABLE) if item['name'] == 'version_num'), None)
    length = getattr(column['type'], 'length', None) if column is not None else None
    if length is None or length >= _VERSION_NUM_LENGTH:
        return

    dialect = connection.dialect.name
    if dialect == 'mysql':
        statement = f'ALTER TABLE {_VERSION_TABLE} MODIFY version_num VARCHAR({_VERSION_NUM_LENGTH}) NOT NULL'
    elif dialect == 'postgresql':
        statement = f'ALTER TABLE {_VERSION_TABLE} ALTER COLUMN version_num TYPE VARCHAR({_VERSION_NUM_LENGTH})'
    else:
        # SQLite 等不支持在线改列类型，保留现状交由迁移自行处理
        return
    connection.execute(text(statement))


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = alembic_config.get_main_option('sqlalchemy.url')
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    def include_name(
        name: str | None,
        type_: NameFilterType,
        parent_names: NameFilterParentNames,
    ) -> bool:
        if type_ == 'table':
            return name in target_metadata.tables
        return True

    def process_revision_directives(
        context: MigrationContext,
        revision: str | Iterable[str | None] | Iterable[str],
        directives: list[MigrationScript],
    ) -> None:
        script = directives[0]

        # 检查所有操作集是否为空
        all_empty = all(ops.is_empty() for ops in script.upgrade_ops_list)

        if all_empty:
            # 如果没有实际变更，不生成迁移文件
            directives[:] = []
            print('❎️ 未检测到模型变更，不生成迁移文件')
        else:
            print('✅️ 检测到模型变更，生成迁移文件')

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        transaction_per_migration=True,
        include_name=include_name,
        process_revision_directives=process_revision_directives,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    connectable = DataSourceRegistry.get_async_engine(DataBaseConfig.db_default_source)

    async with connectable.connect() as connection:
        # 先预建/加宽版本表并提交，避免迁移中途因版本号写入失败而出现「结构已改、版本未记」
        await connection.run_sync(_ensure_version_table)
        await connection.commit()
        await connection.run_sync(do_run_migrations)

    await DataSourceRegistry.dispose_all()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
