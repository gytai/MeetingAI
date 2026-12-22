# MeetingAI 升级企业微信全闭环方案设计（方案 1）

> [!TIP]
> **先用大白话一句话听懂这次升级：**
> 我们不推倒重做，而是把现有的 **MeetingAI（小美同学）** 装进**企业微信工作台**里，升级成一位住在企微里的“全能会议小秘书”——**会前**帮大家订会、把日程写进企微日历并提前敲门提醒；**会中**在企微网页或会议室平板直接开麦面聊、靠声纹“听声辨人”实时转文字；**会后**自动写总结、统一存档，再把每个人的待办像快递一样**精准私信发到责任人企微里**，点一下卡片按钮就能销项！

---

## 一、 整体架构：现有积木 + 新增 4 块企微拼图

[MeetingAI](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/README.md) 已经做好了最难的“听、说、写纪要、存待办”引擎。这次升级的核心，是把原本只能往群里喊话的“企微大喇叭（群机器人）”，升级成能认人、能写日程、能私信、能点按钮回写的**「企业微信自建应用」**。

```mermaid
flowchart TD
    subgraph WeComClient["企业微信端（员工日常入口）"]
        Workbench["企微工作台 H5（手机 / PC 企微内置浏览器）"]
        Calendar["企微日历（到点自带响铃提醒）"]
        AppChat["企微应用消息（会前提醒 / 纪要卡片 / 责任人待办交互卡片）"]
    end

    subgraph RoomDevice["会议室现场（长会议推荐）"]
        Pad["会议室电脑 / 平板 Web（连全向麦稳定长录）"]
    end

    subgraph WeComOpen["企业微信开放平台（自建应用）"]
        OAuth["OAuth2 静默免登 & JS-SDK 选人组件"]
        SchedAPI["日程 API (oa/schedule/*)"]
        MsgAPI["应用消息 & 交互卡片 API (message/send & update_template_card)"]
        Callback["接收消息回调 (template_card_event)"]
        DocSlot["预留扩展口：企微文档 / 智能表格 API"]
    end

    subgraph Backend["MeetingAI 后端中枢（FastAPI）"]
        WeComMod["新增：module_wecom（Token/免登/日程/私信卡片/回调）"]
        PushMod["升级：module_push（自建应用私信 + 群机器人并行）"]
        VPMod["新增：员工声纹档案服务（复用 CAM++ 192 维向量）"]
        MeetingMod["复用并扩展：module_meeting（会议/参会人/纪要/待办/定时任务）"]
        AIMod["复用：module_ai（流式 ASR / 快慢双脑 / 声纹分离 / 纪要生成）"]
        DB[("MySQL / PostgreSQL 统一归档库")]
        Redis[("Redis 热上下文 & 企微 Token 缓存")]
    end

    Workbench <-->|"免登 / 选人"| OAuth
    Workbench <-->|"预定 / 录音流 / 看纪要 / 录声纹"| MeetingMod
    Pad <-->|"WebSocket 实时录音流"| AIMod
    MeetingMod <--> WeComMod
    MeetingMod <--> PushMod
    MeetingMod <--> DB
    AIMod <--> VPMod
    AIMod <--> Redis
    WeComMod <--> Redis
    WeComMod -->|"写/改/删日程"| SchedAPI --> Calendar
    PushMod --> WeComMod -->|"精准私发卡片"| MsgAPI --> AppChat
    AppChat -->|"点卡片完成待办"| Callback --> WeComMod --> MeetingMod
    WeComMod -.->|"后续按需启用"| DocSlot
```

---

## 二、 全链路 6 大环节怎么跑通？（像流水线一样拆开看）

### 环节 1：进门免登录 & 认准每个同事是谁
- **现状痛点**：现在 `MeetingAI` 账号是自己建的，企微里不认识谁对应谁，所以没法把待办发给具体的人。
- **升级做法**：
  1. **点开即登录**：同事在企业微信工作台点开“小美会议助手”，前端自动通过企微 OAuth2 静默拿到临时凭证 `code`，后端调企微接口换出该同事的 `wecom_userid`，自动关联或创建对应的系统账号 `sys_user`，**全程不用输入账号密码**。
  2. **选人直接用企微通讯录**：预定会议选参会人、或者会后指定责任人时，直接调起企微客户端自带的**选人组件（`ww.selectEnterpriseContact`）**。
     > [!NOTE]
     > **为什么用前端选人组件而不是全量同步通讯录？** 腾讯近年收紧了通讯录隐私接口权限，自建应用直接全量拉取手机号/详细信息很麻烦；而调企微客户端自带的选人组件，只要同事在应用可见范围内，就能合规、零摩擦拿到 `userid`、姓名和头像。

---

### 环节 2：会议预定 → 同步写进企微日程 → 会前敲门提醒
1. **预定会议**：主持人在企微工作台 H5（或电脑 Web 端）填好会议主题、计划开始/结束时间、地点、会议系列（如 `数据工程部周会`，复用现有 `series_key`），通过企微选人组件勾选参会人。
2. **双写企微日程**：
   - 后端落库 `mt_meeting` + `mt_meeting_attendee`；
   - 同时调用企微日程接口 `oa/schedule/add`，把这场会直接写进所有参会人的**企微日历**，并设好日历自带闹钟（例如提前 15 分钟提醒）。
   - 如果会议改期或取消，后端自动调 `oa/schedule/update` / `oa/schedule/del` 同步改/删企微日程，并记录返回的 `schedule_id`。
3. **会前 10 分钟私信提醒 + 上期遗留待办预览**：
   - 在 [jobs.py](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_meeting/jobs.py) 新增定时任务 `remind_upcoming_meetings`（每分钟扫一次即将开始的会议，基于迁移 [0006](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/alembic/versions/0006_v02_planned_start_and_wecom_push.py) 已建好的 `planned_start_time` 字段）。
   - 到点给所有参会人发一张企微应用提醒卡片：**“《XXX 会议》10 分钟后开始”**；如果填了 `series_key`，卡片顺手附上**上次同系列还没做完的待办清单**，大家进门就知道今天要复盘什么！卡片底部配「进入会议室」按钮，点一下直达录音页。

---

### 环节 3：企微 H5 / 平板面聊转写 + “听声辨人”声纹档案

```mermaid
sequenceDiagram
    participant User as 参会同事
    participant H5 as 企微工作台 H5 / 平板
    participant API as MeetingAI 后端
    participant Diarizer as CAM++ 声纹引擎
    participant ASR as 流式语音识别

    Note over User,API: 平时一次建档（5 秒搞定）
    User->>H5: 点「我的 → 录入声纹」念 1 句话
    H5->>API: 上传 5 秒 PCM 音频
    API->>Diarizer: 提取 192 维声纹特征向量
    API->>API: 存入 mt_user_voiceprint（绑定 wecom_userid）

    Note over User,ASR: 开会面聊中
    User->>H5: 点「开始面聊录音」
    API->>Diarizer: 预加载「本场参会人」的声纹档案作为锚点
    loop 每 100ms 语音切片
        H5->>API: WebSocket 推送 PCM 音频帧
        API->>ASR: 实时转文字
        API->>Diarizer: 拿当前声音跟本场参会人声纹比对
        Diarizer-->>API: 命中张三（相似度 >= 阈值）或标「说话人 2」
        API-->>H5: 实时上屏「张三：我们这周先把接口联调完」
    end

    Note over User,API: 散会补标（越用越准）
    User->>H5: 把未建档的「说话人 2」一键绑定为企微同事「李四」
    H5->>API: 批量改名逐字稿 + 可选自动把清晰语音声纹存入李四档案
```

- **为什么“只加载本场参会人声纹”特别聪明？**
  - 就像在 5 个人里面认声音，比在全公司 500 个人里盲猜准得多！开会前既然已经选好了参会人，后端启动 [speaker_diarizer.py](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_ai/speaker_diarizer.py) 时，只把这几个人的 192 维 CAM++ 声纹加载进来当“候选库”，识别准确率会大幅提升。
- **手机端企微 H5 录音的防翻车“三道保险”**（必须提前规避的坑）：
  > [!WARNING]
  > **iOS / 安卓的企微内置浏览器有个硬限制**：手机一旦**锁屏**或**切去微信回消息**，网页里的麦克风采集会被手机系统强制暂停。
  1. **防息屏锁**：进入录音页自动开启浏览器 `Screen Wake Lock`，并在顶部亮出醒目的“录音中 · 请保持屏幕常亮”提示条。
  2. **边录边存 + 断线续传**：前端录音时把音频按段缓存，复用 v0.2 已建好的分片上传机制（`mt_upload_session`）；万一不小心锁屏或网络抖动，切回来自动续录续传，之前说的话绝不丢失。
  3. **场景分工**：临时 5~20 分钟的面聊直接拿手机企微开录；超过半小时的正式会议，推荐用会议室电脑/平板开 Web 端接全向麦稳稳录，手机端用来随时看字幕和散会收卡片。

---

### 环节 4：AI 总结 + 责任人精准对齐（不写错名字）
- **现有能力复用**：散会后继续使用现有 `MinutesGenerator`（结构化纪要 & 待办拆解）和 `MinutesAnalyzer`（场景评分、章节切分、发言统计）。
- **关键升级点——“把通讯录名单塞进提示词”**：
  - 生成纪要和待办时，后端把**本场参会人花名册**（例如：`[{"name": "张三", "alias": "张工", "wecomUserid": "zhangsan"}]`）一起传给大模型。
  - 大模型在拆解行动项时，直接输出结构化的 `assignee_name` + `wecom_userid`，而不是随便猜一个同音字。
  - **人工兜底把关**：如果某条待办在会上没说清楚归谁，标记为「待确认」；主持人点「发布并分发」前，在 H5 页面花 10 秒核对一遍，把「待确认」的点一下选上企微责任人，再一键发出。

---

### 环节 5：统一归档管理（站内一库统管 + 企微文档预留插槽）
- **统一归档在 `MeetingAI` 数据库**：
  - 每场会的**原始录音、逐字稿、AI 纪要多版本、待办事项、催办流水**全部归档在现有 `mt_*` 表中，支持按**会议系列（`series_key`）、部门、时间、责任人、关键词**统一检索。
  - **数据可见权限**：默认“谁参会、谁创建的会议，谁能看”，加上部门负责人视角（复用 RuoYi 已有部门/角色权限体系），避免无关人员看到敏感会议内容。
- **预留企微文档 / 智能表格扩展口**：
  - 在新增的 `module_wecom` 里预留一个 `WeComDocExporter` 抽象类与配置开关（`meeting.wecom.doc_export.enabled`，一期默认关闭）。以后如果公司要求把纪要同时存进企微文档或写进企微智能表格，只需把 `wedoc/create_doc` 实现填进去、打开开关即可无缝接入。

---

### 环节 6：按角色精准分发 + 企微卡片原地销项 + 逾期私信催办

这是整套体验最爽的一环，彻底告别“大群刷屏没人看”：

```mermaid
sequenceDiagram
    participant Host as 主持人
    participant BE as MeetingAI 后端
    participant WeCom as 企业微信开放平台
    participant Owner as 待办责任人（张三）

    Host->>BE: 确认纪要并点击「一键分发」
    BE->>WeCom: 1. 给全部参会人发「会议纪要卡片」
    BE->>WeCom: 2. 给张三单独私发「待办按钮交互卡片」
    WeCom-->>Owner: 企微收到专属卡片：[开始处理] [标记已完成]

    Owner->>WeCom: 在聊天窗直接点「标记已完成」
    WeCom->>BE: 推送加密回调 template_card_event (含 TaskId + ResponseCode)
    BE-->>WeCom: 5 秒内立即返回 HTTP 200
    BE->>BE: 异步更新 mt_action_item.status = '2' (已完成)
    BE->>WeCom: 用 ResponseCode 调用 update_template_card
    WeCom-->>Owner: 卡片按钮原地变灰显示「已完成 ✅」
```

- **两层兜底，绝不卡死**：
  - 企微按钮卡片的 `response_code` 有 **72 小时有效期**且只能点一次。如果张三 3 天后才做完，卡片上的「查看详情 / 去处理」链接会直接打开企微工作台 H5 的「我的待办」页，点一下同样完成销项！
- **逾期精准私信催办**：
  - 升级现有 [jobs.py](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_meeting/jobs.py) 的 `run_remind_overdue_actions`（每天早上 09:30 跑）：
  - 有明确责任人 → 直接**私信发给该责任人的 `wecom_userid`**（并给主持人汇总一张“今日逾期总览”）；
  - 责任人未认领 → 只提醒会议主持人去指派，不打扰无关同事。
  - 原有的“群机器人 Webhook”保留作为**可选副通道**（例如项目组依然想在大群里同步一份纪要摘要，在后台把群机器人开关打开即可双路并存）。

---

## 三、 对现有 `MeetingAI` 代码的改造清单（最小侵入）

### 1. 数据库改动（新增 Alembic 迁移 `0007_wecom_closed_loop`）

| 表名 | 改动类型 | 核心新增字段与用途 |
| :--- | :--- | :--- |
| `mt_meeting` | **扩展字段** | `planned_end_time`（计划结束时间）、`location`（会议地点）、`wecom_schedule_id`（企微日程 ID）、`pre_remind_sent`（会前提醒已发标记） |
| `mt_action_item` | **扩展字段** | `wecom_userid`（责任人企微 ID）、`wecom_card_task_id`（交互卡片唯一键，用于回调定位哪条待办）、`completed_time`（实际完成时间） |
| `mt_wecom_user_bind` | **新建表** | `user_id` ↔ `wecom_userid`（唯一约束）、`corp_id`、`wecom_name`、`avatar_url`、`bind_time` |
| `mt_meeting_attendee` | **新建表** | `meeting_id`、`user_id`、`wecom_userid`、`display_name`、`role`（主持人/参会人/抄送人） |
| `mt_user_voiceprint` | **新建表** | `user_id`、`wecom_userid`、`embedding_json`（CAM++ 192 维向量）、`sample_count`、`engine_version`（默认 `campplus-v1`） |

### 2. 后端模块改动

- **新建 `backend/module_wecom/`**（架构风格与现有 [module_feishu](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_feishu/feishu_service.py) 保持完全一致，同样支持 **`mock / real` 双模式**，没配企微密钥也能本地跑通演示与测试）：
  - `client.py`：`access_token` 与 `jsapi_ticket` 获取及 Redis 自动续期缓存（TTL 7000s）。
  - `auth_service.py`：企微 OAuth2 免登换 `userid` + 自动签发 RuoYi JWT + JS-SDK 鉴权签名接口。
  - `schedule_service.py`：封装企微日程增/改/删（`oa/schedule/add|update|del`）。
  - `message_service.py`：封装应用消息卡片（纪要卡片、会前提醒卡片）及按钮交互模板卡片发送与原地更新（`message/send`、`message/update_template_card`）。
  - `callback_controller.py`：处理企微回调 URL 验签（`GET`）和事件接收（`POST` + AES 加解密），5 秒内速回并异步更新待办状态。
  - `doc_exporter.py`：预留企微文档 / 智能表格导出接口（一期占位）。
- **升级 [module_push/wecom_channel.py](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_push/wecom_channel.py)**：
  - `sys_config` 新增配置项：`meeting.wecom.mode`（`mock/real`）、`corp_id`、`agent_id`、`secret`、`callback_token`、`callback_aes_key`、`app_base_url`（H5 公网基址）。
  - 扩展 `PushChannel` 支持按 `userids` 精准私发，保留原有 Webhook 群推兼容。
- **扩展 [module_ai/speaker_diarizer.py](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_ai/speaker_diarizer.py)**：
  - `RealtimeSpeakerDiarizer.__init__` 增加 `known_speakers: list[KnownSpeakerProfile]` 入参，优先匹配本场参会人声纹锚点。
  - 暴露独立的 `extract_voiceprint_embedding(pcm_bytes)` 方法供“5 秒建档”和“会后补标反哺”复用。
- **扩展 [module_meeting/jobs.py](file:///Users/taiguangyin/Documents/Code/github/MeetingAI/backend/module_meeting/jobs.py)**：
  - 新增 `remind_upcoming_meetings` 调度任务；
  - 升级 `remind_overdue_actions` 优先通过企微自建应用精准私信给责任人。

### 3. 前端（企微工作台 H5 页面）

建议在现有 `frontend/web` 新增一套轻量的移动端自适应路由 `/m/*`（共用一套后端 API、Token、WebSocket 音频采集代码和部署域，维护成本最低），在企微工作台直接配置主页为 `https://<你的域名>/m/home`：

| 页面路由 | 核心功能 |
| :--- | :--- |
| `/m/home` | 今日/近期会议卡片、我的未完成待办角标、**「一键发起面聊」**大按钮 |
| `/m/book` | 预定会议：填时间/主题/会议系列 → 调企微选人组件选参会人 → 默认勾选「同步到企微日程」 |
| `/m/room/:id` | 精简版面聊录音室：实时字幕 + 说话人真名标签 + 防息屏提示 + 断网本地分片兜底 + 一键结束生成纪要 |
| `/m/minutes/:id` | 纪要全文、行动项列表、**未识别说话人一键绑企微人名**、主持人确认并「一键分发给参会人与责任人」 |
| `/m/todos` | 「我负责的 / 我发起的」待办统一视图，一键切状态（进行中/已完成） |
| `/m/voiceprint` | 5 秒跟读一句话完成声纹建档 / 重新录入 / 清除个人声纹 |

---

## 四、 上线前的企业微信后台准备清单（5 件事先确认）

> [!IMPORTANT]
> 这 5 项是企业微信开放平台的硬门槛，建议在动工开发前就先找公司企微管理员核对好：
> 1. **创建自建应用**：在企微管理后台新建一个自建应用（如「小美会议助手」），获取 `CorpID`、`AgentId`、`Secret`，并把**可见范围**设为全员或试点部门（不在可见范围内的同事无法被选人、无法写日程、收不到私信）。
> 2. **准备公网 HTTPS 域名**：浏览器麦克风权限、企微 OAuth 网页授权可信域名、回调接收地址**全部强制要求 HTTPS**（需把企微校验文件放到域名根目录完成归属验证）。
> 3. **配置企业可信 IP**：部署 `MeetingAI` 后端的服务器需要有固定的公网出口 IP，填进自建应用的「企业可信 IP」白名单（否则调接口会报 `60020`）。
> 4. **放开日程接口权限**：在企微后台「应用管理 → 日程 → API」中，把本自建应用加入**可调用接口的应用**名单。
> 5. **配置接收消息回调**：给自建应用填好后端回调 URL、自动生成 `Token` 与 `EncodingAESKey`（用于接收待办卡片点击事件）。

---

## 五、 分阶段实施路线图（小步快跑，每周都有东西用）

| 阶段 | 周期参考 | 交付物与可验收成果 |
| :--- | :--- | :--- |
| **Phase 1：企微身份 + 预定日程 + 精准分发（MVP）** | 约 1~1.5 周 | 企微工作台免登 + 预定会议双写企微日程 + 会前 10 分钟私信提醒 + 会后纪要卡片发参会人、待办卡片精准私发责任人（先带 H5 跳转处理） |
| **Phase 2：企微 H5 面聊室 + 员工声纹建档** | 约 1~1.5 周 | 企微 H5 极简录音室（防息屏 + 分片续传兜底）+ 5 秒声纹建档 + 开会优先按参会人声纹认人 + 会后一键补标通讯录人名 |
| **Phase 3：卡片原地销项 + 逾期私信催办** | 约 0.5~1 周 | 接入企微回调加解密 + 待办按钮卡片点一下原地变“已完成 ✅” + 每日 09:30 逾期待办精准私信催办 |
| **Phase 4：按需扩展（可选）** | 按需 | 打开 `WeComDocExporter` 扩展口，把归档纪要同步生成企微在线文档、待办同步进企微智能表格 |
