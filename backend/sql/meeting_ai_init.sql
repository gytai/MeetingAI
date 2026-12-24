-- ============================================================================
-- “小美同学”实时智能会议助手 —— 完整 MySQL 8.0 建表与初始化脚本
-- 兼容 RuoYi-FastAPI 2.0 规范（UTC datetime(3)、InnoDB、utf8mb4）
-- 执行前提：已导入 backend/sql/ruoyi-fastapi.sql
-- ============================================================================

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- ----------------------------
-- 1. 会议主表 (mt_meeting)
-- ----------------------------
DROP TABLE IF EXISTS mt_meeting_recording;
DROP TABLE IF EXISTS mt_action_item;
DROP TABLE IF EXISTS mt_minutes;
DROP TABLE IF EXISTS mt_qa_log;
DROP TABLE IF EXISTS mt_insight;
DROP TABLE IF EXISTS mt_transcript;
DROP TABLE IF EXISTS mt_meeting_attendee;
DROP TABLE IF EXISTS mt_wecom_user_bind;
DROP TABLE IF EXISTS mt_user_voiceprint;
DROP TABLE IF EXISTS mt_meeting;

CREATE TABLE mt_meeting (
  meeting_id           BIGINT        NOT NULL AUTO_INCREMENT COMMENT '会议ID',
  title                VARCHAR(128)  NOT NULL                COMMENT '会议主题',
  description          VARCHAR(500)  DEFAULT ''              COMMENT '会议背景/议程说明',
  context_rules        TEXT          DEFAULT NULL            COMMENT '会前预设规则/预算红线/参考资料摘要（供慢脑挑错对照）',
  status               CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '会议状态（0未开始 1进行中 2已结束 3纪要已生成）',
  wake_word            VARCHAR(32)   NOT NULL DEFAULT '小美同学' COMMENT '语音唤醒词',
  interject_mode       CHAR(1)       NOT NULL DEFAULT '2'    COMMENT '插话策略（0关闭主动提醒 1仅弹窗卡片 2允许主动语音插话）',
  severity_threshold   TINYINT       NOT NULL DEFAULT 8      COMMENT '主动语音插话最低严重度门槛（1-10，默认8）',
  cooldown_seconds     INT           NOT NULL DEFAULT 180    COMMENT '主动语音插话冷却时间（秒，默认180）',
  feishu_chat_id       VARCHAR(128)  DEFAULT ''              COMMENT '关联飞书群ID（用于散会推送纪要卡片）',
  feishu_chat_name     VARCHAR(128)  DEFAULT ''              COMMENT '关联飞书群名称',
  host_user_id         BIGINT        DEFAULT NULL            COMMENT '主持人用户ID（关联 sys_user.user_id）',
  host_user_name       VARCHAR(64)   DEFAULT ''              COMMENT '主持人昵称/姓名快照',
  dept_id              BIGINT        DEFAULT NULL            COMMENT '归属部门ID（关联 sys_dept.dept_id）',
  rolling_summary      TEXT          DEFAULT NULL            COMMENT '慢思考脑维护的最新滚动摘要快照',
  audio_file_path      VARCHAR(500)  DEFAULT ''              COMMENT '完整录音存储路径（供会后离线精校）',
  start_time           DATETIME(3)   DEFAULT NULL            COMMENT '实际开始时间（UTC）',
  end_time             DATETIME(3)   DEFAULT NULL            COMMENT '实际结束时间（UTC）',
  planned_start_time   DATETIME(3)   DEFAULT NULL            COMMENT '计划开始时间（UTC，供会前提醒）',
  del_flag             CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '删除标志（0存在 2删除）',
  create_by            VARCHAR(64)   DEFAULT ''              COMMENT '创建者',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '创建时间（UTC）',
  update_by            VARCHAR(64)   DEFAULT ''              COMMENT '更新者',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  remark               VARCHAR(500)  DEFAULT NULL            COMMENT '备注',
  series_key           VARCHAR(64)   DEFAULT ''              COMMENT '会议系列归属键（同系列复盘带出未完成待办）',
  planned_end_time     DATETIME(3)   DEFAULT NULL            COMMENT '计划结束时间（UTC，供企微日程同步）',
  location             VARCHAR(128)  DEFAULT ''              COMMENT '会议地点',
  wecom_schedule_id    VARCHAR(128)  DEFAULT ''              COMMENT '企微日程ID（自建应用同步）',
  pre_remind_sent      CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '会前提醒已发标记（0未发 1已发）',
  PRIMARY KEY (meeting_id),
  KEY idx_mt_meeting_status_time (status, create_time),
  KEY idx_mt_meeting_host (host_user_id),
  KEY idx_mt_meeting_del (del_flag)
) ENGINE=InnoDB AUTO_INCREMENT=1000 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='智能会议主表';

-- ----------------------------
-- 2. 会议逐字稿表 (mt_transcript)
-- ----------------------------
CREATE TABLE mt_transcript (
  transcript_id        BIGINT        NOT NULL AUTO_INCREMENT COMMENT '逐字稿ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  seq_no               INT           NOT NULL DEFAULT 0      COMMENT '会议内递增序号',
  speaker_label        VARCHAR(64)   NOT NULL DEFAULT 'Speaker_1' COMMENT '说话人标签（如 Speaker_1 / 张三）',
  content              TEXT          NOT NULL                COMMENT '转写文本内容',
  start_ms             INT           NOT NULL DEFAULT 0      COMMENT '相对会议开始起始毫秒',
  end_ms               INT           NOT NULL DEFAULT 0      COMMENT '相对会议开始结束毫秒',
  is_final             TINYINT(1)    NOT NULL DEFAULT 1      COMMENT '是否最终定稿句（0临时识别 1已定稿）',
  source_type          VARCHAR(16)   NOT NULL DEFAULT 'realtime' COMMENT '来源（realtime实时流 / offline离线精校 / simulated模拟演示）',
  confidence           DECIMAL(5,4)  DEFAULT NULL            COMMENT 'ASR 识别置信度（0.0000-1.0000）',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '入库时间（UTC）',
  PRIMARY KEY (transcript_id),
  KEY idx_mt_transcript_meeting_seq (meeting_id, seq_no),
  KEY idx_mt_transcript_meeting_time (meeting_id, start_ms),
  CONSTRAINT fk_mt_transcript_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会议实时与精校逐字稿表';

-- ----------------------------
-- 3. 慢思考脑主动观点/挑错预警表 (mt_insight)
-- ----------------------------
CREATE TABLE mt_insight (
  insight_id           BIGINT        NOT NULL AUTO_INCREMENT COMMENT '观点ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  category             VARCHAR(32)   NOT NULL                COMMENT '类型（logic_conflict逻辑冲突 / data_anomaly数据异常 / schedule_conflict排期冲突 / missing_risk遗漏风险 / rule_violation违背预设规则 / factual_error常识事实错误 / summary阶段摘要）',
  severity             TINYINT       NOT NULL DEFAULT 5      COMMENT '严重度/不合理置信度打分（1-10）',
  title                VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '观点简短标题',
  content              TEXT          NOT NULL                COMMENT '小美的完整分析与建议',
  spoken_script        VARCHAR(500)  DEFAULT ''              COMMENT '用于温和语音插话的精简口播话术（<=60字）',
  trigger_quote        VARCHAR(500)  DEFAULT ''              COMMENT '触发该提醒的会议原话摘录',
  notify_type          CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '触达方式（0仅侧边栏 1弹窗+举手动画 2主动语音插话）',
  user_feedback        CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '参会人反馈（0未处理 1已采纳 2已忽略）',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '生成时间（UTC）',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '反馈更新时间（UTC）',
  PRIMARY KEY (insight_id),
  KEY idx_mt_insight_meeting_sev (meeting_id, severity),
  KEY idx_mt_insight_meeting_cat (meeting_id, category),
  CONSTRAINT fk_mt_insight_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='慢思考脑主动观点与合理性预警表';

-- ----------------------------
-- 4. 前台快对话问答记录表 (mt_qa_log)
-- ----------------------------
CREATE TABLE mt_qa_log (
  qa_id                BIGINT        NOT NULL AUTO_INCREMENT COMMENT '问答记录ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  turn_id              VARCHAR(64)   NOT NULL DEFAULT ''     COMMENT '本轮对话唯一标识（与WS协议关联）',
  input_type           VARCHAR(16)   NOT NULL DEFAULT 'voice' COMMENT '触发方式（voice语音唤醒 / followup追问 / text文字提问 / quick_summary快捷总结）',
  asker_label          VARCHAR(64)   DEFAULT '参会人'         COMMENT '提问人标签',
  question             TEXT          NOT NULL                COMMENT '参会人提问原文',
  full_answer          TEXT          NOT NULL                COMMENT '大模型完整生成的回答内容',
  spoken_answer        TEXT          NOT NULL                COMMENT '实际播报给参会人的回答（被打断时仅保留已播报前缀）',
  was_interrupted      TINYINT(1)    NOT NULL DEFAULT 0      COMMENT '是否被人类语音/按钮打断（0否 1是）',
  interrupted_char_idx INT           DEFAULT NULL            COMMENT '被打断时已播报字符偏移量',
  interrupted_audio_ms INT           DEFAULT NULL            COMMENT '被打断时前端已播放音频毫秒数',
  first_token_ms       INT           DEFAULT NULL            COMMENT '首字响应延迟（毫秒）',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '提问时间（UTC）',
  PRIMARY KEY (qa_id),
  KEY idx_mt_qa_meeting_time (meeting_id, create_time),
  KEY idx_mt_qa_turn (turn_id),
  CONSTRAINT fk_mt_qa_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='小美前台快对话问答与打断记录表';

-- ----------------------------
-- 5. 结构化会议纪要表 (mt_minutes)
-- ----------------------------
CREATE TABLE mt_minutes (
  minutes_id           BIGINT        NOT NULL AUTO_INCREMENT COMMENT '纪要ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  version              INT           NOT NULL DEFAULT 1      COMMENT '版本号（从1递增，支持人工二次编辑保留历史）',
  summary_md           LONGTEXT      NOT NULL                COMMENT '结构化会议纪要 Markdown 正文',
  structured_json      JSON          DEFAULT NULL            COMMENT '结构化摘要JSON（议题、结论、分歧、风险、参会人）',
  feishu_doc_token     VARCHAR(128)  DEFAULT ''              COMMENT '同步后的飞书云文档 document_id',
  feishu_doc_url       VARCHAR(500)  DEFAULT ''              COMMENT '同步后的飞书云文档访问链接',
  feishu_msg_id        VARCHAR(128)  DEFAULT ''              COMMENT '推送飞书群卡片后的 message_id',
  push_status          CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '飞书同步状态（0未推送 1已推飞书 2推送失败）',
  push_time            DATETIME(3)   DEFAULT NULL            COMMENT '最近一次推送飞书时间（UTC）',
  wecom_push_status    CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '企微推送状态（0未推送 1已推送 2推送失败）',
  wecom_push_time      DATETIME(3)   DEFAULT NULL            COMMENT '最近一次推送企微时间（UTC）',
  wecom_push_message   VARCHAR(255)  DEFAULT ''              COMMENT '最近一次企微推送回执说明',
  create_by            VARCHAR(64)   DEFAULT ''              COMMENT '创建/生成者',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '创建时间（UTC）',
  update_by            VARCHAR(64)   DEFAULT ''              COMMENT '修改者',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (minutes_id),
  UNIQUE KEY uk_mt_minutes_meeting_ver (meeting_id, version),
  KEY idx_mt_minutes_push (push_status),
  CONSTRAINT fk_mt_minutes_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='结构化会议纪要多版本表';

-- ----------------------------
-- 6. 会议行动项/待办任务表 (mt_action_item)
-- ----------------------------
CREATE TABLE mt_action_item (
  action_id            BIGINT        NOT NULL AUTO_INCREMENT COMMENT '待办ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  minutes_id           BIGINT        DEFAULT NULL            COMMENT '关联纪要版本ID',
  task_title           VARCHAR(255)  NOT NULL                COMMENT '待办事项标题/内容',
  task_detail          VARCHAR(1000) DEFAULT ''              COMMENT '待办补充说明与验收标准',
  assignee_name        VARCHAR(64)   DEFAULT ''              COMMENT '负责人姓名',
  assignee_user_id     BIGINT        DEFAULT NULL            COMMENT '负责人系统用户ID（关联 sys_user）',
  feishu_open_id       VARCHAR(128)  DEFAULT ''              COMMENT '负责人飞书 OpenID',
  priority             CHAR(1)       NOT NULL DEFAULT '2'    COMMENT '优先级（1高 2中 3低）',
  due_date             DATE          DEFAULT NULL            COMMENT '截止日期',
  feishu_task_guid     VARCHAR(128)  DEFAULT ''              COMMENT '同步后的飞书任务 GUID',
  wecom_userid         VARCHAR(128)  DEFAULT ''              COMMENT '责任人企微 userid（精准私发）',
  wecom_card_task_id   VARCHAR(128)  DEFAULT ''              COMMENT '企微交互卡片唯一 task_id（回调定位待办）',
  completed_time       DATETIME(3)   DEFAULT NULL            COMMENT '实际完成时间（UTC）',
  status               CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '待办状态（0待处理 1进行中 2已完成 3已取消）',
  create_by            VARCHAR(64)   DEFAULT ''              COMMENT '创建者',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '创建时间（UTC）',
  update_by            VARCHAR(64)   DEFAULT ''              COMMENT '更新者',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (action_id),
  KEY idx_mt_action_meeting_status (meeting_id, status),
  KEY idx_mt_action_assignee (assignee_user_id),
  CONSTRAINT fk_mt_action_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会议行动项与飞书待办表';

-- ----------------------------
-- 6.1 会议录音段表 (mt_meeting_recording)
-- ----------------------------
CREATE TABLE mt_meeting_recording (
  recording_id         BIGINT        NOT NULL AUTO_INCREMENT COMMENT '录音ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  title                VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '录音段名称',
  source_type          VARCHAR(24)   NOT NULL DEFAULT 'online_recording' COMMENT '来源（online_recording在线录音 / offline_import离线导入）',
  file_name            VARCHAR(255)  NOT NULL DEFAULT ''     COMMENT '原始文件名',
  file_path            VARCHAR(500)  NOT NULL DEFAULT ''     COMMENT '服务端相对存储路径',
  file_size            BIGINT        NOT NULL DEFAULT 0      COMMENT '文件大小（字节）',
  mime_type            VARCHAR(64)   NOT NULL DEFAULT 'audio/wav' COMMENT 'MIME类型',
  duration_ms          INT           NOT NULL DEFAULT 0      COMMENT '音频时长（毫秒）',
  transcribe_status    VARCHAR(16)   NOT NULL DEFAULT 'pending' COMMENT '转写状态（pending待转写 / transcribing转写中 / completed已转写 / failed失败）',
  transcribe_error     VARCHAR(500)  DEFAULT ''              COMMENT '转写失败原因',
  transcript_count     INT           NOT NULL DEFAULT 0      COMMENT '本段录音转写产出句数',
  transcribed_at       DATETIME(3)   DEFAULT NULL            COMMENT '最近一次转写完成时间（UTC）',
  del_flag             CHAR(1)       NOT NULL DEFAULT '0'    COMMENT '删除标志（0存在 2删除）',
  create_by            VARCHAR(64)   DEFAULT ''              COMMENT '创建者',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '创建时间（UTC）',
  update_by            VARCHAR(64)   DEFAULT ''              COMMENT '更新者',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (recording_id),
  KEY idx_mt_rec_meeting_time (meeting_id, create_time),
  KEY idx_mt_rec_meeting_status (meeting_id, transcribe_status),
  CONSTRAINT fk_mt_rec_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会议录音段表（在线留存录音与离线导入音频）';

-- ----------------------------
-- 6.2 企微自建应用用户绑定表 (mt_wecom_user_bind)
-- ----------------------------
CREATE TABLE IF NOT EXISTS mt_wecom_user_bind (
  bind_id              BIGINT        NOT NULL AUTO_INCREMENT COMMENT '绑定ID',
  user_id              BIGINT        NOT NULL                COMMENT '系统用户ID（sys_user.user_id）',
  corp_id              VARCHAR(128)  DEFAULT ''              COMMENT '企业微信 CorpID',
  wecom_userid         VARCHAR(128)  NOT NULL                COMMENT '企微 userid（选人组件/OAuth 返回）',
  wecom_name           VARCHAR(64)   DEFAULT ''              COMMENT '企微显示姓名',
  avatar_url           VARCHAR(500)  DEFAULT ''              COMMENT '企微头像URL',
  dept_name            VARCHAR(128)  DEFAULT ''              COMMENT '企微部门名称',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '绑定时间（UTC）',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (bind_id),
  UNIQUE KEY uk_mt_wecom_bind_user (user_id),
  UNIQUE KEY uk_mt_wecom_bind_corp_userid (corp_id, wecom_userid),
  KEY idx_mt_wecom_bind_userid (wecom_userid)
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='企微自建应用用户绑定表';

-- ----------------------------
-- 6.3 会议参会人名册表 (mt_meeting_attendee)
-- ----------------------------
CREATE TABLE IF NOT EXISTS mt_meeting_attendee (
  attendee_id          BIGINT        NOT NULL AUTO_INCREMENT COMMENT '参会人ID',
  meeting_id           BIGINT        NOT NULL                COMMENT '会议ID',
  user_id              BIGINT        DEFAULT NULL            COMMENT '系统用户ID（未绑定时为空）',
  wecom_userid         VARCHAR(128)  DEFAULT ''              COMMENT '企微 userid',
  display_name         VARCHAR(64)   DEFAULT ''              COMMENT '显示姓名',
  role                 VARCHAR(16)   NOT NULL DEFAULT 'attendee' COMMENT '角色（host/attendee/cc）',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '入库时间（UTC）',
  PRIMARY KEY (attendee_id),
  KEY idx_mt_attendee_meeting (meeting_id),
  KEY idx_mt_attendee_userid (wecom_userid),
  CONSTRAINT fk_mt_attendee_meeting FOREIGN KEY (meeting_id) REFERENCES mt_meeting (meeting_id) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会议参会人名册';

-- ----------------------------
-- 6.4 员工声纹档案表 (mt_user_voiceprint)
-- ----------------------------
CREATE TABLE IF NOT EXISTS mt_user_voiceprint (
  voiceprint_id        BIGINT        NOT NULL AUTO_INCREMENT COMMENT '声纹ID',
  user_id              BIGINT        NOT NULL                COMMENT '系统用户ID',
  wecom_userid         VARCHAR(128)  DEFAULT ''              COMMENT '企微 userid',
  display_name         VARCHAR(64)   DEFAULT ''              COMMENT '显示姓名',
  embedding_json       JSON          DEFAULT NULL            COMMENT '归一化声纹向量（192 维 float 列表，或兜底维度）',
  sample_count         INT           NOT NULL DEFAULT 1      COMMENT '累计建档样本数',
  engine_version       VARCHAR(32)   NOT NULL DEFAULT 'campplus-v1' COMMENT '声纹引擎版本',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '建档时间（UTC）',
  update_time          DATETIME(3)   DEFAULT NULL            COMMENT '更新时间（UTC）',
  PRIMARY KEY (voiceprint_id),
  UNIQUE KEY uk_mt_voiceprint_user (user_id),
  KEY idx_mt_voiceprint_userid (wecom_userid)
) ENGINE=InnoDB AUTO_INCREMENT=1 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='员工声纹档案';

-- ============================================================================
-- 7. RuoYi 菜单权限初始化 (ID 区间: 3000 - 3099)
-- ============================================================================
DELETE FROM sys_role_menu WHERE menu_id BETWEEN 3000 AND 3099;
DELETE FROM sys_menu WHERE menu_id BETWEEN 3000 AND 3099;

-- 一级目录：智能会议
INSERT INTO sys_menu VALUES (3000, '智能会议', '{"en-US": "AI Meetings"}', 0, 1, 'meeting', NULL, '', '', 1, 0, 'M', '0', '0', '', 'ai-chat', 'admin', SYSDATE(), '', NULL, '小美同学智能会议助手目录');
-- 二级菜单
INSERT INTO sys_menu VALUES (3001, '会议管理', '{"en-US": "Meetings"}', 3000, 1, 'list', 'meeting/index', '', 'MeetingList', 1, 0, 'C', '0', '0', 'meeting:meeting:list', 'date', 'admin', SYSDATE(), '', NULL, '会议列表、创建与进入实时会议室');
INSERT INTO sys_menu VALUES (3002, '待办中心', '{"en-US": "Action Items"}', 3000, 2, 'action', 'meeting/action/index', '', 'MeetingAction', 1, 0, 'C', '0', '0', 'meeting:action:list', 'checkbox', 'admin', SYSDATE(), '', NULL, '跨会议待办与飞书任务跟踪');
INSERT INTO sys_menu VALUES (3003, 'AI引擎配置', '{"en-US": "AI Providers"}', 3000, 3, 'config', 'meeting/config/index', '', 'MeetingAIConfig', 1, 0, 'C', '0', '0', 'meeting:config:list', 'skill', 'admin', SYSDATE(), '', NULL, '可插拔 ASR/LLM/TTS 与飞书参数配置');

-- 按钮级权限
INSERT INTO sys_menu VALUES (3010, '会议查询', '{"en-US": "Query meetings"}', 3001, 1, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:meeting:query', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3011, '会议新增', '{"en-US": "Add meetings"}', 3001, 2, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:meeting:add', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3012, '会议修改', '{"en-US": "Edit meetings"}', 3001, 3, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:meeting:edit', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3013, '会议删除', '{"en-US": "Remove meetings"}', 3001, 4, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:meeting:remove', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3014, '会议控制', '{"en-US": "Control meetings"}', 3001, 5, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:meeting:control', '#', 'admin', SYSDATE(), '', NULL, '开始/结束会议与实时互动');
INSERT INTO sys_menu VALUES (3015, '纪要管理', '{"en-US": "Manage minutes"}', 3001, 6, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:minutes:edit', '#', 'admin', SYSDATE(), '', NULL, '生成/编辑/导出纪要');
INSERT INTO sys_menu VALUES (3016, '同步飞书', '{"en-US": "Sync to Feishu"}', 3001, 7, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:feishu:push', '#', 'admin', SYSDATE(), '', NULL, '推送云文档、群卡片与飞书待办');
INSERT INTO sys_menu VALUES (3020, '待办新增', '{"en-US": "Add actions"}', 3002, 1, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:action:add', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3021, '待办修改', '{"en-US": "Edit actions"}', 3002, 2, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:action:edit', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3022, '待办删除', '{"en-US": "Remove actions"}', 3002, 3, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:action:remove', '#', 'admin', SYSDATE(), '', NULL, '');
INSERT INTO sys_menu VALUES (3030, '修改AI配置', '{"en-US": "Edit AI config"}', 3003, 1, '#', '', '', '', 1, 0, 'F', '0', '0', 'meeting:config:edit', '#', 'admin', SYSDATE(), '', NULL, '');

-- 授权给普通角色 (role_id=2)，超级管理员 (role_id=1) 自动拥有全部权限
INSERT INTO sys_role_menu (role_id, menu_id) VALUES
  (2, 3000), (2, 3001), (2, 3002),
  (2, 3010), (2, 3011), (2, 3012), (2, 3014), (2, 3015), (2, 3016),
  (2, 3020), (2, 3021);

-- ============================================================================
-- 8. RuoYi 字典类型与字典数据初始化
-- ============================================================================
DELETE FROM sys_dict_data WHERE dict_type IN (
  'mt_meeting_status', 'mt_interject_mode', 'mt_insight_category',
  'mt_insight_notify_type', 'mt_insight_feedback', 'mt_action_status'
);
DELETE FROM sys_dict_type WHERE dict_type IN (
  'mt_meeting_status', 'mt_interject_mode', 'mt_insight_category',
  'mt_insight_notify_type', 'mt_insight_feedback', 'mt_action_status'
);

INSERT INTO sys_dict_type (dict_id, dict_name, dict_name_i18n, dict_type, status, create_by, create_time, remark) VALUES
  (101, '会议状态',     '{"en-US": "Meeting status"}',    'mt_meeting_status',      '0', 'admin', SYSDATE(), '智能会议状态'),
  (102, '小美插话策略', '{"en-US": "Interject mode"}',    'mt_interject_mode',      '0', 'admin', SYSDATE(), '慢思考脑主动打扰策略'),
  (103, '观点预警分类', '{"en-US": "Insight category"}',  'mt_insight_category',    '0', 'admin', SYSDATE(), '后台挑错与摘要类型'),
  (104, '提醒触达方式', '{"en-US": "Notify type"}',       'mt_insight_notify_type', '0', 'admin', SYSDATE(), '提醒展示级别'),
  (105, '观点采纳反馈', '{"en-US": "Insight feedback"}',  'mt_insight_feedback',    '0', 'admin', SYSDATE(), '参会人对小美观点的反馈'),
  (106, '待办任务状态', '{"en-US": "Action status"}',     'mt_action_status',       '0', 'admin', SYSDATE(), '会议行动项状态');

INSERT INTO sys_dict_data (dict_code, dict_sort, dict_label, dict_label_i18n, dict_value, dict_type, css_class, list_class, is_default, status, create_by, create_time, remark) VALUES
  (201, 1, '未开始',     '{"en-US": "Scheduled"}',        '0', 'mt_meeting_status', '', 'info',    'Y', '0', 'admin', SYSDATE(), ''),
  (202, 2, '进行中',     '{"en-US": "In progress"}',      '1', 'mt_meeting_status', '', 'success', 'N', '0', 'admin', SYSDATE(), ''),
  (203, 3, '已结束',     '{"en-US": "Ended"}',            '2', 'mt_meeting_status', '', 'warning', 'N', '0', 'admin', SYSDATE(), ''),
  (204, 4, '纪要已生成', '{"en-US": "Minutes ready"}',    '3', 'mt_meeting_status', '', 'primary', 'N', '0', 'admin', SYSDATE(), ''),

  (205, 1, '关闭主动提醒',   '{"en-US": "Silent"}',       '0', 'mt_interject_mode', '', 'info',    'N', '0', 'admin', SYSDATE(), ''),
  (206, 2, '仅弹窗举手',     '{"en-US": "Card only"}',    '1', 'mt_interject_mode', '', 'warning', 'N', '0', 'admin', SYSDATE(), ''),
  (207, 3, '允许主动开口',   '{"en-US": "Voice alert"}',  '2', 'mt_interject_mode', '', 'success', 'Y', '0', 'admin', SYSDATE(), ''),

  (208, 1, '逻辑冲突',   '{"en-US": "Logic conflict"}',    'logic_conflict',    'mt_insight_category', '', 'danger',  'N', '0', 'admin', SYSDATE(), ''),
  (209, 2, '数据异常',   '{"en-US": "Data anomaly"}',      'data_anomaly',      'mt_insight_category', '', 'danger',  'N', '0', 'admin', SYSDATE(), ''),
  (210, 3, '排期冲突',   '{"en-US": "Schedule conflict"}', 'schedule_conflict', 'mt_insight_category', '', 'warning', 'N', '0', 'admin', SYSDATE(), ''),
  (211, 4, '遗漏风险',   '{"en-US": "Missing risk"}',      'missing_risk',      'mt_insight_category', '', 'warning', 'N', '0', 'admin', SYSDATE(), ''),
  (212, 5, '违背预设规则','{"en-US": "Rule violation"}',   'rule_violation',    'mt_insight_category', '', 'danger',  'N', '0', 'admin', SYSDATE(), ''),
  (213, 6, '常识/事实错误','{"en-US": "Factual error"}',   'factual_error',     'mt_insight_category', '', 'danger',  'N', '0', 'admin', SYSDATE(), ''),
  (224, 7, '实时摘要',   '{"en-US": "Rolling summary"}',   'summary',           'mt_insight_category', '', 'primary', 'N', '0', 'admin', SYSDATE(), ''),

  (214, 1, '仅侧边栏',   '{"en-US": "Sidebar"}',           '0', 'mt_insight_notify_type', '', 'info',    'Y', '0', 'admin', SYSDATE(), ''),
  (215, 2, '弹窗+举手',  '{"en-US": "Popup"}',             '1', 'mt_insight_notify_type', '', 'warning', 'N', '0', 'admin', SYSDATE(), ''),
  (216, 3, '主动语音插话','{"en-US": "Voice interject"}',  '2', 'mt_insight_notify_type', '', 'danger',  'N', '0', 'admin', SYSDATE(), ''),

  (217, 1, '未处理',     '{"en-US": "Pending"}',           '0', 'mt_insight_feedback', '', 'info',    'Y', '0', 'admin', SYSDATE(), ''),
  (218, 2, '已采纳',     '{"en-US": "Accepted"}',          '1', 'mt_insight_feedback', '', 'success', 'N', '0', 'admin', SYSDATE(), ''),
  (219, 3, '已忽略',     '{"en-US": "Ignored"}',           '2', 'mt_insight_feedback', '', 'warning', 'N', '0', 'admin', SYSDATE(), ''),

  (220, 1, '待处理',     '{"en-US": "Todo"}',              '0', 'mt_action_status', '', 'warning', 'Y', '0', 'admin', SYSDATE(), ''),
  (221, 2, '进行中',     '{"en-US": "In progress"}',       '1', 'mt_action_status', '', 'primary', 'N', '0', 'admin', SYSDATE(), ''),
  (222, 3, '已完成',     '{"en-US": "Done"}',              '2', 'mt_action_status', '', 'success', 'N', '0', 'admin', SYSDATE(), ''),
  (223, 4, '已取消',     '{"en-US": "Cancelled"}',         '3', 'mt_action_status', '', 'info',    'N', '0', 'admin', SYSDATE(), '');

-- ============================================================================
-- 9. 可插拔 AI 引擎与飞书对接参数初始化 (sys_config)
-- ============================================================================
DELETE FROM sys_config WHERE config_key LIKE 'meeting.%';

INSERT INTO sys_config (config_id, config_name, config_key, config_value, config_type, create_by, create_time, remark) VALUES
  (101, '会议AI-运行模式',               'meeting.ai.mode',                   'auto',                                                   'N', 'admin', SYSDATE(), 'auto=配置API Key后走云端否则自动降级mock演示；mock=强制本地演示引擎；cloud=强制云端'),
  (102, '会议AI-大模型供应商',           'meeting.ai.llm.provider',           'openai_compat',                                          'N', 'admin', SYSDATE(), 'openai_compat(阿里云百炼/DeepSeek/火山方舟/OpenAI/vLLM通用)'),
  (103, '会议AI-大模型BaseURL',          'meeting.ai.llm.base_url',           'https://dashscope.aliyuncs.com/compatible-mode/v1',      'N', 'admin', SYSDATE(), 'OpenAI兼容接口基址，默认阿里云百炼'),
  (104, '会议AI-大模型APIKey',           'meeting.ai.llm.api_key',            '',                                                       'N', 'admin', SYSDATE(), '阿里云百炼 DASHSCOPE_API_KEY 或其他兼容平台密钥'),
  (105, '会议AI-快对话模型名称',         'meeting.ai.llm.fast_model',         'qwen-turbo',                                             'N', 'admin', SYSDATE(), '前台快对话脑模型（推荐 qwen-flash / qwen-turbo）'),
  (106, '会议AI-慢思考与纪要模型',       'meeting.ai.llm.strong_model',       'qwen-plus',                                              'N', 'admin', SYSDATE(), '后台慢思考挑错与会后纪要模型（推荐 qwen-max / qwen-plus）'),
  (107, '会议AI-备用兜底大模型',         'meeting.ai.llm.fallback_model',     'qwen-turbo',                                             'N', 'admin', SYSDATE(), '主模型限流或超时时自动降级的备用模型'),
  (108, '会议AI-ASR语音识别供应商',      'meeting.ai.asr.provider',           'aliyun_paraformer',                                      'N', 'admin', SYSDATE(), 'aliyun_paraformer / mock'),
  (109, '会议AI-ASR模型名称',            'meeting.ai.asr.model',              'paraformer-realtime-v2',                                 'N', 'admin', SYSDATE(), '阿里云百炼实时语音转写模型'),
  (110, '会议AI-TTS语音合成供应商',      'meeting.ai.tts.provider',           'aliyun_cosyvoice',                                       'N', 'admin', SYSDATE(), 'aliyun_cosyvoice / browser_tts / mock'),
  (111, '会议AI-TTS模型与音色',          'meeting.ai.tts.voice',              'cosyvoice-v3-flash:longxiaochun',                        'N', 'admin', SYSDATE(), '格式: 模型名:音色名'),
  (112, '会议AI-连续发言最长合并时间(秒)', 'meeting.ai.slow_brain.interval',   '8',                                                      'N', 'admin', SYSDATE(), '定稿后等 2 秒，连续发言最多合并 5 至 8 秒'),
  (113, '会议AI-默认插话严重度门槛',     'meeting.ai.slow_brain.threshold',   '8',                                                      'N', 'admin', SYSDATE(), '1-10分，达到该分数才允许主动语音插话'),
  (114, '会议AI-默认主动插话冷却(秒)',   'meeting.ai.slow_brain.cooldown',    '180',                                                    'N', 'admin', SYSDATE(), '冷却锁TTL秒数，防止高频刷屏'),
  (115, '会议AI-追问免唤醒窗口(秒)',     'meeting.ai.followup_window',        '10',                                                     'N', 'admin', SYSDATE(), '小美回答结束后多少秒内可直接追问无需再喊唤醒词'),
  (116, '飞书联动-同步模式',             'meeting.feishu.mode',               'mock',                                                   'N', 'admin', SYSDATE(), 'mock=本地模拟回执便于演示；real=调用真实飞书开放平台API'),
  (117, '飞书联动-AppID',                'meeting.feishu.app_id',             '',                                                       'N', 'admin', SYSDATE(), '飞书自建应用 App ID'),
  (118, '飞书联动-AppSecret',            'meeting.feishu.app_secret',         '',                                                       'N', 'admin', SYSDATE(), '飞书自建应用 App Secret'),
  (119, '飞书联动-默认纪要接收群ID',     'meeting.feishu.default_chat_id',    'oc_demo_product_group',                                  'N', 'admin', SYSDATE(), '默认飞书群 chat_id'),
  (120, '推送通道-飞书开关',             'meeting.push.feishu.enabled',       '1',                                                      'N', 'admin', SYSDATE(), '1=纪要推送/催办走飞书通道 0=关闭'),
  (121, '推送通道-企微开关',             'meeting.push.wecom.enabled',        '0',                                                      'N', 'admin', SYSDATE(), '1=纪要推送/催办走企微通道 0=关闭（企微群机器人仅推送，不支持待办状态回写）'),
  (122, '推送通道-企微机器人Webhook',    'meeting.push.wecom.webhook_url',    '',                                                       'N', 'admin', SYSDATE(), '企微群自定义机器人 Webhook 地址'),
  (123, '推送通道-企微签名密钥',         'meeting.push.wecom.secret',         '',                                                       'N', 'admin', SYSDATE(), '企微机器人签名密钥（可选）'),
  (124, '企微自建应用-运行模式',         'meeting.wecom.mode',                'real',                                                   'N', 'admin', SYSDATE(), '仅保留真实企微开放平台 API 调用模式'),
  (125, '企微自建应用-CorpID',           'meeting.wecom.corp_id',             '',                                                       'N', 'admin', SYSDATE(), '企业微信 CorpID'),
  (126, '企微自建应用-AgentID',          'meeting.wecom.agent_id',            '',                                                       'N', 'admin', SYSDATE(), '自建应用 AgentID'),
  (127, '企微自建应用-Secret',           'meeting.wecom.secret',              '',                                                       'N', 'admin', SYSDATE(), '自建应用 Secret（敏感，接口脱敏返回）'),
  (128, '企微自建应用-回调Token',        'meeting.wecom.callback_token',      '',                                                       'N', 'admin', SYSDATE(), '回调 URL 验证 Token（敏感，接口脱敏返回）'),
  (129, '企微自建应用-回调AESKey',       'meeting.wecom.callback_aes_key',    '',                                                       'N', 'admin', SYSDATE(), '回调消息加解密 EncodingAESKey（敏感，接口脱敏返回）'),
  (130, '企微自建应用-应用访问基址',     'meeting.wecom.app_base_url',        '',                                                       'N', 'admin', SYSDATE(), '会议室/纪要 H5 页面基址，用于卡片跳转'),
  (131, '企微自建应用-文档导出开关',     'meeting.wecom.doc_export_enabled',  '0',                                                      'N', 'admin', SYSDATE(), '1=开启企微文档导出 0=关闭（当前为占位实现）'),
  (132, '推送通道-企微投递方式',         'meeting.push.wecom.delivery_mode',  'webhook',                                                'N', 'admin', SYSDATE(), 'webhook=仅群机器人 / app=仅自建应用精准私信 / both=群机器人+精准私信双路合并'),
  (133, '会前提醒-总开关',               'meeting.remind.upcoming.enabled',   '1',                                                      'N', 'admin', SYSDATE(), '1=开启会前提醒 0=关闭'),
  (134, '会前提醒-提前分钟数',           'meeting.remind.upcoming.lead_minutes', '10',                                                  'N', 'admin', SYSDATE(), '提前扫描提醒分钟数（1-120）'),
  (135, '逾期待办催办-总开关',           'meeting.remind.overdue.enabled',    '1',                                                      'N', 'admin', SYSDATE(), '1=开启逾期待办每日催办 0=关闭');

-- ============================================================================
-- 10. 演示种子数据（方便首次登录即可直观体验）
-- ============================================================================
INSERT INTO mt_meeting (
  meeting_id, title, description, context_rules, status, wake_word, interject_mode,
  severity_threshold, cooldown_seconds, feishu_chat_id, feishu_chat_name,
  host_user_id, host_user_name, dept_id, rolling_summary, start_time, end_time,
  del_flag, create_by, create_time, remark
) VALUES (
  1001,
  'Q2 智能硬件新品发布与预算评审会（可演示）',
  '围绕 Q2 会议全向麦与小美数字人一体机的研发排期、采购预算及上线合规评审。',
  '1. Q2 项目总预算上限严格控制在 10 万元以内，严禁超支。\n2. 最终公开上线日期定为 2026-05-15，上线前必须预留至少 5 天安全合规与压测验收。\n3. 硬件采购需经财务和法务双审批。',
  '0',
  '小美同学',
  '2',
  8,
  180,
  'oc_demo_product_group',
  '产品研发核心评审群',
  1,
  '超级管理员',
  103,
  NULL,
  NULL,
  NULL,
  '0',
  'admin',
  SYSDATE(),
  '内置演示会议：进入会议室后可点击“一键剧本演示”完整体验实时转写、慢脑挑错、唤醒问答、语音打断与纪要推送飞书。'
);

-- ============================================================================
-- 11. P0 待办闭环：催办记录表与调度任务种子
-- ============================================================================
CREATE TABLE IF NOT EXISTS mt_action_reminder (
  reminder_id          BIGINT        NOT NULL AUTO_INCREMENT COMMENT '催办记录ID',
  action_id            BIGINT        NOT NULL                COMMENT '待办ID',
  channel              VARCHAR(16)   NOT NULL                COMMENT '推送通道（feishu/wecom）',
  target               VARCHAR(128)  DEFAULT NULL            COMMENT '推送目标标识（msgId/mode）',
  remind_status        CHAR(1)       NOT NULL DEFAULT '1'    COMMENT '催办结果（1已发送 2失败）',
  error_msg            VARCHAR(500)  DEFAULT NULL            COMMENT '失败原因',
  create_time          DATETIME(3)   DEFAULT NULL            COMMENT '催办时间（UTC）',
  PRIMARY KEY (reminder_id),
  KEY idx_mt_reminder_action (action_id),
  CONSTRAINT fk_mt_reminder_action FOREIGN KEY (action_id) REFERENCES mt_action_item (action_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会议待办催办记录表';

-- 幂等：先删后插，存量库重跑不主键冲突
DELETE FROM sys_job WHERE job_id IN (7, 8, 9);
INSERT INTO sys_job (job_id, job_name, job_group, job_store, job_executor, invoke_target, job_args, job_kwargs, cron_expression, time_zone, misfire_grace_time, coalesce, max_instances, status, create_by, create_time, update_by, update_time, remark) VALUES
(7, '飞书待办状态对账', 'meeting', 'default', 'default', 'module_meeting.jobs.sync_feishu_action_status', '[]', '{}', '0 */10 * * * ?', 'Asia/Shanghai', 60, true, 1, '0', 'admin', SYSDATE(3), '', NULL, '轮询飞书任务状态回写 mt_action_item（幂等）'),
(8, '逾期待办催办', 'meeting', 'default', 'default', 'module_meeting.jobs.remind_overdue_actions', '[]', '{}', '0 30 9 * * ?', 'Asia/Shanghai', 300, true, 1, '0', 'admin', SYSDATE(3), '', NULL, '每日扫描逾期未完成待办并按已启用通道催办'),
(9, '会前提醒推送', 'meeting', 'default', 'default', 'module_meeting.jobs.remind_upcoming_meetings', '[]', '{}', '0 */1 * * * ?', 'Asia/Shanghai', 60, true, 1, '0', 'admin', SYSDATE(3), '', NULL, '每分钟扫描 15 分钟内即将开始的会议，幂等发送企微会前提醒卡片（pre_remind_sent 防重）');

-- ============================================================================
-- 12. Alembic 版本标记
-- 本脚本已包含 alembic/versions 0001~0007 的全部结构，导入后直接把版本标记到 head，
-- 避免后续 `ruoyi db upgrade` 从 base 重放迁移时报「重复列 / 表已存在」。
-- 新增迁移并同步修改本脚本结构时，请一并把下方版本号更新为最新 head。
-- ============================================================================
CREATE TABLE IF NOT EXISTS alembic_version (
  version_num VARCHAR(64) NOT NULL,
  PRIMARY KEY (version_num)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DELETE FROM alembic_version;
INSERT INTO alembic_version (version_num) VALUES ('0007_wecom_closed_loop');
