from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    JSON,
    BigInteger,
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from common.types import DbUtcDateTime
from config.database import Base
from config.env import DataBaseConfig
from utils.time_util import TimezoneUtil


class MtMeeting(Base):
    """智能会议主表。"""

    __tablename__ = 'mt_meeting'
    __table_args__ = (
        Index('idx_mt_meeting_status_time', 'status', 'create_time'),
        Index('idx_mt_meeting_host', 'host_user_id'),
        Index('idx_mt_meeting_del', 'del_flag'),
        {'comment': '智能会议主表'},
    )

    meeting_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='会议ID',
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment='会议主题')
    description: Mapped[str | None] = mapped_column(
        String(500), nullable=True, server_default="''", default='', comment='会议背景/议程说明'
    )
    context_rules: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment='会前预设规则/预算红线/参考资料摘要（供慢脑挑错对照）'
    )
    status: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='0',
        default='0',
        comment='会议状态（0未开始 1进行中 2已结束 3纪要已生成）',
    )
    wake_word: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="'小美同学'", default='小美同学', comment='语音唤醒词'
    )
    interject_mode: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='2',
        default='2',
        comment='插话策略（0关闭主动提醒 1仅弹窗卡片 2允许主动语音插话）',
    )
    severity_threshold: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        server_default='8',
        default=8,
        comment='主动语音插话最低严重度门槛（1-10，默认8）',
    )
    cooldown_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default='180',
        default=180,
        comment='主动语音插话冷却时间（秒，默认180）',
    )
    feishu_chat_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='关联飞书群ID（用于散会推送纪要卡片）'
    )
    feishu_chat_name: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='关联飞书群名称'
    )
    host_user_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment='主持人用户ID（关联 sys_user.user_id）'
    )
    host_user_name: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='主持人昵称/姓名快照'
    )
    dept_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment='归属部门ID（关联 sys_dept.dept_id）'
    )
    rolling_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment='慢思考脑维护的最新滚动摘要快照'
    )
    audio_file_path: Mapped[str | None] = mapped_column(
        String(500), nullable=True, server_default="''", default='', comment='完整录音存储路径（供会后离线精校）'
    )
    start_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='实际开始时间（UTC）'
    )
    end_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='实际结束时间（UTC）'
    )
    planned_start_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='计划开始时间（UTC，供会前提醒）'
    )
    planned_end_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='计划结束时间（UTC，供企微日程同步）'
    )
    location: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='会议地点'
    )
    wecom_schedule_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='企微日程ID（自建应用同步）'
    )
    pre_remind_sent: Mapped[str] = mapped_column(
        CHAR(1), nullable=False, server_default='0', default='0', comment='会前提醒已发标记（0未发 1已发）'
    )
    del_flag: Mapped[str] = mapped_column(
        CHAR(1), nullable=False, server_default='0', default='0', comment='删除标志（0存在 2删除）'
    )
    create_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='创建者'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='创建时间（UTC）'
    )
    update_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='更新者'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, comment='备注')
    series_key: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='会议系列归属键（同系列复盘带出未完成待办）'
    )


class MtTranscript(Base):
    """会议实时与精校逐字稿表。"""

    __tablename__ = 'mt_transcript'
    __table_args__ = (
        Index('idx_mt_transcript_meeting_seq', 'meeting_id', 'seq_no'),
        Index('idx_mt_transcript_meeting_time', 'meeting_id', 'start_ms'),
        {'comment': '会议实时与精校逐字稿表'},
    )

    transcript_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='逐字稿ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0', default=0, comment='会议内递增序号')
    speaker_label: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        server_default="'Speaker_1'",
        default='Speaker_1',
        comment='说话人标签（如 Speaker_1 / 张三）',
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment='转写文本内容')
    start_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='0', default=0, comment='相对会议开始起始毫秒'
    )
    end_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='0', default=0, comment='相对会议开始结束毫秒'
    )
    is_final: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default='1',
        default=True,
        comment='是否最终定稿句（0临时识别 1已定稿）',
    )
    source_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default="'realtime'",
        default='realtime',
        comment='来源（realtime实时流 / offline离线精校 / simulated模拟演示）',
    )
    confidence: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 4), nullable=True, comment='ASR 识别置信度（0.0000-1.0000）'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='入库时间（UTC）'
    )


class MtInsight(Base):
    """慢思考脑主动观点与合理性预警表。"""

    __tablename__ = 'mt_insight'
    __table_args__ = (
        Index('idx_mt_insight_meeting_sev', 'meeting_id', 'severity'),
        Index('idx_mt_insight_meeting_cat', 'meeting_id', 'category'),
        {'comment': '慢思考脑主动观点与合理性预警表'},
    )

    insight_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='观点ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    category: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        comment='类型（logic_conflict逻辑冲突 / data_anomaly数据异常 / schedule_conflict排期冲突 / missing_risk遗漏风险 / rule_violation违背预设规则 / factual_error常识事实错误 / summary阶段摘要）',
    )
    severity: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        server_default='5',
        default=5,
        comment='严重度/不合理置信度打分（1-10）',
    )
    title: Mapped[str] = mapped_column(
        String(128), nullable=False, server_default="''", default='', comment='观点简短标题'
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment='小美的完整分析与建议')
    spoken_script: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        server_default="''",
        default='',
        comment='用于温和语音插话的精简口播话术（<=60字）',
    )
    trigger_quote: Mapped[str | None] = mapped_column(
        String(500), nullable=True, server_default="''", default='', comment='触发该提醒的会议原话摘录'
    )
    notify_type: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='0',
        default='0',
        comment='触达方式（0仅侧边栏 1弹窗+举手动画 2主动语音插话）',
    )
    user_feedback: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='0',
        default='0',
        comment='参会人反馈（0未处理 1已采纳 2已忽略）',
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='生成时间（UTC）'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='反馈更新时间（UTC）',
    )


class MtQaLog(Base):
    """小美前台快对话问答与打断记录表。"""

    __tablename__ = 'mt_qa_log'
    __table_args__ = (
        Index('idx_mt_qa_meeting_time', 'meeting_id', 'create_time'),
        Index('idx_mt_qa_turn', 'turn_id'),
        {'comment': '小美前台快对话问答与打断记录表'},
    )

    qa_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='问答记录ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    turn_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        server_default="''",
        default='',
        comment='本轮对话唯一标识（与WS协议关联）',
    )
    input_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default="'voice'",
        default='voice',
        comment='触发方式（voice语音唤醒 / followup追问 / text文字提问 / quick_summary快捷总结）',
    )
    asker_label: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="'参会人'", default='参会人', comment='提问人标签'
    )
    question: Mapped[str] = mapped_column(Text, nullable=False, comment='参会人提问原文')
    full_answer: Mapped[str] = mapped_column(Text, nullable=False, comment='大模型完整生成的回答内容')
    spoken_answer: Mapped[str] = mapped_column(
        Text, nullable=False, comment='实际播报给参会人的回答（被打断时仅保留已播报前缀）'
    )
    was_interrupted: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default='0',
        default=False,
        comment='是否被人类语音/按钮打断（0否 1是）',
    )
    interrupted_char_idx: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment='被打断时已播报字符偏移量'
    )
    interrupted_audio_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment='被打断时前端已播放音频毫秒数'
    )
    first_token_ms: Mapped[int | None] = mapped_column(Integer, nullable=True, comment='首字响应延迟（毫秒）')
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='提问时间（UTC）'
    )


class MtMinutes(Base):
    """结构化会议纪要多版本表。"""

    __tablename__ = 'mt_minutes'
    __table_args__ = (
        UniqueConstraint('meeting_id', 'version', name='uk_mt_minutes_meeting_ver'),
        Index('idx_mt_minutes_push', 'push_status'),
        {'comment': '结构化会议纪要多版本表'},
    )

    minutes_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='纪要ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default='1',
        default=1,
        comment='版本号（从1递增，支持人工二次编辑保留历史）',
    )
    summary_md: Mapped[str] = mapped_column(
        mysql.LONGTEXT if DataBaseConfig.default_source.db_type == 'mysql' else Text,
        nullable=False,
        comment='结构化会议纪要 Markdown 正文',
    )
    structured_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment='结构化摘要JSON（议题、结论、分歧、风险、参会人）'
    )
    feishu_doc_token: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='同步后的飞书云文档 document_id'
    )
    feishu_doc_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True, server_default="''", default='', comment='同步后的飞书云文档访问链接'
    )
    feishu_msg_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='推送飞书群卡片后的 message_id'
    )
    push_status: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='0',
        default='0',
        comment='飞书同步状态（0未推送 1已推飞书 2推送失败）',
    )
    push_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='最近一次推送飞书时间（UTC）'
    )
    wecom_push_status: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='0',
        default='0',
        comment='企微推送状态（0未推送 1已推送 2推送失败）',
    )
    wecom_push_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='最近一次推送企微时间（UTC）'
    )
    wecom_push_message: Mapped[str | None] = mapped_column(
        String(255), nullable=True, server_default="''", default='', comment='最近一次企微推送回执说明'
    )
    create_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='创建/生成者'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='创建时间（UTC）'
    )
    update_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='修改者'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )


class MtActionItem(Base):
    """会议行动项与飞书待办表。"""

    __tablename__ = 'mt_action_item'
    __table_args__ = (
        Index('idx_mt_action_meeting_status', 'meeting_id', 'status'),
        Index('idx_mt_action_assignee', 'assignee_user_id'),
        {'comment': '会议行动项与飞书待办表'},
    )

    action_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='待办ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    minutes_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment='关联纪要版本ID')
    task_title: Mapped[str] = mapped_column(String(255), nullable=False, comment='待办事项标题/内容')
    task_detail: Mapped[str | None] = mapped_column(
        String(1000), nullable=True, server_default="''", default='', comment='待办补充说明与验收标准'
    )
    assignee_name: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='负责人姓名'
    )
    assignee_user_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment='负责人系统用户ID（关联 sys_user）'
    )
    feishu_open_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='负责人飞书 OpenID'
    )
    priority: Mapped[str] = mapped_column(
        CHAR(1), nullable=False, server_default='2', default='2', comment='优先级（1高 2中 3低）'
    )
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment='截止日期')
    feishu_task_guid: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='同步后的飞书任务 GUID'
    )
    wecom_userid: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='责任人企微 userid（精准私发）'
    )
    wecom_card_task_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='企微交互卡片唯一 task_id（回调定位待办）'
    )
    completed_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='实际完成时间（UTC）'
    )
    status: Mapped[str] = mapped_column(
        CHAR(1),
        nullable=False,
        server_default='0',
        default='0',
        comment='待办状态（0待处理 1进行中 2已完成 3已取消）',
    )
    create_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='创建者'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='创建时间（UTC）'
    )
    update_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='更新者'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )


class MtMeetingRecording(Base):
    """会议录音段表（支持在线多段录音留存与离线音频导入）。"""

    __tablename__ = 'mt_meeting_recording'
    __table_args__ = (
        Index('idx_mt_rec_meeting_time', 'meeting_id', 'create_time'),
        Index('idx_mt_rec_meeting_status', 'meeting_id', 'transcribe_status'),
        {'comment': '会议录音段表（在线留存录音与离线导入音频）'},
    )

    recording_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='录音ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    title: Mapped[str] = mapped_column(
        String(128), nullable=False, server_default="''", default='', comment='录音段名称'
    )
    source_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        server_default="'online_recording'",
        default='online_recording',
        comment='来源（online_recording在线录音 / offline_import离线导入）',
    )
    file_name: Mapped[str] = mapped_column(
        String(255), nullable=False, server_default="''", default='', comment='原始文件名'
    )
    file_path: Mapped[str] = mapped_column(
        String(500), nullable=False, server_default="''", default='', comment='服务端相对存储路径'
    )
    file_size: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default='0', default=0, comment='文件大小（字节）'
    )
    mime_type: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="'audio/wav'", default='audio/wav', comment='MIME类型'
    )
    duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='0', default=0, comment='音频时长（毫秒）'
    )
    transcribe_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default="'pending'",
        default='pending',
        comment='转写状态（pending待转写 / transcribing转写中 / completed已转写 / failed失败）',
    )
    transcribe_error: Mapped[str | None] = mapped_column(
        String(500), nullable=True, server_default="''", default='', comment='转写失败原因'
    )
    transcript_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='0', default=0, comment='本段录音转写产出句数'
    )
    transcribed_at: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, comment='最近一次转写完成时间（UTC）'
    )
    del_flag: Mapped[str] = mapped_column(
        CHAR(1), nullable=False, server_default='0', default='0', comment='删除标志（0存在 2删除）'
    )
    create_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='创建者'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='创建时间（UTC）'
    )
    update_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='更新者'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )


class MtActionReminder(Base):
    """会议待办催办记录表（记录每次催办的通道、时间与结果）。"""

    __tablename__ = 'mt_action_reminder'
    __table_args__ = (
        Index('idx_mt_reminder_action', 'action_id'),
        {'comment': '会议待办催办记录表'},
    )

    reminder_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='催办记录ID',
    )
    action_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_action_item.action_id', ondelete='CASCADE'),
        nullable=False,
        comment='待办ID',
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False, comment='推送通道（feishu/wecom）')
    target: Mapped[str | None] = mapped_column(String(128), nullable=True, comment='推送目标标识（msgId/mode）')
    remind_status: Mapped[str] = mapped_column(
        CHAR(1), nullable=False, server_default='1', default='1', comment='催办结果（1已发送 2失败）'
    )
    error_msg: Mapped[str | None] = mapped_column(String(500), nullable=True, comment='失败原因')
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='催办时间（UTC）'
    )


class MtUploadSession(Base):
    """桌面客户端分片上传会话表（v0.2 M1 分片上传协议）。"""

    __tablename__ = 'mt_upload_session'
    __table_args__ = (
        Index('idx_mt_upload_meeting_status', 'meeting_id', 'status'),
        UniqueConstraint('create_by', 'idempotency_key', name='uk_mt_upload_idem'),
        {'comment': '桌面客户端分片上传会话表'},
    )

    upload_id: Mapped[str] = mapped_column(
        String(64), primary_key=True, nullable=False, comment='上传会话ID（upl_前缀）'
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    local_recording_id: Mapped[str] = mapped_column(
        String(128), nullable=False, server_default="''", default='', comment='客户端本地录音ID（幂等身份之一）'
    )
    file_name: Mapped[str] = mapped_column(
        String(255), nullable=False, server_default="''", default='', comment='原始文件名'
    )
    content_type: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="'audio/wav'", default='audio/wav', comment='规范化MIME类型'
    )
    file_size: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default='0', default=0, comment='文件总字节数'
    )
    file_sha256: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment='整文件SHA-256（可选，complete 时校验）'
    )
    chunk_size: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='4194304', default=4194304, comment='分片大小（字节，默认4MB）'
    )
    total_chunks: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='0', default=0, comment='总分片数 ceil(fileSize/4MB)'
    )
    received_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default='0', default=0, comment='已收分片字节数'
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default="'uploading'",
        default='uploading',
        comment='会话状态（uploading上传中 / completed已完成 / aborted已中止）',
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, comment='客户端 X-Idempotency-Key（同账号内唯一复用会话）'
    )
    transcription_job_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment='唯一转写触发记录ID（首次 complete 生成，重复 complete 复用）'
    )
    recording_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment='complete 合并后生成的录音段ID（mt_meeting_recording）'
    )
    expires_at: Mapped[datetime | None] = mapped_column(DbUtcDateTime(), nullable=True, comment='会话过期时间（UTC）')
    create_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='创建者'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='创建时间（UTC）'
    )
    update_by: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='更新者'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )


class MtMeetingIdempotency(Base):
    """建会幂等键映射表（v0.2 桌面客户端离线建会：localMeetingId -> serverMeetingId）。"""

    __tablename__ = 'mt_meeting_idempotency'
    __table_args__ = (
        UniqueConstraint('create_by', 'idempotency_key', name='uk_mt_meeting_idem'),
        Index('idx_mt_meeting_idem_meeting', 'meeting_id'),
        {'comment': '建会幂等键映射表（按账号隔离，同键重试返回同一真实 meetingId）'},
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='映射ID',
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False, comment='客户端 X-Idempotency-Key（约定传 localMeetingId）'
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='首次建会成功返回的真实会议ID',
    )
    create_by: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="''", default='', comment='创建者（账号隔离维度）'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='创建时间（UTC）'
    )


class MtUploadChunk(Base):
    """分片上传分片表（每片一条记录，分片字节落盘存储）。"""

    __tablename__ = 'mt_upload_chunk'
    __table_args__ = (
        UniqueConstraint('upload_id', 'seq', name='uk_mt_upload_chunk_seq'),
        {'comment': '分片上传分片表（按 uploadId+seq 唯一）'},
    )

    chunk_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='分片记录ID',
    )
    upload_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey('mt_upload_session.upload_id', ondelete='CASCADE'),
        nullable=False,
        comment='上传会话ID',
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False, comment='分片序号（0 起连续）')
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default='0', default=0, comment='分片字节数')
    sha256: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="''", default='', comment='分片内容SHA-256（小写hex）'
    )
    storage_path: Mapped[str] = mapped_column(
        String(500), nullable=False, server_default="''", default='', comment='分片字节服务端相对存储路径'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='入库时间（UTC）'
    )


class MtWeComUserBind(Base):
    """企微自建应用用户绑定表（系统账号 ↔ 企微 userid）。"""

    __tablename__ = 'mt_wecom_user_bind'
    __table_args__ = (
        Index('idx_mt_wecom_bind_user', 'user_id'),
        Index('idx_mt_wecom_bind_userid', 'wecom_userid'),
        UniqueConstraint('corp_id', 'wecom_userid', name='uk_mt_wecom_bind_corp_userid'),
        {'comment': '企微自建应用用户绑定表'},
    )

    bind_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='绑定ID',
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        nullable=False,
        unique=True,
        comment='系统用户ID（sys_user.user_id）',
    )
    corp_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='企业微信 CorpID'
    )
    wecom_userid: Mapped[str] = mapped_column(
        String(128), nullable=False, comment='企微 userid（选人组件/OAuth 返回）'
    )
    wecom_name: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='企微显示姓名'
    )
    avatar_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True, server_default="''", default='', comment='企微头像URL'
    )
    dept_name: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='企微部门名称'
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='绑定时间（UTC）'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )


class MtMeetingAttendee(Base):
    """会议参会人名册（预定会议时由企微选人组件写入）。"""

    __tablename__ = 'mt_meeting_attendee'
    __table_args__ = (
        Index('idx_mt_attendee_meeting', 'meeting_id'),
        Index('idx_mt_attendee_userid', 'wecom_userid'),
        {'comment': '会议参会人名册'},
    )

    attendee_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='参会人ID',
    )
    meeting_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        ForeignKey('mt_meeting.meeting_id', ondelete='CASCADE'),
        nullable=False,
        comment='会议ID',
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'), nullable=True, comment='系统用户ID（未绑定时为空）'
    )
    wecom_userid: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='企微 userid'
    )
    display_name: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='显示姓名'
    )
    role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default="'attendee'",
        default='attendee',
        comment='角色（host/attendee/cc）',
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='入库时间（UTC）'
    )


class MtUserVoiceprint(Base):
    """员工声纹档案（复用 CAM++ 192 维向量，支持 EMA 增量合并）。"""

    __tablename__ = 'mt_user_voiceprint'
    __table_args__ = (
        Index('idx_mt_voiceprint_userid', 'wecom_userid'),
        {'comment': '员工声纹档案'},
    )

    voiceprint_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'),
        primary_key=True,
        nullable=False,
        autoincrement=True,
        comment='声纹ID',
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, 'sqlite'), nullable=False, unique=True, comment='系统用户ID'
    )
    wecom_userid: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default="''", default='', comment='企微 userid'
    )
    display_name: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default="''", default='', comment='显示姓名'
    )
    embedding_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment='归一化声纹向量（192 维 float 列表，或兜底维度）'
    )
    sample_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default='1', default=1, comment='累计建档样本数'
    )
    engine_version: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default="'campplus-v1'",
        default='campplus-v1',
        comment='声纹引擎版本',
    )
    create_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(), nullable=True, default=TimezoneUtil.utc_now, comment='建档时间（UTC）'
    )
    update_time: Mapped[datetime | None] = mapped_column(
        DbUtcDateTime(),
        nullable=True,
        default=TimezoneUtil.utc_now,
        onupdate=TimezoneUtil.utc_now,
        comment='更新时间（UTC）',
    )
