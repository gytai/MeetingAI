<div align="center">

<img alt="OpenMeeting Logo" src="./frontend/web/src/assets/logo/logo.png" width="96" />

# OpenMeeting (MeetingAI)

### 开源 AI 实时智能会议助手 · 2D 数字人 · 快慢双脑推理 · 声纹分离 · 智能纪要与双通道待办闭环

**Open-Source Real-Time AI Meeting Assistant with Live ASR, Speaker Diarization, 2D Digital Human Avatar, Dual-Brain LLM, Structured Meeting Minutes & Feishu/Lark/WeCom Integration**

<p align="center">
  <a href="https://github.com/gytai/MeetingAI/stargazers">
    <img alt="GitHub Stars" src="https://img.shields.io/github/stars/gytai/MeetingAI?style=flat-square&logo=github" />
  </a>
  <a href="https://github.com/gytai/MeetingAI/network/members">
    <img alt="GitHub Forks" src="https://img.shields.io/github/forks/gytai/MeetingAI?style=flat-square&logo=github" />
  </a>
  <a href="https://github.com/gytai/MeetingAI/issues">
    <img alt="GitHub Issues" src="https://img.shields.io/github/issues/gytai/MeetingAI?style=flat-square" />
  </a>
  <a href="./LICENSE">
    <img alt="License" src="https://img.shields.io/github/license/gytai/MeetingAI?style=flat-square" />
  </a>
  <img alt="Python" src="https://img.shields.io/badge/Python-%E2%89%A53.11-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Async-009688?style=flat-square&logo=fastapi&logoColor=white" />
  <img alt="Vue 3" src="https://img.shields.io/badge/Vue-3.5%20%2B%20TypeScript-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white" />
  <img alt="Database" src="https://img.shields.io/badge/MySQL%20%7C%20PostgreSQL-Redis-4479A1?style=flat-square" />
</p>

<p align="center">
  <a href="#-项目简介">项目简介</a> ·
  <a href="#-核心功能亮点">核心功能</a> ·
  <a href="#-系统架构">系统架构</a> ·
  <a href="#-快速开始">快速开始</a> ·
  <a href="#-可插拔-ai-引擎与配置">AI 引擎配置</a> ·
  <a href="#-目录结构">目录结构</a> ·
  <a href="#-详细文档">详细文档</a>
</p>

</div>

---

## 🌟 项目简介

**OpenMeeting（MeetingAI）** 是一款全栈开源的 **AI 实时智能会议助手与企业级会议纪要平台**，基于 **FastAPI + Vue 3 + TypeScript + Element Plus** 构建，采用现代 **液态玻璃（Liquid Glass）** 视觉风格。

与仅提供“录音转文字”的传统工具不同，OpenMeeting 将 **实时流式语音识别（ASR）**、**神经声纹说话人分离（CAM++ Speaker Diarization）**、**2D 数字人实时交互与毫秒级语音打断（Barge-in）**、**快/慢双脑大模型推理引擎**、**多维会议场景洞察报告** 以及 **飞书/Lark 办公生态闭环** 融为一体：

- **会中**：实时字幕上屏、自动区分发言人；后台“慢思考脑”持续滚动摘要并巡检逻辑漏洞与预算/排期风险；随时语音唤醒（默认“小美同学”）或文字提问，说话时支持随时插话秒停。
- **会后**：自动生成结构化 Markdown 会议纪要、拆解待办行动项、输出杂志风分享卡片与多维场景质量洞察报告，并一键同步至 **飞书云文档 + 飞书群消息卡片 + 飞书任务**。
- **离线**：支持导入多段多格式本地录音文件自动转写与声纹聚类；在线开会遇到网络/AI 服务异常时，自动降级为「录音留存模式」，待服务恢复后一键补转写与重新汇总。
- **零门槛体验**：内置完整 `mock` 演示引擎与拟真发言模拟，**无需配置任何 API Key 即可开箱跑通全链路**；配置阿里云百炼（DashScope）、DeepSeek、OpenAI 或本地 Ollama/vLLM 即可秒切生产云端/私有化模式。

> **适用场景**：企业线下/线上会议室智能助理、产品/技术评审会纪要自动归档、高管周会与项目复盘分析、访谈/播客多说话人录音转写、私有化部署的企业 AI 会议平台。

---

## 📌 当前版本与验收状态

当前 `main` 已完成并验收 P0，最终提交为 `180ac8e`：

- **待办跟进闭环**：会议纪要拆解行动项后可在站内跟踪，飞书任务状态按计划轮询对账并回写；逾期待办按日催办并记录发送结果。
- **飞书 / 企业微信双通道推送**：纪要推送与逾期催办统一走通道开关，企微推送失败会隔离并记录，不阻断飞书主流程。飞书支持云文档、群卡片和任务 v2；企业微信通过群机器人 Webhook 单向推送。
- **数据工程部周会试点**：会议系列填写 `数据工程部周会` 后，新会议可带出上次同系列的未完成待办，用于周会复盘跟进。
- **P1 会前自动化**：暂缓，不纳入当前验收范围。当前版本说明仅覆盖已实现的会中与会后能力。

---

## ✨ 核心功能亮点

### 1. 🎙️ 实时会议室 & 2D 数字人互动（Voice AI & Barge-in）
- **低延迟流式音频链路**：Web 端基于 `AudioWorklet` 采集 `16kHz / 16-bit / 单声道 PCM` 音频帧，通过 WebSocket 双向长连接实时推送至后端，实现亚秒级实时字幕上屏与流式语音播报。
- **2D 数字人多态交互**：内置五态状态机（`LISTENING` 静默旁听 / `THINKING` 思考中 / `SPEAKING` 播报中 / `ALERT` 举手预警 / `FOLLOWUP` 追问窗口），实时振幅驱动口型动画；无云端 TTS 时自动回退至浏览器 Web Speech API。
- **语音唤醒与毫秒级打断（Barge-in）**：支持自定义唤醒词（默认「小美同学」）、回答后免唤醒追问窗口（默认 10s）及文字快捷提问；前端 VAD 检测到持续插话或点击打断时，立即静音并通知后端 `cancel()` 正在执行的 LLM/TTS 协程，按**实际已播字数精准截断上下文记忆**。
- **容灾录音留存**：开麦同时支持分段留存原始音频，当云端服务不可达时自动切换至「录音留存模式」，防止会议内容丢失。

### 2. 🧠 快 / 慢双脑推理引擎（Dual-Brain Architecture）
- **前台快对话脑（Fast Brain）**：绑定极速响应模型（如 `qwen-turbo` / `qwen-flash`），融合实时滚动摘要与近期原话，流式接住现场语音/文字提问。
- **后台慢思考脑（Slow Brain）**：按固定周期定时运行强推理模型（如 `qwen-plus` / `qwen-max`），完成两项后台任务：
  1. **滚动摘要压缩**：持续将长会议压缩为精炼上下文，大幅降低 Token 消耗。
  2. **合理性巡检与风险预警**：围绕数字/逻辑矛盾、排期冲突、遗漏风险及会前预设规则自动打分（1–10 分）。
- **三道防打扰冷静阀门**：通过 **严重度门槛（默认 ≥ 8 分）** + **主动插话冷却锁（Redis TTL，默认 180s）** + **1.5 秒人声喘气间隙检测**，支持「关闭 / 仅弹窗举手 / 允许主动语音插话」三种策略实时切换，并支持参会人对 AI 观点标记「采纳 / 忽略」。

### 3. 🗣️ 实时神经声纹说话人分离（Speaker Diarization）
- **双引擎声纹识别**：
  - **主力引擎（CAM++）**：基于 `sherpa-onnx` 本地推理阿里达摩院 3D-Speaker 中文神经声纹模型（`3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`，192 维文本无关声纹向量），真正按音色区分不同发言人。
  - **兜底引擎（MFCC + F0）**：未安装 `sherpa-onnx` 或缺少模型时，自动平滑降级至纯 NumPy 声学特征引擎，零崩溃运行。
- **会议场景抗误切优化**：内置静音裁剪、有效人声时长门限、冷启动保护、滞回双门槛与 EMA 声纹中心平滑更新。
- **发言人一键重命名**：支持在逐字稿原文页面单条或批量将 `Speaker_1` 重命名为真实参会人姓名并持久化。

### 4. 📂 离线录音导入、断点试听与重新转写
- **多格式批量导入**：支持直接上传一个或多个音视频文件创建会议或追加录音段，覆盖 `.wav`、`.mp3`、`.m4a`、`.mp4`、`.webm`、`.ogg`、`.flac`、`.aac`、`.amr`、`.opus`、`.wma` 等常见格式。
- **自动解码与离线转写**：自动调用 `ffmpeg` / `ffprobe` 提取时长并统一转码为 16kHz PCM，结合云端 ASR 与声纹分离生成完整逐字稿。
- **在线试听与原文导出**：支持 HTTP `Range` 断点拖动在线播放每段会议录音，支持一键导出 UTF-8 纯文本逐字稿（`.txt`）与进度可查的后台「重新转写并汇总」。

### 5. 📝 智能会议纪要、深度场景洞察与分享卡片
- **结构化纪要 & 版本管理**：综合全程逐字稿、采纳观点与问答历史，自动生成结构化 Markdown 纪要并提取负责人/优先级/截止日期完整的行动项（Action Items）；支持在线编辑、原地保存或另存新版本及 `.md` 文件导出。
- **小美智能场景洞察（Scene Analysis）**：自动识别会议场景类型，输出 100 分制综合质量评分，并从 **目标清晰度、风险识别度、决策闭环率、行动可执行性** 四个维度给出深度诊断与改进建议。
- **章节划分 & 发言统计**：自动切分会议核心章节（Chapter List），基于定稿逐字稿计算每位发言人的真实发言次数、有效时长、字符占比与关键观点，并生成**杂志封面级精致分享长图/卡片**。

### 6. 🔗 飞书 / Lark 全链路办公闭环
- **扫码绑定与群聊拉取**：内置飞书 / Lark 扫码绑定会话流程，支持动态拉取企业群聊列表。
- **会后一键同步**：点击“同步飞书”即可联动完成：
  1. 自动创建排版清晰的 **飞书云文档（Docx）**；
  2. 向指定飞书群推送含核心摘要与文档链接的 **交互式消息卡片**；
  3. 将拆解出的行动项自动同步为 **飞书任务 v2** 并返回任务 GUID。
- **Mock / Real 双模式**：无飞书应用凭据时自动运行本地模拟模式，便于开发与演示。

### 7. 🔁 待办跟进闭环 & 飞书 / 企业微信双通道推送
- **统一推送通道**：纪要卡片和逾期催办通过 `module_push` 按开关下发到飞书与企业微信，分别记录通道结果。
- **待办状态闭环**：飞书任务状态每 10 分钟轮询对账并幂等回写站内待办；每日 09:30 扫描逾期未完成事项并按已启用通道催办，已完成和已取消事项不会催办。
- **系列会议复盘**：会议的 `series_key` 可关联同一系列会议，新建会议时带出最近一次会议的未完成待办。数据工程部周会可直接使用 `数据工程部周会` 作为系列值。
- **企业微信能力边界**：企微群机器人仅支持纪要卡片、催办和连通测试等单向推送，不支持企微侧原生任务创建或待办状态回写；待办状态以站内和飞书任务为准。未填写 Webhook 时返回稳定的 mock 回执。

### 8. 🔌 可插拔 AI 供应商 & 企业级底座
- **标准插座架构**：`module_ai/providers` 定义统一的 `BaseASRProvider`、`BaseLLMProvider`、`BaseTTSProvider` 接口，支持在 Web 后台「AI 引擎与飞书配置」页面动态修改配置、连通性测速并实时热生效（敏感 API Key 自动脱敏）。
- **广泛模型兼容**：LLM 层采用标准 OpenAI 兼容协议，开箱支持 **阿里云百炼（Qwen）**、**DeepSeek**、**火山方舟（Doubao）**、**OpenAI** 及 **Ollama / vLLM** 本地部署模型，且支持快/慢/兜底三模型独立配置与故障降级。
- **液态玻璃 UI & 企业级基础设施**：内置现代化 Liquid Glass 主题与完整后台能力（RBAC 权限、部门/岗位/字典管理、操作与登录日志、OAuth 2.0 / OIDC 统一认证中心、插件系统、文件管理、传输层加密、国际化 i18n、代码生成器）。

---

## 🏗️ 系统架构

```mermaid
flowchart TD
    subgraph Client["前端工作台 (Vue 3 + TypeScript + Liquid Glass UI)"]
        Room["实时会议室 (AudioWorklet / VAD / 2D 数字人)"]
        Import["离线录音批量导入 & Range 试听"]
        MinutesUI["纪要编辑 / 场景洞察 / 章节 / 分享卡片"]
    end

    subgraph Backend["FastAPI 异步后端中枢 (backend/)"]
        WS["WebSocket 实时网关 (/ws/meeting/{id})"]
        SM["会话状态机 & 打断控制器 (SessionManager)"]
        Diarizer["实时声纹分离 (CAM++ ONNX / MFCC)"]
        FastBrain["前台快对话脑 (唤醒问答 / 流式播报)"]
        SlowBrain["后台慢思考脑 (滚动摘要 / 风险巡检 / 三道阀门)"]
        Analyzer["纪要生成 & 场景洞察分析 (MinutesGenerator / Analyzer)"]
        Offline["离线解码转写 (FFmpeg + OfflineTranscriber)"]
        MeetingMod["会议/纪要/待办/录音/配置模块 (module_meeting)"]
        DB[("MySQL / PostgreSQL")]
        Redis[("Redis 实时热上下文 & 冷却锁")]
    end

    subgraph Push["统一推送通道 (module_push)"]
        Channels["PushChannel（按开关启用）"]
    end

    subgraph Providers["可插拔 AI 供应商层 (module_ai/providers)"]
        ASR["ASR: 阿里云 Paraformer / Mock"]
        LLM["LLM: OpenAI 兼容 (Qwen / DeepSeek / 火山 / Ollama) / Mock"]
        TTS["TTS: 阿里云 CosyVoice / Browser Web Speech / Mock"]
    end

    subgraph Feishu["飞书 / Lark 生态 (module_feishu)"]
        Docx["飞书云文档 (Docx)"]
        Card["飞书群交互卡片"]
        Task["飞书任务 v2"]
    end

    WeCom["企业微信群机器人 Webhook（仅推送）"]

    Room <-->|"PCM 音频流 / 控制信令 / 字幕 / TTS"| WS
    WS --> SM
    SM <--> Redis
    SM --> Diarizer
    SM --> ASR
    SM --> FastBrain
    SM --> SlowBrain
    FastBrain --> LLM
    FastBrain --> TTS
    SlowBrain --> LLM
    Import --> Offline --> ASR & Diarizer
    MinutesUI <--> MeetingMod
    MeetingMod <--> DB
    MeetingMod --> Analyzer --> LLM
    MeetingMod --> Channels
    Channels --> Docx & Card & Task
    Channels --> WeCom
```

---

## 🛠️ 技术栈

| 层级 | 核心技术 |
| :--- | :--- |
| **后端框架** | Python ≥ 3.11、FastAPI、SQLAlchemy 2.x (Async)、Pydantic v2、Alembic、APScheduler |
| **数据存储** | MySQL 8.0+ / PostgreSQL、Redis 6.2+ |
| **AI 与语音** | OpenAI Compatible API（阿里云百炼 Qwen / DeepSeek / OpenAI / Ollama）、阿里云 Paraformer 实时 ASR、CosyVoice 流式 TTS、`sherpa-onnx`（3D-Speaker CAM++ 声纹）、`ffmpeg` |
| **Web 前端** | Vue 3.5、TypeScript 5.9、Vite 8、Element Plus、Pinia、Vue Router、ECharts、Mermaid、Monaco Editor、Liquid Glass SCSS |
| **移动端** | uni-app + Vue 3 + Tailwind CSS（位于 `frontend/mobile`） |
| **协作集成** | 飞书 / Lark OpenAPI（云文档 Docx、群卡片消息、任务 v2、扫码绑定）与企业微信群机器人 Webhook（仅推送） |

---

## 🚀 快速开始

### 环境要求

- **Python**: `>= 3.11`
- **Node.js**: `22.22.2+` 或 `24.15.0+`（推荐使用 `pnpm`）
- **数据库**: MySQL `>= 8.0`（或 PostgreSQL）
- **缓存**: Redis `>= 6.2`
- **可选依赖**:
  - `ffmpeg` / `ffprobe`：用于离线导入 MP3/M4A/MP4/WebM 等多格式音视频自动转码。
  - `sherpa-onnx`：用于启用本地 CAM++ 神经声纹说话人分离（未安装时自动降级为内置 MFCC 引擎）。

### 1. 克隆仓库

```bash
git clone https://github.com/gytai/MeetingAI.git
cd MeetingAI
```

### 2. 初始化数据库

创建数据库（默认名称 `ruoyi-fastapi`，可在 `.env.dev` 中自定义），按顺序导入底座表与会议 AI 业务表：

```bash
# MySQL 版本
mysql -u root -p ruoyi-fastapi < backend/sql/ruoyi-fastapi.sql
mysql -u root -p ruoyi-fastapi < backend/sql/meeting_ai_init.sql
```

> 若使用 PostgreSQL，先导入 `backend/sql/ruoyi-fastapi-pg.sql`，再参考 `backend/sql/meeting_ai_init.sql` 初始化会议模块数据表与菜单。

已有数据库升级 P0 结构时，在后端目录执行 `alembic upgrade head`，然后按 [推送通道配置说明](./docs/push_channels.md) 补齐推送配置与调度任务。首次全量初始化使用的 `backend/sql/meeting_ai_init.sql` 已包含 P0 相关表、配置和任务种子。

#### v0.2 桌面客户端上传协议升级（必读）

升级到 v0.2 后端时**必须实际应用 0002–0006 全部 Alembic 迁移**：`config/lifecycle.py` 的 `create_all` 既不会给已存在的表补唯一约束，也不会回填数据，仅靠启动服务不会生效。

**真机验证（V1–V17）暂缓**（主人决定）：Windows NSIS 构建、安装放行与权限引导、实录上传、WASAPI、mac dmg 安装等真机项保持未验证记录，清单见 `docs/desktop-client-manual-verification.md`。

```bash
cd backend
alembic upgrade head   # 必须应用到 0006_v02_planned_start_and_wecom_push
alembic current        # 必须显示 0006_v02_planned_start_and_wecom_push，否则视为未升级完成
```

| 迁移 | 作用 | 未应用的后果 |
| --- | --- | --- |
| `0002_v02_upload` | 分片上传会话表与分片表 | 五个分片接口不可用 |
| `0003_v02_meeting_idem` | 建会幂等键映射表 | 离线建会重试会产生重复会议 |
| `0004_v02_upload_idem_unique` | `mt_upload_session` 幂等键唯一约束 | 并发同键 init 仍会产生重复 `uploadId` |
| `0005_v02_meeting_owner_backfill` | 存量会议 `create_by` 回填 | 空 `create_by` 的存量会议对所有人（含原创建者）返回 `MEETING_ACCESS_DENIED` |
| `0006_v02_planned_start_and_wecom_push` | 会议计划开始时间 + 纪要企微推送状态 | 会前 10 分钟提醒永不触发；企微推送状态刷新后回退为「尚未推送」 |

`0005` 的回填规则：`create_by` 为空且 `update_by` 非空时用 `update_by` 回填；两者都为空时**不做猜测**，该会议保持不可写入，需运维手工指定归属：

```sql
-- 列出仍无法确认归属的会议
SELECT meeting_id, title, create_by, update_by, host_user_id FROM mt_meeting
WHERE (create_by IS NULL OR create_by = '') AND del_flag = '0';

-- 手工指定归属（账号为 sys_user.user_name）
UPDATE mt_meeting SET create_by = 'admin', update_by = 'admin' WHERE meeting_id = 12345;
```

也可直接给会议指定主持人（`host_user_id` 命中当前用户即可写）：`UPDATE mt_meeting SET host_user_id = 1 WHERE meeting_id = 12345;`

`0005` 应用后**必须人工排查一次** `create_by` 与 `update_by` 皆空的会议并手工指定归属，否则这些会议对任何账号都返回 `MEETING_ACCESS_DENIED`：

```sql
SELECT meeting_id, title, create_by, update_by, host_user_id FROM mt_meeting
WHERE (create_by IS NULL OR create_by = '') AND (update_by IS NULL OR update_by = '') AND del_flag = '0';
```

其它运维需知悉的前提（协议第 9 节已声明，当前未实现自动治理）：

- **过期上传会话与孤儿分片当前无自动清理任务**：会话 `expires_at` 过期后接口返回 `410 UPLOAD_EXPIRED`，旧会话与分片文件仍留在服务端磁盘，需运维按容量情况定期人工清理 `mt_upload_session` / `mt_upload_chunk` 及其分片目录。
- **建会幂等键无过期时间**：`mt_meeting_idempotency` 的映射长期保留；幂等键绑定的会议被删除后，同键重试返回 `IDEMPOTENCY_KEY_BOUND_TO_DELETED_MEETING`，客户端须改用新键。
- **分片上传并发上限未实现**：同一 `uploadId` 的并发分片由数据库行锁与唯一约束兜底，未做应用层限流。

### 3. 启动后端服务

```bash
cd backend

# 创建并激活虚拟环境
python3 -m venv .venv
source .venv/bin/activate

# 安装依赖（MySQL 使用 requirements.txt，PostgreSQL 使用 requirements-pg.txt）
pip install -r requirements.txt
pip install -e .

# 准备开发配置（若尚未存在 .env.dev，可从模板复制并修改数据库与 Redis 地址）
cp -n .env.example .env.dev

# 一键启动开发环境（默认监听 9199 端口，加载 .env.dev）
./start_dev.sh
```

> 生产环境请复制配置为 `backend/.env.prod`，随后执行 `./start_prod.sh`（默认监听 `9099` 端口）。

### 4. 启动 Web 前端

```bash
cd frontend/web

# 安装依赖
pnpm install

# 启动开发服务器（默认监听 80 端口，自动将 /dev-api 代理到 http://127.0.0.1:9199）
pnpm run dev
```

### 5. 访问系统

- 浏览器访问：`http://localhost`（如修改了 Vite 端口则访问对应端口）
- 默认管理员账号：`admin`
- 默认管理员密码：`admin123`

进入左侧菜单 **「智能会议」** 即可体验：
1. **会议列表**：创建会议或直接上传离线录音建会；
2. **实时会议室**：点击「进入会议室」开启麦克风实时转写（或点击「拟真发言模拟」免麦演示小美唤醒、插话预警与语音打断）；
3. **会议纪要**：查看结构化纪要、小美智能场景洞察、章节划分、精致分享卡片、录音试听与飞书一键同步；
4. **待办行动项**：跟踪会议拆解任务、单条同步飞书任务，并查看状态对账与逾期催办结果；
5. **AI 引擎与飞书配置**：热切换 Mock / Cloud 模式、模型参数和飞书 / 企微推送通道。

> 💡 **关于 Docker Compose**：仓库根目录提供 `docker-compose.my.yml` 与 `docker-compose.pg.yml` 作为部署参考模板；若直接用于当前简化后的 `backend/` 与 `frontend/web/` 目录结构，请先将 compose 文件中的 `context` 路径与 SQL 挂载路径对齐当前目录。

---

## ⚙️ 可插拔 AI 引擎与配置

系统支持 **零配置开箱演示（`mock`）** 与 **生产云端/本地模型（`cloud`）** 无缝切换。所有配置均可在 Web 后台 **「智能会议 → AI 引擎与飞书配置」** 页面可视化管理并支持一键测速，无需重启服务：

| 配置分组 | 配置键 (`sys_config`) | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| **运行模式** | `meeting.ai.mode` | `auto` | `auto`（有密钥走云端，无密钥自动走 Mock）/ `cloud` / `mock` |
| **LLM 接口** | `meeting.ai.llm.base_url` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 任意 OpenAI 兼容接口（阿里云百炼 / DeepSeek / 火山方舟 / OpenAI / Ollama） |
| **LLM 密钥** | `meeting.ai.llm.api_key` | *(留空读取 `DASHSCOPE_API_KEY`)* | 后台脱敏存储，支持环境变量兜底 |
| **快/慢/兜底模型** | `llm.fast_model` / `strong_model` / `fallback_model` | `qwen-turbo` / `qwen-plus` / `qwen-turbo` | 分别负责实时对话、慢思考挑错与纪要分析、异常降级兜底 |
| **流式 ASR** | `meeting.ai.asr.provider` / `asr.model` | `aliyun_paraformer` / `paraformer-realtime-v2` | 实时与离线语音转写模型 |
| **流式 TTS** | `meeting.ai.tts.provider` / `tts.voice` | `aliyun_cosyvoice` / `cosyvoice-v3-flash:longxiaochun` | 2D 数字人流式语音合成音色 |
| **慢思考阀门** | `slow_brain.interval` / `threshold` / `cooldown` | `25s` / `8分` / `180s` | 巡检周期、主动插话严重度门槛与冷却时长 |
| **飞书联动** | `meeting.feishu.mode` / `app_id` / `app_secret` | `mock` / *(空)* | 设为 `real` 并填写飞书自建应用凭据后启用真实云文档/群卡片/任务同步 |
| **推送通道开关** | `meeting.push.feishu.enabled` / `meeting.push.wecom.enabled` | `1` / `0` | 分别控制飞书与企微的纪要推送、待办催办；两路可同时开启 |
| **企微 Webhook** | `meeting.push.wecom.webhook_url` | *(留空)* | 企业微信群机器人地址；留空时企微通道返回 mock 回执 |
| **企微签名密钥** | `meeting.push.wecom.secret` | *(留空)* | 可选的企微机器人签名密钥，后台保存和展示时脱敏 |

企微配置在 **「智能会议 → AI 引擎与飞书配置 → 推送通道」** 中填写并可发起连通测试。README 不保存任何 Webhook、密钥或凭证值。

### 本地神经声纹模型（可选增强）

仓库 `backend/assets/models/` 默认指向阿里达摩院 3D-Speaker 中文声纹模型 `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`，也可通过环境变量 `MEETING_SPEAKER_MODEL_PATH` 指定自定义路径。

---

## 📁 目录结构

```text
MeetingAI/
├── backend/                                # FastAPI 异步后端工程
│   ├── module_ai/                          # AI 核心引擎（快/慢双脑、声纹分离、纪要分析、离线转写）
│   │   ├── fast_brain.py                   # 前台快对话脑（唤醒问答、流式回复）
│   │   ├── slow_brain.py                   # 后台慢思考脑（滚动摘要、合理性巡检、三道阀门）
│   │   ├── session_manager.py              # 实时会议会话状态机与 Barge-in 打断控制
│   │   ├── speaker_diarizer.py             # CAM++ 神经声纹 / MFCC 双引擎说话人分离
│   │   ├── offline_transcriber.py          # FFmpeg 解码与多格式离线录音转写
│   │   ├── minutes_generator.py            # 结构化会议纪要与行动项生成
│   │   ├── minutes_analyzer.py             # 场景洞察评分、章节划分与发言统计分析
│   │   └── providers/                      # 可插拔供应商（OpenAI 兼容 LLM / 阿里云 ASR & TTS / Mock）
│   ├── module_meeting/                     # 会议业务模块（Controller / Service / DAO / Entity）
│   ├── module_feishu/                      # 飞书开放平台联动（云文档 / 群卡片 / 任务 v2 / 扫码绑定）
│   ├── module_push/                        # 统一推送通道（飞书 / 企业微信）
│   ├── module_admin/                       # 企业级基础管理（RBAC / 字典 / 参数 / 日志 / 监控）
│   ├── module_identity/                    # OAuth 2.0 / OIDC 统一认证中心
│   ├── module_plugin/                      # 插件生命周期管理与运行时
│   ├── sql/                                # 数据库初始化脚本（含 meeting_ai_init.sql）
│   ├── tests/                              # 后端单元测试与会议 AI 端到端测试
│   ├── start_dev.sh                        # 开发环境一键启动脚本
│   └── start_prod.sh                       # 生产环境一键启动脚本
├── frontend/
│   ├── web/                                # Vue 3 + TypeScript + Element Plus 管理端（液态玻璃主题）
│   │   └── src/views/meeting/              # 会议列表、实时会议室、纪要与场景洞察、待办、AI 配置
│   └── mobile/                             # uni-app + Vue 3 移动端工程
├── docs/                                   # 架构设计、API 契约与 Prompt 工程文档
├── test/                                   # 跨工程自动化测试与契约测试
├── docker-compose.my.yml                   # MySQL Docker Compose 参考模板
└── docker-compose.pg.yml                   # PostgreSQL Docker Compose 参考模板
```

---

## 📚 详细文档

- [完整系统架构与产品设计方案](./docs/meeting_assistant_design.md) — 双脑架构、回声消除、语音打断、成本测算与状态机详解
- [REST & WebSocket 详细接口规范](./docs/meeting_ai_api_spec.md) — 会议/纪要/待办/配置 REST 接口、WebSocket 信令协议与 Redis Key 规范
- [AI Prompt 工程文档](./docs/meeting_ai_prompts.md) — 快慢双脑、纪要生成与场景分析提示词设计
- [推送通道配置说明](./docs/push_channels.md) — 飞书 / 企微开关、Webhook 配置、能力边界与存量库升级
- [后端 CLI 使用说明](./backend/docs/cli_usage.md)
- [统一认证中心（OIDC / OAuth 2.0）接入指南](./backend/docs/unified_authentication_developer_guide.md)
- [传输层加解密配置说明](./backend/docs/transport_crypto_config.md)
- [插件开发指南](./backend/docs/plugin_development.md)

---

## 🧪 运行测试

```bash
# 运行后端会议 AI、录音与纪要分析测试
cd backend
.venv/bin/pytest tests/test_meeting_ai_e2e.py tests/test_meeting_recordings.py tests/test_minutes_analyzer.py

# 运行 P0 推送通道与待办闭环测试
.venv/bin/pytest tests/module_push

# 运行 Web 前端类型检查与单元测试
cd frontend/web
pnpm run typecheck
pnpm run test
```

---

## 🏷️ 关键词 / GitHub Topics

> 建议在 GitHub 仓库右侧 **About → Topics** 中添加以下标签以提升搜索排名：

`ai-meeting-assistant` `meeting-minutes` `speech-to-text` `asr` `speaker-diarization` `sherpa-onnx` `digital-human` `voice-assistant` `barge-in` `llm` `qwen` `dashscope` `feishu` `lark` `fastapi` `vue3` `typescript` `element-plus` `open-source`

---

## 🙏 致谢与开源协议

- 本项目底座基于开源框架 [RuoYi-FastAPI](https://github.com/insistence/RuoYi-FastAPI) 与 [RuoYi-Vue3](https://github.com/yangzongzhuan/RuoYi-Vue3) 构建，感谢上游开源社区的优秀工作。
- 声纹说话人分离基于 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 与阿里达摩院 3D-Speaker CAM++ 模型。
- 本项目基于 [MIT License](./LICENSE) 开源，欢迎 Star、Fork 与提交 Pull Request！
