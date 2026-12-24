<div align="center">

<img alt="OpenMeeting Logo" src="./frontend/web/src/assets/logo/logo.png" width="96" />

# OpenMeeting (MeetingAI)

### 开源 AI 实时智能会议助手 · 双脑推理 · 声纹分离 · 2D 数字人 · 多端协同与企微/飞书闭环

**Open-Source Real-Time AI Meeting Assistant with Live ASR, Neural Speaker Diarization, 2D Digital Human, Dual-Brain LLM, Desktop Recorder, WeCom Closed Loop & Feishu/Lark Integration**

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
  <img alt="Electron" src="https://img.shields.io/badge/Electron-Desktop-47848F?style=flat-square&logo=electron&logoColor=white" />
  <img alt="Database" src="https://img.shields.io/badge/MySQL%208.0%2B%20%7C%20PostgreSQL-Redis-4479A1?style=flat-square" />
</p>

<p align="center">
  <a href="#-项目简介与多端形态">项目简介</a> ·
  <a href="#-核心功能">核心功能</a> ·
  <a href="#-系统架构">系统架构</a> ·
  <a href="#-技术栈总览">技术栈</a> ·
  <a href="#-快速开始">快速开始</a> ·
  <a href="#-配置说明与独立连通性测试">配置说明</a> ·
  <a href="#-项目目录结构">目录结构</a> ·
  <a href="#-详细文档索引">详细文档</a> ·
  <a href="#-测试与验证">测试</a>
</p>

</div>

---

## 🌟 项目简介与多端形态

**OpenMeeting（MeetingAI）** 是一款全栈开源的 AI 实时智能会议助手与会议纪要协作平台，基于 **FastAPI + Vue 3 + TypeScript + Element Plus** 构建，采用现代液态玻璃（Liquid Glass）视觉风格，覆盖「会前预定 → 会中实时转写与提醒 → 会后纪要/洞察/待办 → 企业微信/飞书办公生态闭环」完整链路。

系统默认提供零配置的 `mock` 演示引擎，**无需任何 API Key 即可开箱跑通全链路**；配置阿里云百炼（DashScope）、DeepSeek、火山方舟、OpenAI 或本地 Ollama/vLLM，以及阿里云实时 ASR / CosyVoice TTS 后可无缝切换生产模式。

### 多端形态与适用场景

| 端形态 | 位置 | 入口与能力 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **Web 管理台** | `frontend/web` | 会议管理、实时会议室、离线录音导入、纪要与洞察、待办跟进、AI 与推送配置、企业级后台管理 | 会议室大屏/电脑、管理员配置与会议归档 |
| **企微移动端 H5 工作台** | `frontend/web/src/views/meeting/mobile`（路由 `/m/*`） | 企微 OAuth2 免登、会议预定、移动录音/查字幕、纪要查看、待办销项、声纹建档 | 企业微信工作台内随时开会、看纪要、处理待办 |
| **Electron 桌面客户端** | `frontend/desktop` | 会议室前台录音、分片断点续传、断网队列、纪要编辑与待办管理、提醒通知、托盘运行 | 会议室电脑现场长时录音、弱网/断网场景 |
| **可选 uni-app 移动壳** | `frontend/mobile` | 基于 RuoYi 通用移动端工程，可按需扩展或打包多端小程序/App | 需要独立移动端壳或二次开发时选用 |

> **场景建议**：临时 5–20 分钟的面聊可直接用企业微信 H5 开录；超过半小时的正式会议推荐使用会议室电脑 Web 端或 Electron 桌面客户端搭配全向麦稳定录制，手机端用于查看字幕、纪要与待办。

---

## ✨ 核心功能

### 1. 实时会议室 & 2D 数字人

- **低延迟流式音频链路**：Web 端基于 `AudioWorklet` 采集 `16kHz / 16-bit / 单声道 PCM`，经 WebSocket 双向长连接实时推流，亚秒级字幕上屏与流式语音播报。
- **2D 数字人多态交互**：内置五态状态机（`LISTENING` / `THINKING` / `SPEAKING` / `ALERT` / `FOLLOWUP`），振幅驱动口型与表情；无云端 TTS 时自动回退浏览器 Web Speech API。
- **语音唤醒与毫秒级打断（Barge-in）**：支持自定义唤醒词（默认「小美同学」）、回答后免唤醒追问窗口（默认 10s）与文字快捷提问；检测到持续插话或点击打断时立即静音，并通知后端取消正在执行的 LLM/TTS 协程，按**实际已播字数精准截断上下文记忆**。
- **容灾录音留存**：开麦同时分段留存原始音频，云端服务不可达时自动切换至「录音留存模式」，恢复后可一键补转写与重新汇总。

### 2. 快 / 慢双脑推理引擎与三道防打扰阀门

- **前台快对话脑（Fast Brain）**：绑定低延迟模型（如 `qwen-turbo`），融合实时滚动摘要与近期原话，流式应答现场语音/文字提问。
- **后台慢思考脑（Slow Brain）**：首句定稿后等 2 秒合并发言、持续发言最迟 8 秒触发（旧配置 25s 按 8s 处理，5~8s 可调），用强推理模型（如 `qwen-plus`）完成滚动摘要压缩与合理性巡检，围绕逻辑矛盾、数据异常、排期冲突、遗漏风险、预设规则与常识事实给出 1–10 分严重度评估；提醒卡先落库下发，再等待语音插话时机。
- **三道防打扰冷静阀门**：严重度门槛（默认 ≥ 8 分）+ 主动插话冷却锁（Redis TTL，默认 180s）+ 1.5s 人声喘气间隙检测；支持「关闭 / 仅弹窗举手 / 允许主动语音插话」三种策略实时切换，并支持参会人对观点标记「采纳 / 忽略」。

### 3. 实时神经声纹分离与个人 5 秒声纹建档

- **双引擎声纹识别**：主力引擎基于 `sherpa-onnx` 本地推理阿里达摩院 3D-Speaker 中文神经声纹模型（`3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`，192 维文本无关向量）；未安装 `sherpa-onnx` 或缺少模型时自动降级为纯 NumPy 的 MFCC + F0 兜底引擎，零崩溃运行。
- **会议抗误切优化**：静音裁剪、有效人声时长门限、冷启动保护、滞回双门槛与 EMA 声纹中心平滑更新。
- **员工个人声纹档案**：移动端 `/m/voiceprint` 支持朗读约 5 秒完成个人声纹建档（支持多次 EMA 增量合并、删除重建）；开会时加载本场参会人声纹锚点实现「听声辨人」，命中后直接显示真实姓名，并支持逐字稿说话人批量绑定/重命名。

### 4. 桌面客户端（Electron）分片断点续传 & 多格式离线录音导入

- **Electron 现场录音**：从会议室电脑直接采集麦克风（macOS 仅麦克风，Windows 可选麦克风 + WASAPI loopback 系统声音采集助手），本地音频按 4MB 明文块以 AES-256-GCM 加密落盘，支持暂停、素材校验、系统通知与托盘后台运行。
- **500MB 分片断点续传**：单文件上限 500MB、固定 4MB 分片、同一会议可追加多段；上传前先 `queryChunks` 只补缺失分片，断网自动退避重试，401 登录过期暂停队列并保留本地会议/录音/`uploadId`/分片元数据，重新登录后先查询再续传；上传成功后本地副本保留 7 天自动清理。
- **多格式离线录音导入**：Web 管理端及后端离线转写支持 `.wav`、`.mp3`、`.m4a`、`.mp4`、`.webm`、`.ogg`、`.flac`、`.aac`、`.amr`、`.opus`、`.wma` 等常见音视频格式，自动用 `ffmpeg` / `ffprobe` 提取时长并转码为 16kHz PCM，结合 ASR 与声纹分离生成逐字稿，支持 HTTP `Range` 断点试听、UTF-8 文本导出与后台重新转写汇总。
- **桌面端会议前台**：支持会议室现场录音后自动转写、纪要查看与编辑（原地保存/另存新版本）、逐字稿发言人重命名、行动项状态管理、会前/逾期待办提醒与系列会议遗留待办展示。

### 5. 智能会议纪要、多维场景洞察与分享卡片

- **结构化纪要与版本管理**：综合逐字稿、采纳观点与问答历史，自动生成 Markdown 纪要并拆分含负责人/优先级/截止日期的行动项；支持在线编辑、原地保存或另存新版本及 `.md` 导出。
- **小美智能场景洞察**：识别会议场景类型，给出 100 分制综合质量评分，并从目标清晰度、风险识别度、决策闭环率、行动可执行性四个维度输出诊断与改进建议。
- **章节划分、发言统计与分享卡片**：自动切分会议章节，基于定稿逐字稿统计各发言人的发言次数、有效时长与关键观点，并生成杂志风分享长图/卡片。

### 6. 企业微信全闭环与移动端 H5 工作台

- **OAuth2 免登与身份绑定**：企业微信工作台打开 H5 自动走 OAuth2 静默免登，用 `code` 换取 `wecom_userid`，自动关联或创建系统账号与绑定关系；支持 JS-SDK 选人组件与手动绑定。
- **企微日程同步**：会议预定/改期/取消时调用企微日程 API（`oa/schedule/add|update|del`）写入或更新参会人企微日历，并记录日程 ID。
- **会前提醒与待办预览**：定时任务每分钟扫描即将开始的会议（默认提前 10 分钟，可由配置调整），通过自建应用私信参会人提醒卡片，附带「同系列上次未完成待办」预览与一键进入会议室入口，靠 `pre_remind_sent` 幂等防重。
- **自建应用精准私信与待办交互卡片原地销项**：纪要分发按参会人/责任人精准私信；待办以交互卡片下发责任人，点击按钮触发加密回调 `template_card_event`，后端验签解密后更新待办状态并调用 `update_template_card` 原地更新卡片；逾期催办每日自动私信责任人（未绑定时回退主持人），发送结果记录到催办流水。
- **投递方式与群机器人**：企微支持 `webhook` / `app` / `both` 统一投递方式；群机器人 Webhook 可作为大群同步或提醒的副通道。
- **移动端 H5 工作台 `/m/*`**：包含 `/m/auth`（企微免登）、`/m/home`（首页）、`/m/book`（预定会议并同步企微日程）、`/m/room/:meetingId`（移动录音与实时字幕）、`/m/minutes/:minutesId`（纪要）、`/m/todos`（我的待办销项）、`/m/voiceprint`（个人声纹建档）。

### 7. 飞书 / Lark 联动

- **两种接入方式**：群机器人 Webhook 模式支持 30 秒快速接入（填写 Webhook 即可推送纪要卡片/测试卡片，无需自建应用）；也可扫码一键绑定飞书自建应用，凭证自动保存并即时生效。
- **会后一键同步**：自动创建排版清晰的飞书云文档（Docx）、向指定群推送交互式消息卡片、将行动项同步为飞书任务 v2 并返回任务 GUID，支持动态拉取群聊列表与默认群设置。
- **状态轮询对账**：定时任务每 10 分钟拉取飞书任务状态并幂等回写站内待办；`mock` / `webhook` / `real` 多模式可选，未配置真实凭据时可本地演示。

### 8. 可插拔 AI 供应商 & 独立连通性测试

- **标准插座架构**：`module_ai/providers` 定义统一的 `BaseASRProvider`、`BaseLLMProvider`、`BaseTTSProvider` 接口；支持在 Web 后台「AI 引擎与飞书配置」页动态读写 `sys_config`、热刷新 `AIProviderFactory` 缓存，敏感密钥自动脱敏返回且留空/掩码提交不会覆盖原值。
- **广泛模型兼容**：LLM 采用 OpenAI 兼容协议，开箱支持阿里云百炼（Qwen）、DeepSeek、火山方舟、OpenAI 及 Ollama/vLLM 本地模型；快对话、慢思考/纪要、兜底三模型可独立配置并支持故障降级。
- **独立连通性测试**：配置页按模块拆分为各自独立的测试入口与就地结果反馈——大模型（`POST /meeting/config/llm/test`）、语音识别 ASR（`POST /meeting/config/speech/test`）、飞书（`POST /meeting/config/feishu/test` 与群机器人测试卡片）、企业微信（群机器人 `POST /meeting/config/wecom/webhook/test` 与自建应用 `POST /wecom/test`）；全部支持表单未保存的实时参数测试（脱敏/空密钥自动回退已存密钥），各自测试各自的、互不干扰。
- **企业级底座**：内置 RBAC 权限、部门/岗位/字典管理、操作与登录日志、OAuth 2.0 / OIDC 统一认证中心、插件系统、文件管理、传输层加密、国际化（i18n）与代码生成器。

---

## 🏗️ 系统架构

```mermaid
flowchart TD
    subgraph Clients["客户端形态"]
        Web["Web 管理台 (Vue 3 + Element Plus)"]
        H5["企微移动端 H5 工作台 (/m/*)"]
        Desktop["Electron 桌面客户端 (现场录音 / 断点续传)"]
        Uni["可选 uni-app 移动壳 (frontend/mobile)"]
    end

    subgraph Backend["FastAPI 异步后端 (backend/)"]
        API["REST API & WebSocket 网关"]
        Meeting["module_meeting：会议 / 纪要 / 待办 / 录音 / 配置 / 定时任务"]
        AI["module_ai：快慢双脑 / 声纹分离 / 离线转写 / 纪要分析"]
        WeComMod["module_wecom：OAuth 免登 / 日程 / 私信卡片 / 回调验签"]
        FeishuMod["module_feishu：云文档 / 群卡片 / 任务 v2 / 扫码绑定"]
        Push["module_push：统一推送通道 (飞书 / 企业微信)"]
        Admin["module_admin / module_identity / module_plugin"]
    end

    DB[("MySQL 8.0+ / PostgreSQL")]
    Redis[("Redis 6.2+ 热上下文 / 会话 / 冷却锁")]

    subgraph AIProviders["可插拔 AI 供应商"]
        ASR["ASR：阿里云 Paraformer / Mock"]
        LLM["LLM：OpenAI 兼容 (Qwen / DeepSeek / 豆包 / OpenAI / Ollama / vLLM) / Mock"]
        TTS["TTS：阿里云 CosyVoice / 浏览器 Web Speech / Mock"]
        Diar["本地声纹：sherpa-onnx CAM++ / MFCC 兜底"]
    end

    subgraph WeComEco["企业微信生态"]
        WeComAuth["OAuth2 静默免登 & JS-SDK 选人"]
        WeComSchedule["企微日程 API (oa/schedule/*)"]
        WeComMsg["应用消息 & 待办交互卡片"]
        WeComCallback["模板卡片回调 & 原地销项"]
        WeComBot["群机器人 Webhook (单向推送)"]
    end

    subgraph FeishuEco["飞书 / Lark 生态"]
        FeishuDoc["云文档 Docx"]
        FeishuCard["群交互卡片"]
        FeishuTask["任务 v2"]
        FeishuWebhook["群机器人 Webhook"]
    end

    Web <--> API
    H5 <--> API
    Desktop <--> API
    Uni -.-> API
    API --> Meeting
    API --> AI
    Meeting <--> DB
    Meeting <--> Redis
    AI <--> Redis
    AI --> ASR
    AI --> LLM
    AI --> TTS
    AI --> Diar
    Meeting --> Push
    Push --> FeishuMod
    Push --> WeComMod
    FeishuMod --> FeishuDoc
    FeishuMod --> FeishuCard
    FeishuMod --> FeishuTask
    FeishuMod --> FeishuWebhook
    WeComMod --> WeComAuth
    WeComMod --> WeComSchedule
    WeComMod --> WeComMsg
    WeComMod --> WeComCallback
    WeComMod --> WeComBot
    Admin --> DB
```

---

## 🛠️ 技术栈总览

| 层级 | 核心技术 |
| :--- | :--- |
| **后端框架** | Python ≥ 3.11、FastAPI、SQLAlchemy 2.x（Async）、Pydantic v2、Alembic、APScheduler、Uvicorn |
| **数据存储** | MySQL 8.0+ / PostgreSQL、Redis 6.2+ |
| **AI 与语音** | OpenAI Compatible API（阿里云百炼 Qwen / DeepSeek / 火山方舟 / OpenAI / Ollama）、阿里云 Paraformer 实时 ASR、CosyVoice 流式 TTS、`sherpa-onnx`（3D-Speaker CAM++ 声纹）、`ffmpeg` / `ffprobe` |
| **Web 管理台** | Vue 3.5、TypeScript 5.9、Vite 8、Element Plus、Pinia、Vue Router、ECharts、Mermaid、Monaco Editor、Liquid Glass SCSS |
| **企微移动端 H5** | Vue 3 + Vite + Element Plus 移动布局（`/m/*`）、企微 OAuth2 / JS-SDK、Screen Wake Lock、`AudioWorklet` |
| **Electron 桌面客户端** | Electron 45、electron-vite 6、Vue 3、TypeScript 5.9、Element Plus、Vue Router、electron-builder、Vitest |
| **可选 uni-app 移动壳** | uni-app + Vue 3 + TypeScript + Pinia + Tailwind CSS（位于 `frontend/mobile`） |
| **协作集成** | 企业微信自建应用（OAuth2、日程、应用消息、交互卡片回调）与企业微信群机器人 Webhook；飞书 / Lark OpenAPI（云文档 Docx、群卡片、任务 v2、扫码绑定、Webhook） |

---

## 🚀 快速开始

### 环境要求

- **Python**: `>= 3.11`
- **Node.js**: `22.22.2+` 或 `24.15.0+`（Web / 移动端推荐 `pnpm`，桌面端使用 `npm`）
- **数据库**: MySQL `>= 8.0`（或 PostgreSQL）
- **缓存**: Redis `>= 6.2`
- **可选依赖**:
  - `ffmpeg` / `ffprobe`：多格式离线录音转码与时长探测。
  - `sherpa-onnx` + CAM++ 模型：启用本地神经声纹（未安装时自动降级 MFCC）。

### 1. 克隆仓库

```bash
git clone https://github.com/gytai/MeetingAI.git
cd MeetingAI
```

### 2. 初始化数据库与 Alembic 迁移

创建数据库（默认名称 `ruoyi-fastapi`，可在 `.env.dev` 中自定义）。**全新安装**按顺序导入底座表与会议业务表，脚本已包含最新表结构与 `alembic_version = 0007_wecom_closed_loop`：

```bash
# MySQL
mysql -u root -p ruoyi-fastapi < backend/sql/ruoyi-fastapi.sql
mysql -u root -p ruoyi-fastapi < backend/sql/meeting_ai_init.sql
```

> PostgreSQL：先导入 `backend/sql/ruoyi-fastapi-pg.sql`，再按相同数据模型初始化会议表、配置与调度任务（可参考 `meeting_ai_init.sql` 并替换为 PG 语法）。

**已有数据库升级**请在 `backend/` 目录执行迁移并确认版本：

```bash
cd backend
alembic upgrade head
alembic current   # 期望显示 0007_wecom_closed_loop (head)
```

> 启动时 `config/lifecycle.py` 的 `create_all` 不会为已存在表补列/补约束，也不会回填数据；升级必须实际应用 Alembic 迁移。

<details>
<summary>📋 迁移清单（0001–0007）与 0005 存量会议归属排查 SQL</summary>

| 迁移版本 | 作用 |
| :--- | :--- |
| `0001_p0_push` | 待办闭环：`mt_meeting.series_key` 系列字段，新建催办记录表 `mt_action_reminder` |
| `0002_v02_upload` | 桌面端分片上传：`mt_upload_session` 会话表与 `mt_upload_chunk` 分片表 |
| `0003_v02_meeting_idem` | 离线建会幂等键映射表 `mt_meeting_idempotency` |
| `0004_v02_upload_idem_unique` | `mt_upload_session` 幂等键唯一约束 |
| `0005_v02_meeting_owner_backfill` | 存量会议 `create_by` 回填（详见下方 SQL） |
| `0006_v02_planned_start_and_wecom_push` | 会议计划开始时间 `planned_start_time` + 纪要企微推送状态字段 |
| `0007_wecom_closed_loop` | 企微全闭环：会议计划结束时间/地点/日程 ID/会前提醒标记；待办企微责任人与卡片任务 ID/完成时间；新建 `mt_wecom_user_bind`、`mt_meeting_attendee`、`mt_user_voiceprint` |

**0005 回填规则**：`create_by` 为空且 `update_by` 非空时用 `update_by` 回填；两者都为空时不做猜测，保持为空，需运维手工指定归属，否则该会议对任何账号都不可写入：

```sql
-- 列出仍无法确认归属的会议
SELECT meeting_id, title, create_by, update_by, host_user_id
FROM mt_meeting
WHERE (create_by IS NULL OR create_by = '')
  AND (update_by IS NULL OR update_by = '')
  AND del_flag = '0';

-- 手工指定归属（账号为 sys_user.user_name）
UPDATE mt_meeting SET create_by = 'admin', update_by = 'admin' WHERE meeting_id = 12345;

-- 或指定主持人（host_user_id 命中当前用户即可写）
UPDATE mt_meeting SET host_user_id = 1 WHERE meeting_id = 12345;
```

**运维提示**

- 过期上传会话与孤儿分片当前无自动清理任务：`expires_at` 过期后接口返回 `410 UPLOAD_EXPIRED`，旧会话与分片文件仍留在服务端磁盘，需按容量情况定期人工清理 `mt_upload_session` / `mt_upload_chunk` 及其分片目录。
- 建会幂等键映射长期保留；幂等键绑定的会议被删除后，同键重试返回 `IDEMPOTENCY_KEY_BOUND_TO_DELETED_MEETING`，客户端应改用新键。
- 单文件上限 500MB；同一会议默认可追加多段录音，不设固定累计上限。

</details>

### 3. 启动后端服务

```bash
cd backend

# 创建虚拟环境并安装依赖（MySQL 用 requirements.txt，PostgreSQL 用 requirements-pg.txt）
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .

# 准备开发配置
cp .env.example .env.dev
# 按本机修改数据库与 Redis 地址；开发端口请设置为 APP_PORT=9199（与前端代理一致）

# 一键启动开发环境（加载 .env.dev）
./start_dev.sh
```

生产环境请复制配置为 `backend/.env.prod`（默认 `APP_PORT=9099`），随后执行 `./start_prod.sh`。

### 4. 启动前端

**Web 管理台**（同时提供企微移动端 H5 路由 `/m/*`）：

```bash
cd frontend/web
pnpm install
pnpm run dev
# 默认监听 80 端口，/dev-api 代理到 http://127.0.0.1:9199
```

- Web 入口：`http://localhost`
- 企微 H5 工作台：`http://localhost/m/home`（企微内通过 `/m/auth` 走 OAuth2 免登；需在后端配置 `meeting.wecom.app_base_url` 为外部可访问基址）

**Electron 桌面客户端**：

```bash
cd frontend/desktop
npm install
npm run dev            # 开发启动
npm run typecheck      # 类型检查
npm run test           # 单元测试

# 打包（打包机网络受限时可设置 ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/）
npm run build:mac      # macOS dmg
npm run build:win      # Windows NSIS（需在 Windows 真机执行）
npm run build:all      # macOS + Windows
```

**可选 uni-app 移动壳**（`frontend/mobile`）：

```bash
cd frontend/mobile
pnpm install
pnpm run dev:h5        # 或 dev:mp-weixin / build:h5 / build:mp-weixin
```

### 5. 默认账号与首次体验

- 默认管理员账号：`admin`
- 默认管理员密码：`admin123`

进入左侧菜单 **「智能会议」** 即可体验：

1. **会议列表**：创建会议（填写计划时间、地点、系列与参会人）或上传离线录音建会；
2. **实时会议室**：开启麦克风实时转写，或使用「拟真发言模拟」免麦演示唤醒、预警与语音打断；
3. **会议纪要**：查看结构化纪要、场景洞察、章节与分享卡片、录音试听、飞书同步与企微分发；
4. **待办行动项**：跟踪任务状态、同步飞书任务，查看逾期催办记录；
5. **AI 引擎与飞书配置**：切换 Mock/Cloud、模型/语音参数、飞书与企微通道、自动提醒，并分别测试连通性；
6. **企微移动端**：浏览器或企业微信内打开 `/m/home`，扫码/授权免登后体验预定、录音、纪要、待办与声纹建档。

> 💡 **关于 Docker Compose**：根目录的 `docker-compose.my.yml` / `docker-compose.pg.yml` 为部署参考模板，其中 `context` 与 SQL 挂载路径沿用上游目录布局；直接用于当前 `backend/` 与 `frontend/web/` 结构前请先对齐路径。

---

## ⚙️ 配置说明与独立连通性测试

所有业务配置均可在 Web 后台 **「智能会议 → AI 引擎与飞书配置」** 页面可视化管理、保存后热生效，敏感密钥脱敏返回。README 不包含任何真实 API Key、Webhook URL、Secret 或 Token。

| 配置分组 | 配置键（`sys_config`） | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| **AI 运行模式** | `meeting.ai.mode` | `auto` | `auto`（有密钥走云端，否则 Mock）/ `cloud` / `mock` |
| **大模型接口** | `meeting.ai.llm.provider` / `llm.base_url` | `openai_compat` / `https://dashscope.aliyuncs.com/compatible-mode/v1` | 任意 OpenAI 兼容网关 |
| **大模型密钥** | `meeting.ai.llm.api_key` | *(空，可回退环境变量 `DASHSCOPE_API_KEY`)* | 后台脱敏存储，空值/掩码提交保持原值 |
| **快/慢/兜底模型** | `meeting.ai.llm.fast_model` / `strong_model` / `fallback_model` | `qwen-turbo` / `qwen-plus` / `qwen-turbo` | 实时对话 / 慢思考与纪要 / 异常降级 |
| **流式 ASR** | `meeting.ai.asr.provider` / `asr.model` | `aliyun_paraformer` / `paraformer-realtime-v2` | 实时与离线语音识别 |
| **流式 TTS** | `meeting.ai.tts.provider` / `tts.voice` | `aliyun_cosyvoice` / `cosyvoice-v3-flash:longxiaochun` | 数字人语音合成（可选 `browser_tts`） |
| **双脑与追问** | `meeting.ai.slow_brain.interval` / `threshold` / `cooldown` / `followup_window` | `8` / `8` / `180` / `10` | 连续发言最长合并时间（秒，生效上限 8，旧值 25 按 8 处理）、严重度门槛、冷却（秒）、免唤醒追问窗口（秒） |
| **飞书模式与凭据** | `meeting.feishu.mode` / `app_id` / `app_secret` / `default_chat_id` | `mock` / *(空)* / *(空)* / `oc_demo_product_group` | 模式支持 `mock` / `webhook` / `real`；支持扫码绑定 |
| **飞书群机器人** | `meeting.feishu.webhook_url` / `webhook_secret` | *(空)* | Webhook 模式推送与测试卡片 |
| **推送通道开关** | `meeting.push.feishu.enabled` / `meeting.push.wecom.enabled` | `1` / `0` | 独立控制飞书与企业微信的纪要推送与待办催办 |
| **企微群机器人** | `meeting.push.wecom.webhook_url` / `secret` / `delivery_mode` | *(空)* / *(空)* / `webhook` | `delivery_mode`：`webhook` 仅群机器人 / `app` 仅自建应用 / `both` 双路 |
| **企微自建应用** | `meeting.wecom.mode` / `corp_id` / `agent_id` / `secret` | `real` / *(空)* | 企业微信开放平台自建应用凭据 |
| **企微回调与 H5** | `meeting.wecom.callback_token` / `callback_aes_key` / `app_base_url` | *(空)* / *(空)* / *(空)* | 回调验签解密、卡片跳转 H5 基址 |
| **企微文档导出** | `meeting.wecom.doc_export_enabled` | `0` | 预留企微文档导出扩展开关 |
| **自动提醒** | `meeting.remind.upcoming.enabled` / `lead_minutes` / `overdue.enabled` | `1` / `10` / `1` | 会前提醒（提前 1–120 分钟）与每日逾期待办催办 |

### 独立连通性测试

- **大模型 / 语音**：`POST /meeting/config/llm/test` 仅验证大模型连通性与响应延迟，`POST /meeting/config/speech/test` 仅探测语音识别（ASR）可达性，`GET /meeting/config/ai/health` 供会议室轻量探测服务健康（原 `POST /meeting/config/ai/test` 保留向后兼容，支持 `scope=all|llm|feishu`）。
- **飞书**：`POST /meeting/config/feishu/test` 仅验证飞书链路（Webhook 模式发送测试卡片、自建应用模式验证 `tenant_access_token`），`POST /meeting/config/feishu/webhook/test` 保留兼容。
- **企业微信**：`POST /meeting/config/wecom/webhook/test` 测试群机器人 Webhook 并返回耗时；`POST /wecom/test` 支持表单未保存的实时 `corpId`/`agentId`/`secret` 实测自建应用 `gettoken` 与 `jsapi_ticket`。
- 以上测试全部在各自配置卡片内独立发起、就地展示结果与耗时，均支持脱敏/空密钥自动回退数据库已存密钥，互不探测其他通道。

### 本地神经声纹模型（可选增强）

仓库模型目录 `backend/assets/models/` 默认指向 `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`，可通过环境变量 `MEETING_SPEAKER_MODEL_PATH` 指定自定义路径；缺少模型时自动降级 MFCC 声学特征。

---

## 📁 项目目录结构

```text
MeetingAI/
├── backend/                                # FastAPI 异步后端工程
│   ├── app.py                              # 应用入口
│   ├── alembic/                            # Alembic 迁移（0001–0007）
│   ├── config/                             # 环境、数据库、Redis、生命周期配置
│   ├── common/                             # 通用路由、鉴权、响应封装、注解
│   ├── utils/                              # 日志、时间、响应等工具
│   ├── cli/                                # 后端 CLI 与向导
│   ├── module_ai/                          # AI 核心引擎
│   │   ├── fast_brain.py                   # 前台快对话脑
│   │   ├── slow_brain.py                   # 后台慢思考脑与三道阀门
│   │   ├── session_manager.py              # 会话状态机、Barge-in 打断控制
│   │   ├── speaker_diarizer.py             # CAM++ / MFCC 声纹分离与声纹提取
│   │   ├── offline_transcriber.py          # FFmpeg 解码与多格式离线转写
│   │   ├── minutes_generator.py            # 纪要与行动项生成
│   │   ├── minutes_analyzer.py             # 场景洞察、章节与发言统计
│   │   └── providers/                      # 可插拔 LLM / ASR / TTS 供应商与工厂
│   ├── module_meeting/                     # 会议、纪要、待办、录音、上传、声纹、配置与定时任务
│   ├── module_wecom/                       # 企微自建应用（OAuth 免登 / 日程 / 消息卡片 / 回调 / 文档导出占位）
│   ├── module_feishu/                      # 飞书联动（云文档 / 群卡片 / 任务 v2 / 扫码绑定）
│   ├── module_push/                        # 统一推送通道（飞书 / 企微）
│   ├── module_admin/                       # 企业级基础管理（RBAC / 字典 / 参数 / 日志 / 监控）
│   ├── module_identity/                    # OAuth 2.0 / OIDC 统一认证中心
│   ├── module_plugin/                      # 插件管理与运行时
│   ├── module_generator/                   # 代码生成器
│   ├── module_task/                        # 文件任务与调度辅助
│   ├── plugins/                            # 内置与示例插件
│   ├── sql/                                # 初始化 SQL（ruoyi-fastapi*.sql、meeting_ai_init.sql）
│   ├── docs/                               # 后端专题文档
│   ├── tests/                              # 后端单元测试与模块/集成测试
│   ├── start_dev.sh                        # 开发环境启动脚本
│   └── start_prod.sh                       # 生产环境启动脚本
├── frontend/
│   ├── web/                                # Vue 3 + TypeScript + Element Plus 管理端
│   │   └── src/views/meeting/              # 会议列表、实时会议室、纪要、待办、配置
│   │       └── mobile/                     # 企微移动端 H5 工作台（/m/*）
│   ├── desktop/                            # Electron 桌面客户端（主进程录音/上传/本地加密存储 + Vue 3 渲染层）
│   └── mobile/                             # 可选 uni-app + Vue 3 移动端工程
├── docs/                                   # 架构设计、接口契约、企微/飞书与桌面端文档
├── test/                                   # 跨工程自动化测试与契约测试
├── docker-compose.my.yml                   # MySQL Docker Compose 参考模板
├── docker-compose.pg.yml                   # PostgreSQL Docker Compose 参考模板
├── CHANGELOG.md                            # 变更记录
└── LICENSE                                 # MIT License
```

---

## 📚 详细文档索引

- [实时智能会议助手完整设计方案](./docs/meeting_assistant_design.md) — 双脑架构、声纹分离、语音打断、成本测算与状态机
- [REST & WebSocket 详细接口规范](./docs/meeting_ai_api_spec.md) — 会议/纪要/待办/配置接口、WebSocket 信令与 Redis Key 规范
- [AI Prompt 工程文档](./docs/meeting_ai_prompts.md) — 快慢双脑、纪要生成与场景分析提示词设计
- [推送通道配置说明](./docs/push_channels.md) — 飞书/企微通道配置、能力边界与存量库升级
- [企业微信全闭环方案设计（方案 1）](./docs/wecom_closed_loop_design.md) — OAuth 免登、日程同步、交互卡片销项、声纹档案与 H5 工作台
- [桌面客户端上传协议](./docs/desktop-client-upload-protocol.md) — 分片上传接口、幂等、断点续传、格式与 500MB 规则
- [桌面客户端真机验证清单](./docs/desktop-client-manual-verification.md) — 录音/上传/前台能力/安装包人工核对清单
- [桌面客户端 UI 原型](./docs/desktop-client-ui-prototype.html)
- [后端 CLI 使用说明](./backend/docs/cli_usage.md)
- [文件管理使用指南](./backend/docs/file_management_usage_guide.md)
- [统一认证中心（OIDC / OAuth 2.0）接入指南](./backend/docs/unified_authentication_developer_guide.md)
- [传输层加解密配置说明](./backend/docs/transport_crypto_config.md)
- [插件开发指南](./backend/docs/plugin_development.md)
- [插件迁移失败排查 Runbook](./backend/docs/plugin_migration_failure_runbook.md)
- [测试套件说明](./test/README.md)
- [可选 uni-app 移动端说明](./frontend/mobile/README.md)

---

## 🧪 测试与验证

```bash
# 后端：企微闭环、推送通道、分片上传
cd backend
.venv/bin/pytest tests/module_wecom tests/module_push tests/module_upload

# 后端：会议核心（实时链路、录音、权限、纪要分析、声纹、飞书绑定）
.venv/bin/pytest \
  tests/test_meeting_ai_e2e.py \
  tests/test_meeting_recordings.py \
  tests/test_meeting_access.py \
  tests/test_meeting_m4.py \
  tests/test_minutes_analyzer.py \
  tests/test_beijing_time_and_diarizer.py \
  tests/test_feishu_qr_bind.py
```

```bash
# Web 前端（含移动端 H5 路由所在工程）
cd frontend/web
pnpm run typecheck
pnpm run test

# 桌面客户端
cd frontend/desktop
npm run typecheck
npm run test
```

---

## 🏷️ 关键词 / GitHub Topics

`ai-meeting-assistant` `meeting-minutes` `speech-to-text` `asr` `speaker-diarization` `sherpa-onnx` `digital-human` `voice-assistant` `barge-in` `llm` `qwen` `dashscope` `wecom` `feishu` `lark` `electron` `desktop-app` `fastapi` `vue3` `typescript` `element-plus` `open-source`

---

## 🙏 致谢与开源协议

- 本项目底座基于开源框架 [RuoYi-FastAPI](https://github.com/insistence/RuoYi-FastAPI) 与 [RuoYi-Vue3](https://github.com/yangzongzhuan/RuoYi-Vue3) 构建，感谢上游开源社区的优秀工作。
- 声纹说话人分离基于 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 与阿里达摩院 3D-Speaker CAM++ 模型。
- 本项目基于 [MIT License](./LICENSE) 开源，欢迎 Star、Fork 与提交 Pull Request。
