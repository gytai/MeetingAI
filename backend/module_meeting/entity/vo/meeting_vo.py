from datetime import date
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from common.mixin import DateRangeQueryMixin
from common.types import ApiUtcDateTime
from common.vo import CamelModel


class MeetingAttendeeModel(CamelModel):
    """会议参会人（企微选人组件 / 手动录入）。"""

    model_config = ConfigDict(from_attributes=True)

    attendee_id: int | None = Field(default=None, description='参会人ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    user_id: int | None = Field(default=None, description='系统用户ID')
    wecom_userid: str | None = Field(default=None, max_length=128, description='企微 userid')
    display_name: str | None = Field(default=None, max_length=64, description='显示姓名')
    role: Literal['host', 'attendee', 'cc'] | str = Field(default='attendee', description='角色（host/attendee/cc）')
    create_time: ApiUtcDateTime | None = Field(default=None, description='入库时间（UTC）')


class MeetingModel(CamelModel):
    """智能会议主表对应 Pydantic 模型。"""

    model_config = ConfigDict(from_attributes=True)

    meeting_id: int | None = Field(default=None, description='会议ID')
    title: str | None = Field(default=None, max_length=128, description='会议主题')
    description: str | None = Field(default=None, max_length=500, description='会议背景/议程说明')
    context_rules: str | None = Field(default=None, description='会前预设规则/预算红线/参考资料摘要')
    status: Literal['0', '1', '2', '3'] | None = Field(
        default=None, description='会议状态（0未开始 1进行中 2已结束 3纪要已生成）'
    )
    wake_word: str | None = Field(default=None, max_length=32, description='语音唤醒词')
    interject_mode: Literal['0', '1', '2'] | None = Field(
        default=None, description='插话策略（0关闭主动提醒 1仅弹窗卡片 2允许主动语音插话）'
    )
    severity_threshold: int | None = Field(default=None, ge=1, le=10, description='主动语音插话最低严重度门槛（1-10）')
    cooldown_seconds: int | None = Field(default=None, ge=0, description='主动语音插话冷却时间（秒）')
    feishu_chat_id: str | None = Field(default=None, max_length=128, description='关联飞书群ID')
    feishu_chat_name: str | None = Field(default=None, max_length=128, description='关联飞书群名称')
    host_user_id: int | None = Field(default=None, description='主持人用户ID')
    host_user_name: str | None = Field(default=None, max_length=64, description='主持人昵称/姓名快照')
    dept_id: int | None = Field(default=None, description='归属部门ID')
    rolling_summary: str | None = Field(default=None, description='慢思考脑维护的最新滚动摘要快照')
    audio_file_path: str | None = Field(default=None, max_length=500, description='完整录音存储路径')
    start_time: ApiUtcDateTime | None = Field(default=None, description='实际开始时间（UTC）')
    end_time: ApiUtcDateTime | None = Field(default=None, description='实际结束时间（UTC）')
    planned_start_time: ApiUtcDateTime | None = Field(default=None, description='计划开始时间（UTC，供会前提醒）')
    planned_end_time: ApiUtcDateTime | None = Field(default=None, description='计划结束时间（UTC，供企微日程同步）')
    location: str | None = Field(default=None, max_length=128, description='会议地点')
    wecom_schedule_id: str | None = Field(default=None, max_length=128, description='企微日程ID')
    pre_remind_sent: Literal['0', '1'] | None = Field(default=None, description='会前提醒已发标记（0未发 1已发）')
    attendees: list['MeetingAttendeeModel'] | None = Field(default=None, description='参会人名单（企微选人组件）')
    sync_wecom_schedule: bool = Field(default=True, description='是否同步企微日程（传入计划开始时间时默认开启）')
    del_flag: Literal['0', '2'] | None = Field(default=None, description='删除标志（0存在 2删除）')
    create_by: str | None = Field(default=None, description='创建者')
    creator_name: str | None = Field(
        default=None, description='创建人姓名（按 create_by 关联未删除 SysUser.nick_name，找不到时为 —）'
    )
    create_time: ApiUtcDateTime | None = Field(default=None, description='创建时间（UTC）')
    update_by: str | None = Field(default=None, description='更新者')
    update_time: ApiUtcDateTime | None = Field(default=None, description='更新时间（UTC）')
    remark: str | None = Field(default=None, max_length=500, description='备注')
    series_key: str | None = Field(default=None, max_length=64, description='会议系列归属键（同系列复盘带出未完成待办）')
    transcript_count: int = Field(default=0, description='定稿逐字稿数量')
    qa_count: int = Field(default=0, description='问答记录数量')
    latest_minutes_version: int = Field(default=0, description='最新纪要版本号')
    minutes_sync_status: Literal['empty', 'missing', 'stale', 'synced', 'generating'] | None = Field(
        default=None, description='纪要与聊天记录匹配状态（empty/missing/stale/synced/generating）'
    )
    needs_minutes_regenerate: bool = Field(default=False, description='是否需要生成或重新生成纪要')
    pending_transcript_count: int = Field(default=0, description='尚未写入最新纪要的新增发言条数')
    minutes_sync_hint: str | None = Field(default=None, description='纪要同步状态提示文案')
    recording_count: int = Field(default=0, description='已保存录音段总数')
    pending_recording_count: int = Field(default=0, description='待转写或失败的录音段数')
    reprocessing: bool = Field(default=False, description='是否正在后台重新转写并汇总')


class MeetingDetailModel(MeetingModel):
    """会议详情模型（含关联计数与最新纪要版本）。"""

    insight_count: int = Field(default=0, description='主动观点/预警数量')
    action_count: int = Field(default=0, description='待办事项数量')
    latest_minutes_id: int | None = Field(default=None, description='最新纪要ID')


class MeetingPageQueryModel(DateRangeQueryMixin, CamelModel):
    """会议分页查询模型。"""

    title: str | None = Field(default=None, description='会议主题')
    status: str | None = Field(default=None, description='会议状态（0未开始 1进行中 2已结束 3纪要已生成）')
    host_user_name: str | None = Field(default=None, description='主持人姓名')
    scope: Literal['mine', 'all'] | None = Field(
        default=None, description='查看范围（mine仅与我相关 / all全部，非管理员强制仅与我相关）'
    )
    begin_time: str | None = Field(default=None, description='开始日期（YYYY-MM-DD）')
    end_time: str | None = Field(default=None, description='结束日期（YYYY-MM-DD）')
    page_num: int = Field(default=1, ge=1, description='当前页码')
    page_size: int = Field(default=10, ge=1, le=200, description='每页记录数')


class MeetingEndRequestModel(CamelModel):
    """结束会议请求模型。"""

    auto_generate_minutes: bool = Field(default=False, description='结束会议后是否自动生成纪要')


class TranscriptModel(CamelModel):
    """会议逐字稿模型。"""

    model_config = ConfigDict(from_attributes=True)

    transcript_id: int | None = Field(default=None, description='逐字稿ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    seq_no: int | None = Field(default=None, description='会议内递增序号')
    speaker_label: str | None = Field(default=None, description='说话人标签')
    content: str | None = Field(default=None, description='转写文本内容')
    start_ms: int | None = Field(default=None, description='相对会议开始起始毫秒')
    end_ms: int | None = Field(default=None, description='相对会议开始结束毫秒')
    is_final: bool | None = Field(default=None, description='是否最终定稿句')
    source_type: str | None = Field(default=None, description='来源（realtime/offline/simulated）')
    confidence: float | None = Field(default=None, description='ASR识别置信度')
    create_time: ApiUtcDateTime | None = Field(default=None, description='入库时间（UTC）')


class MeetingRecordingModel(CamelModel):
    """会议录音段模型（在线录音与离线导入）。"""

    model_config = ConfigDict(from_attributes=True)

    recording_id: int | None = Field(default=None, description='录音ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    title: str | None = Field(default=None, max_length=128, description='录音段名称')
    source_type: Literal['online_recording', 'offline_import'] | str | None = Field(
        default=None, description='来源（online_recording在线录音 / offline_import离线导入）'
    )
    file_name: str | None = Field(default=None, description='原始文件名')
    file_path: str | None = Field(default=None, description='服务端相对存储路径')
    file_size: int = Field(default=0, description='文件大小（字节）')
    mime_type: str | None = Field(default=None, description='MIME类型')
    duration_ms: int = Field(default=0, description='音频时长（毫秒）')
    transcribe_status: Literal['pending', 'transcribing', 'completed', 'failed'] | str | None = Field(
        default=None, description='转写状态（pending/transcribing/completed/failed）'
    )
    transcribe_error: str | None = Field(default=None, description='转写失败原因')
    transcript_count: int = Field(default=0, description='本段录音转写产出句数')
    transcribed_at: ApiUtcDateTime | None = Field(default=None, description='最近一次转写完成时间（UTC）')
    create_by: str | None = Field(default=None, description='创建者')
    create_time: ApiUtcDateTime | None = Field(default=None, description='创建时间（UTC）')
    update_by: str | None = Field(default=None, description='更新者')
    update_time: ApiUtcDateTime | None = Field(default=None, description='更新时间（UTC）')


class ReprocessRecordingsRequestModel(CamelModel):
    """手动触发重新转写并汇总纪要请求模型。"""

    recording_ids: list[int] | None = Field(default=None, description='指定转写的录音ID列表，为空则处理全部待转写/失败录音')
    retranscribe_all: bool = Field(default=False, description='是否强制重新转写本场全部录音段')
    regenerate_minutes: bool = Field(default=True, description='转写完成后是否重新生成纪要与分享卡片')
    background: bool = Field(default=True, description='是否后台异步执行并立即返回进度态')


class RenameTranscriptSpeakerRequestModel(CamelModel):
    """在原文界面重命名说话人请求模型。"""

    old_speaker: str = Field(default='', max_length=64, description='原说话人标签')
    new_speaker: str = Field(min_length=1, max_length=64, description='新说话人名称')
    transcript_id: int | None = Field(default=None, description='可选：仅修改单条逐字稿ID')


class InsightModel(CamelModel):
    """慢思考脑主动观点/挑错预警模型。"""

    model_config = ConfigDict(from_attributes=True)

    insight_id: int | None = Field(default=None, description='观点ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    category: str | None = Field(default=None, description='观点类型')
    severity: int | None = Field(default=None, description='严重度打分（1-10）')
    title: str | None = Field(default=None, description='观点简短标题')
    content: str | None = Field(default=None, description='完整分析与建议')
    spoken_script: str | None = Field(default=None, description='精简口播话术')
    trigger_quote: str | None = Field(default=None, description='触发提醒的原话摘录')
    notify_type: Literal['0', '1', '2'] | None = Field(default=None, description='触达方式（0侧边栏 1弹窗 2语音插话）')
    user_feedback: Literal['0', '1', '2'] | None = Field(default=None, description='参会人反馈（0未处理 1已采纳 2已忽略）')
    create_time: ApiUtcDateTime | None = Field(default=None, description='生成时间（UTC）')
    update_time: ApiUtcDateTime | None = Field(default=None, description='反馈更新时间（UTC）')


class InsightFeedbackModel(CamelModel):
    """观点反馈更新请求模型。"""

    user_feedback: Literal['0', '1', '2'] = Field(description='参会人反馈（0未处理 1已采纳 2已忽略）')


class QaLogModel(CamelModel):
    """前台快对话问答与打断记录模型。"""

    model_config = ConfigDict(from_attributes=True)

    qa_id: int | None = Field(default=None, description='问答记录ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    turn_id: str | None = Field(default=None, description='本轮对话唯一标识')
    input_type: str | None = Field(default=None, description='触发方式（voice/followup/text/quick_summary）')
    asker_label: str | None = Field(default=None, description='提问人标签')
    question: str | None = Field(default=None, description='参会人提问原文')
    full_answer: str | None = Field(default=None, description='大模型完整生成的回答内容')
    spoken_answer: str | None = Field(default=None, description='实际播报给参会人的回答')
    was_interrupted: bool | None = Field(default=None, description='是否被打断')
    interrupted_char_idx: int | None = Field(default=None, description='被打断时已播报字符偏移量')
    interrupted_audio_ms: int | None = Field(default=None, description='被打断时已播放音频毫秒数')
    first_token_ms: int | None = Field(default=None, description='首字响应延迟（毫秒）')
    create_time: ApiUtcDateTime | None = Field(default=None, description='提问时间（UTC）')


class MinutesModel(CamelModel):
    """结构化会议纪要模型。"""

    model_config = ConfigDict(from_attributes=True)

    minutes_id: int | None = Field(default=None, description='纪要ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    version: int | None = Field(default=None, description='版本号')
    summary_md: str | None = Field(default=None, description='会议纪要 Markdown 正文')
    structured_json: dict[str, Any] | None = Field(default=None, description='结构化摘要JSON')
    feishu_doc_token: str | None = Field(default=None, description='飞书云文档 document_id')
    feishu_doc_url: str | None = Field(default=None, description='飞书云文档访问链接')
    feishu_msg_id: str | None = Field(default=None, description='飞书群卡片 message_id')
    push_status: Literal['0', '1', '2'] | None = Field(default=None, description='飞书同步状态（0未推送 1已推飞书 2推送失败）')
    push_time: ApiUtcDateTime | None = Field(default=None, description='最近一次推送飞书时间（UTC）')
    wecom_push_status: Literal['0', '1', '2'] | None = Field(default=None, description='企微推送状态')
    wecom_push_time: ApiUtcDateTime | None = Field(default=None, description='最近一次推送企微时间（UTC）')
    wecom_push_message: str | None = Field(default=None, description='最近一次企微推送回执说明')
    create_by: str | None = Field(default=None, description='创建/生成者')
    create_time: ApiUtcDateTime | None = Field(default=None, description='创建时间（UTC）')
    update_by: str | None = Field(default=None, description='修改者')
    update_time: ApiUtcDateTime | None = Field(default=None, description='更新时间（UTC）')


class MinutesAnalyzeRequestModel(CamelModel):
    """会议纪要深度分析请求。"""

    minutes_id: int | None = Field(default=None, description='指定分析的纪要版本ID，不传则默认最新版本')
    force_regenerate: bool = Field(default=True, description='是否强制重新生成分析报告')
    background: bool = Field(default=False, description='是否后台异步执行并立即返回分析中状态')


class MinutesUpdateModel(CamelModel):
    """会议纪要在线编辑请求模型。"""

    summary_md: str = Field(description='会议纪要 Markdown 正文')
    structured_json: dict[str, Any] | None = Field(default=None, description='结构化摘要JSON')
    create_new_version: bool = Field(default=False, description='是否另存为新版本')


class PushFeishuRequestModel(CamelModel):
    """一键同步飞书请求模型。"""

    feishu_chat_id: str | None = Field(default=None, description='目标飞书群ID')
    sync_doc: bool = Field(default=True, description='是否创建/同步飞书云文档')
    send_card: bool = Field(default=True, description='是否发送飞书群纪要卡片')
    sync_actions: bool = Field(default=True, description='是否同步关联待办为飞书任务')


class ActionItemModel(CamelModel):
    """会议行动项/待办任务模型。"""

    model_config = ConfigDict(from_attributes=True)

    action_id: int | None = Field(default=None, description='待办ID')
    meeting_id: int | None = Field(default=None, description='会议ID')
    meeting_title: str | None = Field(default=None, description='所属会议主题（列表查询展示用）')
    minutes_id: int | None = Field(default=None, description='关联纪要版本ID')
    task_title: str | None = Field(default=None, max_length=255, description='待办事项标题/内容')
    task_detail: str | None = Field(default=None, max_length=1000, description='待办补充说明与验收标准')
    assignee_name: str | None = Field(default=None, max_length=64, description='负责人姓名')
    assignee_user_id: int | None = Field(default=None, description='负责人系统用户ID')
    feishu_open_id: str | None = Field(default=None, max_length=128, description='负责人飞书 OpenID')
    priority: Literal['1', '2', '3'] | None = Field(default=None, description='优先级（1高 2中 3低）')
    due_date: date | None = Field(default=None, description='截止日期（YYYY-MM-DD）')
    feishu_task_guid: str | None = Field(default=None, max_length=128, description='同步后的飞书任务 GUID')
    wecom_userid: str | None = Field(default=None, max_length=128, description='责任人企微 userid')
    wecom_card_task_id: str | None = Field(default=None, max_length=128, description='企微交互卡片 task_id')
    completed_time: ApiUtcDateTime | None = Field(default=None, description='实际完成时间（UTC）')
    status: Literal['0', '1', '2', '3'] | None = Field(
        default=None, description='待办状态（0待处理 1进行中 2已完成 3已取消）'
    )
    create_by: str | None = Field(default=None, description='创建者')
    create_time: ApiUtcDateTime | None = Field(default=None, description='创建时间（UTC）')
    update_by: str | None = Field(default=None, description='更新者')
    update_time: ApiUtcDateTime | None = Field(default=None, description='更新时间（UTC）')

    @field_validator('due_date', mode='before')
    @classmethod
    def normalize_due_date(cls, value: Any) -> Any:
        """将空字符串转换为 None，兼容表单清空日期。"""
        if value is None or value == '':
            return None
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            return date.fromisoformat(text[:10])
        return value


class ActionItemPageQueryModel(CamelModel):
    """会议待办分页查询模型。"""

    meeting_id: int | None = Field(default=None, description='会议ID')
    status: str | None = Field(default=None, description='待办状态（0待处理 1进行中 2已完成 3已取消）')
    assignee_name: str | None = Field(default=None, description='负责人姓名')
    priority: str | None = Field(default=None, description='优先级（1高 2中 3低）')
    task_title: str | None = Field(default=None, description='待办标题关键字')
    scope: Literal['mine', 'all'] | None = Field(
        default=None, description='查看范围（mine仅指派给我 / all全部可见待办）'
    )
    page_num: int = Field(default=1, ge=1, description='当前页码')
    page_size: int = Field(default=10, ge=1, le=200, description='每页记录数')


class MeetingAIConfigModel(CamelModel):
    """可插拔 AI 引擎与飞书联动配置模型（对应 sys_config 中 meeting.% 参数）。"""

    mode: str = Field(default='auto', description='AI运行模式（auto/mock/cloud）')
    effective_mode: str | None = Field(default=None, description='当前实际生效运行模式（cloud/mock）')
    llm_provider: str = Field(default='openai_compat', description='大模型供应商')
    llm_base_url: str = Field(
        default='https://dashscope.aliyuncs.com/compatible-mode/v1',
        description='大模型 OpenAI 兼容 BaseURL',
    )
    llm_api_key: str = Field(default='', description='大模型 APIKey（查询时脱敏返回，空串或 ****** 不覆盖原值）')
    llm_fast_model: str = Field(default='qwen-turbo', description='快对话模型名称')
    llm_strong_model: str = Field(default='qwen-plus', description='慢思考与纪要模型名称')
    llm_fallback_model: str = Field(default='qwen-turbo', description='备用兜底大模型名称')
    asr_provider: str = Field(default='aliyun_paraformer', description='ASR语音识别供应商')
    asr_model: str = Field(default='paraformer-realtime-v2', description='ASR模型名称')
    tts_provider: str = Field(default='aliyun_cosyvoice', description='TTS语音合成供应商')
    tts_voice: str = Field(default='cosyvoice-v3-flash:longxiaochun', description='TTS模型与音色')
    # 兼容旧版管理端提交的巡检周期，读取配置时统一限制为最长 8 秒。
    slow_brain_interval: int = Field(default=8, ge=5, le=600, description='连续发言最长合并时间（秒，生效上限 8）')
    slow_brain_threshold: int = Field(default=8, ge=1, le=10, description='默认插话严重度门槛（1-10）')
    slow_brain_cooldown: int = Field(default=180, ge=0, le=3600, description='默认主动插话冷却时长（秒）')
    followup_window: int = Field(default=10, ge=0, le=120, description='追问免唤醒窗口（秒）')
    feishu_mode: str = Field(default='mock', description='飞书同步模式（mock/real/webhook）')
    feishu_app_id: str = Field(default='', description='飞书自建应用 App ID')
    feishu_app_secret: str = Field(
        default='', description='飞书自建应用 App Secret（查询时脱敏返回，空串或 ****** 不覆盖原值）'
    )
    feishu_default_chat_id: str = Field(default='oc_demo_product_group', description='默认飞书纪要接收群ID')
    feishu_bot_name: str = Field(default='', description='已绑定飞书机器人名称')
    feishu_bot_avatar: str = Field(default='', description='已绑定飞书机器人头像URL')
    feishu_webhook_url: str = Field(default='', description='飞书群自定义机器人 Webhook 地址')
    feishu_webhook_secret: str = Field(
        default='', description='飞书群自定义机器人签名校验密钥（可选，脱敏返回）'
    )
    llm_api_key_configured: bool = Field(default=False, description='是否已配置大模型 APIKey')
    feishu_app_secret_configured: bool = Field(default=False, description='是否已配置飞书 AppSecret')
    feishu_webhook_secret_configured: bool = Field(default=False, description='是否已配置飞书 Webhook 签名密钥')
    push_feishu_enabled: str = Field(default='1', description='飞书推送通道开关（1开 0关）')
    push_wecom_enabled: str = Field(default='0', description='企微推送通道开关（1开 0关）')
    push_wecom_webhook_url: str = Field(default='', description='企微群机器人 Webhook 地址')
    push_wecom_secret: str = Field(
        default='', description='企微机器人签名密钥（查询时脱敏返回，空串或 ****** 不覆盖原值）'
    )
    push_wecom_secret_configured: bool = Field(default=False, description='是否已配置企微签名密钥')
    push_wecom_delivery_mode: str = Field(
        default='webhook', description='企微投递方式（webhook=群机器人 / app=自建应用私信 / both=双路合并）'
    )
    remind_upcoming_enabled: str = Field(default='1', description='会前提醒总开关（1开 0关）')
    remind_upcoming_lead_minutes: int = Field(default=10, ge=1, le=120, description='会前提醒提前分钟数（1-120）')
    remind_overdue_enabled: str = Field(default='1', description='逾期待办催办总开关（1开 0关）')
    wecom_mode: str = Field(default='mock', description='企微自建应用运行模式（mock/real）')
    wecom_corp_id: str = Field(default='', description='企微自建应用 CorpID')
    wecom_agent_id: str = Field(default='', description='企微自建应用 AgentID')
    wecom_secret: str = Field(default='', description='企微自建应用 Secret（脱敏返回，****** 不覆盖原值）')
    wecom_callback_token: str = Field(default='', description='企微回调 Token（脱敏返回）')
    wecom_callback_aes_key: str = Field(default='', description='企微回调 EncodingAESKey（脱敏返回）')
    wecom_app_base_url: str = Field(default='', description='企微工作台 H5 公网基址（进入会议室链接）')
    wecom_doc_export_enabled: str = Field(default='0', description='企微文档导出扩展开关（0关 1开）')
    wecom_secret_configured: bool = Field(default=False, description='是否已配置企微自建应用 Secret')
    wecom_callback_token_configured: bool = Field(default=False, description='是否已配置企微回调 Token')
    wecom_callback_aes_key_configured: bool = Field(default=False, description='是否已配置企微回调 EncodingAESKey')

    @model_validator(mode='before')
    @classmethod
    def normalize_aliases(cls, data: Any) -> Any:
        """统一兼容 llmApiKey/apiKey、llmFastModel/fastModel 等多种命名，优先保留非空值。"""
        if not isinstance(data, dict):
            return data
        copied = dict(data)
        alias_pairs = (
            ('llmApiKey', 'llm_api_key', ('apiKey', 'api_key')),
            ('llmFastModel', 'llm_fast_model', ('fastModel', 'fast_model')),
            ('llmStrongModel', 'llm_strong_model', ('strongModel', 'strong_model')),
            ('llmFallbackModel', 'llm_fallback_model', ('fallbackModel', 'fallback_model')),
            ('llmApiKeyConfigured', 'llm_api_key_configured', ('hasApiKey', 'has_api_key')),
            ('feishuAppSecretConfigured', 'feishu_app_secret_configured', ('hasFeishuAppSecret', 'has_feishu_app_secret')),
        )
        for camel_primary, snake_primary, fallbacks in alias_pairs:
            primary_val = copied.get(camel_primary)
            if primary_val is None or primary_val == '':
                primary_val = copied.get(snake_primary)
            if primary_val is None or primary_val == '':
                for fb in fallbacks:
                    fb_val = copied.get(fb)
                    if fb_val is not None and fb_val != '':
                        copied[camel_primary] = fb_val
                        break
        return copied


class MeetingTTSPreviewRequestModel(CamelModel):
    """音色试听请求模型（支持未保存表单参数，字段均为可选）。"""

    mode: str | None = Field(default=None, description='AI运行模式（auto/mock/cloud）')
    llm_base_url: str | None = Field(default=None, description='大模型 BaseURL（用于推导语音推理地址）')
    llm_api_key: str | None = Field(default=None, description='大模型 APIKey（空串或 ****** 自动回退已存密钥）')
    tts_provider: str | None = Field(default=None, description='TTS 语音合成供应商')
    tts_voice: str | None = Field(default=None, description='TTS 音色')
    sample_text: str | None = Field(default=None, description='试听文案（留空使用默认文案，最长截断到 120 字）')


class FeishuQrStartRequestModel(CamelModel):
    """发起飞书扫码一键绑定请求模型。"""

    brand: Literal['feishu', 'lark'] = Field(default='feishu', description='飞书版本（feishu国内版 / lark国际版）')


class FeishuQrStartResponseModel(CamelModel):
    """发起飞书扫码一键绑定响应模型。"""

    session_id: str = Field(description='服务端扫码会话ID')
    verification_uri: str = Field(description='供生成二维码或浏览器打开的飞书授权链接')
    user_code: str = Field(default='', description='飞书一次性授权码')
    expires_in: int = Field(default=600, description='二维码有效期（秒）')
    interval: int = Field(default=5, description='建议前端轮询间隔（秒）')
    brand: Literal['feishu', 'lark'] = Field(default='feishu', description='飞书版本')


class FeishuQrPollResponseModel(CamelModel):
    """飞书扫码绑定状态轮询响应模型。"""

    status: Literal['pending', 'completed', 'denied', 'expired', 'failed'] = Field(description='当前扫码状态')
    message: str = Field(default='', description='状态提示文案')
    interval: int = Field(default=5, description='建议下次轮询间隔（秒）')
    app_id: str | None = Field(default=None, description='绑定成功后的飞书 App ID')
    bot_name: str | None = Field(default=None, description='绑定成功后的飞书机器人名称')
    bot_avatar: str | None = Field(default=None, description='绑定成功后的飞书机器人头像URL')
    open_id: str | None = Field(default=None, description='授权人飞书 Open ID')
    tenant_brand: str | None = Field(default=None, description='租户品牌（feishu/lark）')
    feishu_ok: bool | None = Field(default=None, description='凭证即时鉴权是否通过')
    feishu_message: str | None = Field(default=None, description='凭证鉴权提示')
    chats: list[dict[str, Any]] | None = Field(default=None, description='绑定后自动拉取的可选飞书群列表')


class FeishuWebhookTestRequestModel(CamelModel):
    """飞书群机器人 Webhook 发送测试卡片请求模型。"""

    webhook_url: str | None = Field(default=None, description='可选：实时表单中的 Webhook 地址，不传则使用已保存配置')
    webhook_secret: str | None = Field(default=None, description='可选：实时表单中的签名校验密钥')


class InitUploadRequestModel(CamelModel):
    """分片上传 initUpload 请求体（v0.2 桌面客户端上传协议 5.1）。"""

    local_recording_id: str = Field(min_length=1, max_length=128, description='客户端本地录音ID（幂等身份之一）')
    file_name: str = Field(min_length=1, max_length=255, description='原始文件名（含扩展名）')
    content_type: str | None = Field(
        default=None, max_length=64, description='客户端声明的 MIME（空或 octet-stream 时按扩展名规范化）'
    )
    file_size: int = Field(ge=0, description='文件总字节数（0 拒绝，>500MB 返回 413）')
    file_sha256: str | None = Field(default=None, max_length=64, description='可选：整文件 SHA-256（小写hex）')


class CompleteUploadRequestModel(CamelModel):
    """分片上传 completeUpload 请求体（v0.2 桌面客户端上传协议 5.4）。"""

    meeting_id: int = Field(description='会议ID（须与会话归属一致）')
    file_sha256: str | None = Field(default=None, max_length=64, description='整文件 SHA-256（提供则合并后校验）')
    total_chunks: int = Field(ge=1, description='客户端声明的总分片数（须与会话一致）')
    total_bytes: int = Field(ge=0, description='客户端声明的总字节数（须与会话一致）')


class AbortUploadRequestModel(CamelModel):
    """分片上传 abortUpload 请求体（v0.2 桌面客户端上传协议 5.5）。"""

    meeting_id: int = Field(description='会议ID')
    reason: str | None = Field(default=None, max_length=128, description='可选：取消原因（如 user_cancelled）')


class WeComUserBindModel(CamelModel):
    """已绑定企微的用户列表项。"""

    model_config = ConfigDict(from_attributes=True)

    bind_id: int | None = Field(default=None, description='绑定ID')
    user_id: int | None = Field(default=None, description='系统用户ID')
    corp_id: str | None = Field(default=None, description='企业ID')
    wecom_userid: str | None = Field(default=None, description='企微 userid')
    wecom_name: str | None = Field(default=None, description='企微姓名')
    avatar_url: str | None = Field(default=None, description='头像URL')
    dept_name: str | None = Field(default=None, description='部门名称')
    create_time: ApiUtcDateTime | None = Field(default=None, description='绑定时间（UTC）')


class WeComUserBindRequestModel(CamelModel):
    """手动绑定企微用户请求模型。"""

    user_id: int = Field(description='系统用户ID')
    wecom_userid: str = Field(min_length=1, max_length=128, description='企微 userid')
    wecom_name: str = Field(default='', max_length=64, description='企微姓名')
    avatar_url: str = Field(default='', max_length=500, description='头像URL')
    dept_name: str = Field(default='', max_length=128, description='部门名称')
    corp_id: str = Field(default='', max_length=128, description='企业ID（留空取系统配置）')


class WeComLoginRequestModel(CamelModel):
    """企微 OAuth 免登请求模型。"""

    code: str = Field(default='', max_length=256, description='企微 OAuth 临时授权码')
    mock_userid: str | None = Field(default=None, max_length=128, description='mock 模式指定 userid')
    mock_name: str | None = Field(default=None, max_length=64, description='mock 模式指定姓名')


class VoiceprintStatusModel(CamelModel):
    """当前用户声纹状态。"""

    enrolled: bool = Field(default=False, description='是否已建档')
    user_id: int | None = Field(default=None, description='系统用户ID')
    wecom_userid: str | None = Field(default=None, description='企微 userid')
    display_name: str | None = Field(default=None, description='显示姓名')
    speaker_label: str = Field(default='', description='会议中显示的说话人标签（姓名 (工号)）')
    sample_count: int = Field(default=0, description='累计样本数')
    engine_version: str = Field(default='', description='声纹引擎版本')
    dimension: int = Field(default=0, description='声纹向量维度')
    updated_at: ApiUtcDateTime | None = Field(default=None, description='最近更新时间（UTC）')


class BindMeetingSpeakerRequestModel(CamelModel):
    """会议逐字稿说话人批量绑定企微同事请求模型。"""

    speaker_label: str = Field(min_length=1, max_length=64, description='原说话人标签（如 说话人 2）')
    display_name: str = Field(min_length=1, max_length=64, description='真实企微同事姓名')
    wecom_userid: str | None = Field(default=None, max_length=128, description='企微 userid（可选，用于反哺声纹档案）')
    user_id: int | None = Field(default=None, description='系统用户ID（可选）')
    enroll_voiceprint: bool = Field(default=False, description='是否同时把该说话人清晰语音写入声纹档案')
