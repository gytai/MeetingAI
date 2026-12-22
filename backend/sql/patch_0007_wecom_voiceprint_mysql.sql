-- ============================================================================
-- 生产环境 MySQL 8.0 安全增量补丁脚本（对应 Alembic 0006 + 0007 企微全闭环与声纹建档）
--
-- 特点：
--   1. 完全幂等：不存在的列/表/配置/定时任务才会补齐，已存在的全部跳过；
--   2. 零删表、零清数据：绝不执行 DROP TABLE 或覆盖生产已有配置；
--   3. 同步推进 alembic_version 到 0007_wecom_closed_loop，避免后续 Alembic 迁移冲突。
--
-- 用法示例：
--   mysql -h <主机> -P 3306 -u <用户> -p <数据库名> < backend/sql/patch_0007_wecom_voiceprint_mysql.sql
-- ============================================================================

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- ----------------------------------------------------------------------------
-- 1. 临时辅助存储过程：仅当列不存在时执行 ALTER TABLE ADD COLUMN
-- ----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_meeting_add_col_if_missing;

DELIMITER $$
CREATE PROCEDURE sp_meeting_add_col_if_missing(
  IN p_table VARCHAR(64),
  IN p_col   VARCHAR(64),
  IN p_ddl   TEXT
)
BEGIN
  IF EXISTS (
    SELECT 1
    FROM INFORMATION_SCHEMA.TABLES
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = p_table
  ) AND NOT EXISTS (
    SELECT 1
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = p_table
      AND COLUMN_NAME = p_col
  ) THEN
    SET @sql_stmt = CONCAT('ALTER TABLE `', p_table, '` ADD COLUMN ', p_ddl);
    PREPARE stmt FROM @sql_stmt;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

-- ----------------------------------------------------------------------------
-- 2. 补齐 0006 增量列（兜底，已有则自动跳过）
-- ----------------------------------------------------------------------------
CALL sp_meeting_add_col_if_missing(
  'mt_meeting',
  'planned_start_time',
  "`planned_start_time` DATETIME(3) DEFAULT NULL COMMENT '计划开始时间（UTC，供会前提醒）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_minutes',
  'wecom_push_status',
  "`wecom_push_status` CHAR(1) NOT NULL DEFAULT '0' COMMENT '企微推送状态（0未推送 1已推送 2推送失败）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_minutes',
  'wecom_push_time',
  "`wecom_push_time` DATETIME(3) DEFAULT NULL COMMENT '最近一次推送企微时间（UTC）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_minutes',
  'wecom_push_message',
  "`wecom_push_message` VARCHAR(255) DEFAULT '' COMMENT '最近一次企微推送回执说明'"
);

-- ----------------------------------------------------------------------------
-- 3. 补齐 0007 增量列：mt_meeting & mt_action_item
-- ----------------------------------------------------------------------------
CALL sp_meeting_add_col_if_missing(
  'mt_meeting',
  'planned_end_time',
  "`planned_end_time` DATETIME(3) DEFAULT NULL COMMENT '计划结束时间（UTC，供企微日程同步）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_meeting',
  'location',
  "`location` VARCHAR(128) NOT NULL DEFAULT '' COMMENT '会议地点'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_meeting',
  'wecom_schedule_id',
  "`wecom_schedule_id` VARCHAR(128) NOT NULL DEFAULT '' COMMENT '企微日程ID（自建应用同步）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_meeting',
  'pre_remind_sent',
  "`pre_remind_sent` CHAR(1) NOT NULL DEFAULT '0' COMMENT '会前提醒已发标记（0未发 1已发）'"
);

CALL sp_meeting_add_col_if_missing(
  'mt_action_item',
  'wecom_userid',
  "`wecom_userid` VARCHAR(128) NOT NULL DEFAULT '' COMMENT '责任人企微 userid（精准私发）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_action_item',
  'wecom_card_task_id',
  "`wecom_card_task_id` VARCHAR(128) NOT NULL DEFAULT '' COMMENT '企微交互卡片唯一 task_id（回调定位待办）'"
);
CALL sp_meeting_add_col_if_missing(
  'mt_action_item',
  'completed_time',
  "`completed_time` DATETIME(3) DEFAULT NULL COMMENT '实际完成时间（UTC）'"
);

-- 清理临时存储过程
DROP PROCEDURE IF EXISTS sp_meeting_add_col_if_missing;

-- ----------------------------------------------------------------------------
-- 4. 补齐 0007 新增表（已有则自动跳过）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mt_wecom_user_bind (
  bind_id              BIGINT        NOT NULL AUTO_INCREMENT COMMENT '绑定ID',
  user_id              BIGINT        NOT NULL                COMMENT '系统用户ID（sys_user.user_id）',
  corp_id              VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '企业微信 CorpID',
  wecom_userid         VARCHAR(128)  NOT NULL                COMMENT '企微 userid（选人组件/OAuth 返回）',
  wecom_name           VARCHAR(64)   NOT NULL DEFAULT ''     COMMENT '企微显示姓名',
  avatar_url           VARCHAR(500)  NOT NULL DEFAULT ''     COMMENT '企微头像URL',
  dept_name            VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '企微部门名称',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '绑定时间（UTC）',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (bind_id),
  UNIQUE KEY uk_mt_wecom_bind_user (user_id),
  UNIQUE KEY uk_mt_wecom_bind_corp_userid (corp_id, wecom_userid),
  KEY idx_mt_wecom_bind_userid (wecom_userid)
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='企微自建应用用户绑定表';

CREATE TABLE IF NOT EXISTS mt_meeting_attendee (
  attendee_id          BIGINT        NOT NULL AUTO_INCREMENT COMMENT '参会人ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  user_id              BIGINT        DEFAULT NULL            COMMENT '系统用户ID（未绑定时为空）',
  wecom_userid         VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '企微 userid',
  display_name         VARCHAR(64)   NOT NULL DEFAULT ''     COMMENT '显示姓名',
  role                 VARCHAR(16)   NOT NULL DEFAULT 'attendee' COMMENT '角色（host/attendee/cc）',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '入库时间（UTC）',
  PRIMARY KEY (attendee_id),
  KEY idx_mt_attendee_meeting (meeting_id),
  KEY idx_mt_attendee_userid (wecom_userid),
  CONSTRAINT fk_mt_attendee_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会议参会人名册';

CREATE TABLE IF NOT EXISTS mt_user_voiceprint (
  voiceprint_id        BIGINT        NOT NULL AUTO_INCREMENT COMMENT '声纹ID',
  user_id              BIGINT        NOT NULL                COMMENT '系统用户ID',
  wecom_userid         VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '企微 userid',
  display_name         VARCHAR(64)   NOT NULL DEFAULT ''     COMMENT '显示姓名',
  embedding_json       JSON          DEFAULT NULL            COMMENT '归一化声纹向量（192 维 float 列表，或兜底维度）',
  sample_count         INT           NOT NULL DEFAULT 1      COMMENT '累计建档样本数',
  engine_version       VARCHAR(32)   NOT NULL DEFAULT 'campplus-v1' COMMENT '声纹引擎版本',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '建档时间（UTC）',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (voiceprint_id),
  UNIQUE KEY uk_mt_voiceprint_user (user_id),
  KEY idx_mt_voiceprint_userid (wecom_userid)
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='员工声纹档案';

-- ----------------------------------------------------------------------------
-- 5. 补齐企微与会前提醒默认 sys_config（仅补缺失项，不覆盖已有配置）
-- ----------------------------------------------------------------------------
INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-运行模式', 'meeting.wecom.mode', 'real', 'N', 'admin', UTC_TIMESTAMP(3), '仅保留真实企微开放平台 API 调用模式'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.mode');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-CorpID', 'meeting.wecom.corp_id', '', 'N', 'admin', UTC_TIMESTAMP(3), '企业微信 CorpID'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.corp_id');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-AgentID', 'meeting.wecom.agent_id', '', 'N', 'admin', UTC_TIMESTAMP(3), '自建应用 AgentID'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.agent_id');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-Secret', 'meeting.wecom.secret', '', 'N', 'admin', UTC_TIMESTAMP(3), '自建应用 Secret（敏感，接口脱敏返回）'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.secret');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-回调Token', 'meeting.wecom.callback_token', '', 'N', 'admin', UTC_TIMESTAMP(3), '回调 URL 验证 Token（敏感，接口脱敏返回）'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.callback_token');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-回调AESKey', 'meeting.wecom.callback_aes_key', '', 'N', 'admin', UTC_TIMESTAMP(3), '回调消息加解密 EncodingAESKey（敏感，接口脱敏返回）'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.callback_aes_key');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-应用访问基址', 'meeting.wecom.app_base_url', '', 'N', 'admin', UTC_TIMESTAMP(3), '会议室/纪要 H5 页面基址，用于卡片跳转'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.app_base_url');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '企微自建应用-文档导出开关', 'meeting.wecom.doc_export_enabled', '0', 'N', 'admin', UTC_TIMESTAMP(3), '1=开启企微文档导出 0=关闭（当前为占位实现）'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.wecom.doc_export_enabled');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '推送通道-企微投递方式', 'meeting.push.wecom.delivery_mode', 'webhook', 'N', 'admin', UTC_TIMESTAMP(3), 'webhook=仅群机器人 / app=仅自建应用精准私信 / both=群机器人+精准私信双路合并'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.push.wecom.delivery_mode');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '会前提醒-总开关', 'meeting.remind.upcoming.enabled', '1', 'N', 'admin', UTC_TIMESTAMP(3), '1=开启会前提醒 0=关闭'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.remind.upcoming.enabled');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '会前提醒-提前分钟数', 'meeting.remind.upcoming.lead_minutes', '10', 'N', 'admin', UTC_TIMESTAMP(3), '提前扫描提醒分钟数（1-120）'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.remind.upcoming.lead_minutes');

INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, create_time, remark)
SELECT '逾期待办催办-总开关', 'meeting.remind.overdue.enabled', '1', 'N', 'admin', UTC_TIMESTAMP(3), '1=开启逾期待办每日催办 0=关闭'
WHERE NOT EXISTS (SELECT 1 FROM sys_config WHERE config_key = 'meeting.remind.overdue.enabled');

-- ----------------------------------------------------------------------------
-- 6. 补齐会前提醒定时任务（仅当不存在同类 invoke_target 时插入）
-- ----------------------------------------------------------------------------
INSERT INTO sys_job (
  job_name, job_group, job_store, job_executor, invoke_target,
  job_args, job_kwargs, cron_expression, time_zone,
  misfire_grace_time, coalesce, max_instances, status,
  create_by, create_time, update_by, update_time, remark
)
SELECT
  '会前提醒推送', 'meeting', 'default', 'default', 'module_meeting.jobs.remind_upcoming_meetings',
  '[]', '{}', '0 */1 * * * ?', 'Asia/Shanghai',
  60, true, 1, '0',
  'admin', UTC_TIMESTAMP(3), '', NULL,
  '每分钟扫描 15 分钟内即将开始的会议，幂等发送企微会前提醒卡片（pre_remind_sent 防重）'
WHERE NOT EXISTS (
  SELECT 1 FROM sys_job WHERE invoke_target = 'module_meeting.jobs.remind_upcoming_meetings'
);

-- ----------------------------------------------------------------------------
-- 7. 同步 Alembic 版本号到 0007_wecom_closed_loop
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alembic_version (
  version_num VARCHAR(64) NOT NULL,
  PRIMARY KEY (version_num)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DELETE FROM alembic_version;
INSERT INTO alembic_version (version_num) VALUES ('0007_wecom_closed_loop');

-- ----------------------------------------------------------------------------
-- 8. 执行后自检输出
-- ----------------------------------------------------------------------------
SELECT version_num AS current_alembic_version FROM alembic_version;
SELECT TABLE_NAME
FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_SCHEMA = DATABASE()
  AND TABLE_NAME IN ('mt_wecom_user_bind', 'mt_meeting_attendee', 'mt_user_voiceprint')
ORDER BY TABLE_NAME;
