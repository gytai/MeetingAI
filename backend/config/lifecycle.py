from typing import Literal

from config.database import Base, DataSourceRegistry
from utils.log_util import logger


async def init_create_table(
    *,
    stage: Literal['platform', 'plugin_entities'] = 'platform',
    log_success_enabled: bool = True,
) -> None:
    """
    在默认数据源中初始化平台数据库元数据。

    :param stage: 建表阶段
    :param log_success_enabled: 是否输出阶段成功摘要
    """
    if log_success_enabled:
        message = '🔎 初始化平台数据库元数据...' if stage == 'platform' else '🔎 同步插件实体表...'
        logger.bind(database_init_stage=stage).info(message)
    async with DataSourceRegistry.connection() as connection:
        # 签名制品的数据结构只能由维护迁移准备，普通 worker 不隐式补建其表。
        artifact_tables = [table for table in Base.metadata.tables.values() if table.info.get('plugin_artifact')]
        if artifact_tables:
            tables = [table for table in Base.metadata.tables.values() if not table.info.get('plugin_artifact')]
            await connection.run_sync(Base.metadata.create_all, tables=tables)
        else:
            await connection.run_sync(Base.metadata.create_all)
    if log_success_enabled:
        message = '✅️ 平台数据库元数据初始化完成' if stage == 'platform' else '✅️ 插件实体表同步完成'
        logger.bind(database_init_stage=stage).info(message)


async def repair_missing_identity_subjects() -> int:
    """
    启动时幂等补齐缺失统一认证主体映射（sys_identity_subject）的存量用户。

    :return: 本次补齐的统一认证主体映射数量
    """
    from module_identity.service.identity_service import IdentitySubjectService  # noqa: PLC0415

    async with DataSourceRegistry.session() as db:
        repaired = await IdentitySubjectService.repair_missing_subjects(
            db,
            create_by='startup-backfill',
        )
        if repaired:
            await db.commit()
            logger.info(f'🔧 已自动补齐 {len(repaired)} 个缺失的统一认证主体映射')
        return len(repaired)


async def sync_wecom_oauth_usernames() -> int:
    """
    启动时幂等同步历史企微免登账号：将 wecom_* 账号名改为工号，并为空密码账号补齐默认密码。

    :return: 本次同步更新的账号记录总数
    """
    from module_wecom.auth_service import WeComAuthService  # noqa: PLC0415

    async with DataSourceRegistry.session() as db:
        renamed = await WeComAuthService.sync_legacy_usernames(db)
        pwd_filled = await WeComAuthService.backfill_empty_passwords(db)
        if renamed or pwd_filled:
            await db.commit()
            if renamed:
                logger.info(f'🔧 已自动将 {renamed} 个企微免登历史账号名同步为工号')
            if pwd_filled:
                logger.info(f'🔧 已自动为 {pwd_filled} 个企微免登历史账号补齐默认密码')
        return renamed + pwd_filled
