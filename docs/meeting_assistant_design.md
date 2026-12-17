# “小美同学”实时智能会议助手 —— 完整设计方案

> [!TIP]
> **先用一句话听懂整个方案：**
> 我们在会议室放一台平板（或电脑）连一个全向麦，屏幕上住着 2D 数字人**“小美同学”**。它有**一只一直在听的耳朵**、**两个分工合作的脑子**（一个安静记笔记挑错，一个随时陪你聊天还能秒停闭嘴）、以及一个基于 **`ruoyi-fastapi`** 的后端大管家，开完会顺手把纪要和待办自动发进**飞书**。

---

## 一、 整体架构：把数字人拆成 5 个配合默契的“器官”

想象会议室里新来了一位超强实习生“小美”：

1. **耳朵（全向麦 + 实时转写）**：一直竖着耳朵听，把每个人说的话秒变文字，还能分清“张三说的”还是“李四说的”。
2. **后台“学霸脑”（慢思考引擎）**：不爱抢话，但一直在纸上画重点。每过一小会儿就总结当前聊到哪了；如果发现**明显不合理的地方**（比如预算算错、前后目标打架），就举手提醒。
3. **前台“嘴替脑”（快对话引擎）**：平时闭嘴待命。只要听到有人喊“小美同学”或屏幕收到打字提问，1 秒内接住话茬、结合刚才的会议内容开口回答；一旦有人插话，**立刻闭嘴**。
4. **脸和嘴（2D 数字人前端）**：长在平板或电脑网页上，会眨眼、会根据声音大小和口型动嘴，还能切表情（认真听 / 思考中 / 举手提醒 / 说话中）。
5. **笔记本和跑腿（`ruoyi-fastapi` + 飞书）**：所有录音文字、小美提的意见、问答记录、最终纪要全部归档在 `ruoyi-fastapi` 里；散会后自动把纪要写成飞书文档、发到飞书群、把待办分派到人。

```mermaid
flowchart TD
    subgraph Room["会议室现场 (平板 / 电脑端)"]
        Mic["全向麦 (自带硬件回声消除)"] --> Frontend["会议互动前端 (Vue3 / 平板App)"]
        Frontend --> Avatar["2D 数字人渲染 (Live2D 对口型/表情)"]
        Frontend --> UI["实时字幕 + 观点提醒卡片 + 文字对话框"]
    end

    subgraph Backend["ruoyi-fastapi 后端中枢"]
        WS["FastAPI WebSocket 实时网关"]
        SM["会议状态机 & 打断控制器 (Redis)"]
        FastBrain["前台快对话脑 (唤醒问答 / 流式播报)"]
        SlowBrain["后台慢思考脑 (定时摘要 / 合理性巡检)"]
        Admin["会议纪要管理模块 (module_meeting)"]
        DB[("MySQL 业务库")]
        Cache[("Redis 实时上下文")]
    end

    subgraph CloudAI["云端 AI 能力"]
        ASR["流式语音识别 ASR (含说话人区分)"]
        LLM_Fast["极速大模型 (对话回复)"]
        LLM_Strong["强推理大模型 (挑错 & 写纪要)"]
        TTS["超低延迟流式语音合成 TTS"]
    end

    subgraph Feishu["飞书生态 (登录与会后闭环)"]
        SSO["飞书扫码登录"]
        Doc["飞书云文档 & 群消息卡片 & 飞书待办"]
    end

    Frontend <-->|"WebSocket 音频流 + 信令 + 字幕"| WS
    WS --> ASR
    ASR -->|"实时逐字稿"| SM
    SM <--> Cache
    SM -->|"每20~30秒/每段发言"| SlowBrain
    SlowBrain <--> LLM_Strong
    SlowBrain -->|"发现明显硬伤 -> 提醒"| WS
    SM -->|"命中唤醒词/文字提问"| FastBrain
    FastBrain <--> LLM_Fast
    FastBrain --> TTS
    TTS -->|"流式音频 + 口型参数"| WS
    WS --> Admin
    Admin <--> DB
    Admin -->|"散会一键推送"| Doc
    SSO --> Admin
```

---

## 二、 5 个最容易踩坑的核心难点，怎么优雅解决？

### 难点 1：线下会议室“自己把自己打断”（回声自激）
- **为什么会翻车？** 小美用平板喇叭说话，旁边的麦克风把小美自己的声音又录进去了，系统以为“有人开口说话了”，于是小美刚说两个字就把自己掐断了。
- **解决办法（硬件 + 软件双保险）**：
  1. **硬件兜底（最值当的投入）**：会议室配一个 **300~800 元的 USB/蓝牙会议全向麦**（如科大讯飞、思必驰、Jabra 等，自带 DSP 芯片做硬件回声消除 AEC，专门把喇叭放出来的声音从麦克风里抠干净）。
  2. **软件补强**：前端采集声音时强制开启浏览器/客户端自带的 `echoCancellation`（回声消除）和 `noiseSuppression`（降噪），并配合本地轻量 **VAD（人声检测）**，过滤翻纸、咳嗽、开关门声。

### 难点 2：数字人说话时，怎么做到“随时语音打断”？
打断想要像真人一样丝滑，秘诀是**“全链路流式 + 前端秒停 + 后端急刹车”**，延迟控制在 **300~500 毫秒**以内：

```mermaid
sequenceDiagram
    participant Human as 参会人
    participant FE as 前端 (含2D数字人+VAD)
    participant BE as ruoyi-fastapi 后端
    participant AI as 云端 LLM + TTS

    AI-->>BE: 流式吐出回答文字 & 语音切片
    BE-->>FE: 推送音频帧 + 口型数据
    FE->>FE: 播放声音 & 2D数字人张嘴说话

    Human->>FE: 突然插话 ("等等，这个预算不对")
    FE->>FE: 本地 VAD 检测到持续人声 (>300ms)
    Note over FE: 第1毫秒急刹车：立刻静音播放器、清空音频缓冲、数字人闭嘴切回"倾听"表情
    FE->>BE: 发送 INTERRUPT 打断指令 + 已播完的字数位置
    BE->>AI: cancel() 立刻取消正在跑的 LLM 和 TTS 异步任务
    BE->>BE: 在上下文记一笔: "小美刚说到XX就被打断了"
    FE->>BE: 继续把参会人的新语音送去 ASR 转写
    BE->>AI: 带着"被打断前的语境 + 新问题"重新生成回复
```

> [!IMPORTANT]
> **细节决定体验**：后端一定要记录“小美刚才实际播到了哪一句”。如果后端生成了 200 字，小美刚念到第 30 字就被打断，必须把后 170 字从记忆里删掉，否则下次聊起来小美会以为自己已经把那 170 字说过了。

### 难点 3：“一直在思考” + “遇到不合理就插话”，怎么做到不变成烦人的“杠精”？
如果大模型每听一句就评头论足，会议根本没法开。我们用**“双脑分工 + 三道冷静阀门”**来管住它的嘴：

1. **双脑分工（省钱又聪明）**：
   - **后台慢思考脑**：不逐字触发，而是每累积 **20~30 秒** 或检测到**一个完整话题段落**时，偷偷跑一次分析：
     - 任务 A：**滚动更新实时摘要**（把 1 小时会议始终压缩成“核心议题 + 已定结论 + 待定分歧 + 最近 3 分钟原话”，既省 Token，又保证快脑随时答得上话）。
     - 任务 B：**合理性巡检**，只盯 4 类明显硬伤：
       1. **数字/逻辑自相矛盾**（例如前面说预算 10 万，后面拍板花 15 万）；
       2. **时间/排期冲突**（例如排期总天数超过截止日期）；
       3. **漏掉明显风险或前提**（例如定了上线时间但完全没提测试/合规审批）；
       4. **违背预设知识库/历史决议**（如果导入了公司规则或上次纪要）。
2. **三道防烦人阀门**：
   - **阀门 1（置信度门槛）**：模型必须给“不合理程度”打 1~10 分，只有 **>= 8 分（高确定性硬伤）** 才触发提醒，模棱两可的观点一律只悄悄写进侧边栏，不打断大家。
   - **阀门 2（冷却时间 Cooldown）**：刚主动发言过一次，接下来 **3 分钟内**禁止再次主动开口（紧急高危除外），防止刷屏。
   - **阀门 3（分级打扰 + 选准喘气间隙）**：
     - **中度提醒（6~7 分）**：屏幕侧边弹卡片 + 小美做一个“举手/皱眉”动画，不抢麦；大家想听就点一下或喊她。
     - **严重硬伤（8~10 分）**：等大家说话出现 **1.5 秒停顿**时，小美再温和插话：“不好意思打断一下，刚才提到的总预算好像比前面定的超了 5 万，要不要确认一下？”

### 难点 4：“小美同学”唤醒与状态切换
为了防止会议里大家随便闲聊时误触发，小美内部维护一个清晰的状态机：

```mermaid
stateDiagram-v2
    [*] --> 静默旁听: 开始会议
    静默旁听 --> 主动提醒: 慢思考脑发现严重硬伤且人声停顿
    静默旁听 --> 对话思考: 听到唤醒词"小美同学" 或 收到文字提问
    主动提醒 --> 播报中: 语音播报提醒内容
    对话思考 --> 播报中: 拿到首句流式语音
    播报中 --> 静默旁听: 正常说完
    播报中 --> 监听追问: 检测到人类语音打断 (Barge-in)
    监听追问 --> 对话思考: 用户说完新问题
    监听追问 --> 静默旁听: 5秒无后续提问/用户说"没事了"
```

- **怎么唤醒最准确？**
  - **语音唤醒**：双路径并行——① 流式 ASR 转出来的文字里一旦出现“小美同学 / 小美”（支持模糊同音纠错，比如“小梅同学”也能认出来），立刻截取后面紧跟的问题送进快对话脑；② 进阶可在客户端挂轻量本地关键词唤醒（KWS），零延迟响应。
  - **文字触发**：前端对话框随时打字 @小美，或者一键点“总结刚才 5 分钟”，适合不方便出声的时候。
  - **追问免唤醒（多轮窗口）**：小美回答完后的 **10 秒内**，如果有人接着说话或打断，不用再喊“小美同学”，直接就能聊；超过 10 秒没人搭理，自动退回“静默旁听”。

### 难点 5：2D 数字人选型（低延迟 & 成本可控）
针对你的选择（2D 卡通/真人形象，低延迟、成本可控），提供两档可平滑升级的方案：

| 方案档位 | 实现方式 | 延迟 | 费用 | 推荐阶段 |
| :--- | :--- | :--- | :--- | :--- |
| **方案 A：前端 Live2D / 2D 卡通渲染（强烈推荐起步）** | 前端用 `Live2D Cubism SDK`（或 `PixiJS + Spine`）加载一套精致的 2D 职业助理立绘；TTS 返回声音的同时，前端实时计算音频振幅/音素驱动嘴型开合，配合状态切换表情（倾听、思考、举手、微笑） | **< 100ms**（极丝滑，打断秒停） | **几乎为 0**（纯前端算力，无需租 GPU） | **MVP 首选** |
| **方案 B：云端 2D 真人交互数字人（进阶升级）** | 接入云厂商实时交互数字人（如火山引擎/腾讯智影/魔珐科技等），走 WebRTC 拉取真人 2D 口播视频流 | 300~800ms | 按使用时长计费（约 0.5~3 元/分钟不等） | **对外演示 / 预算充足时按开关切换** |

> [!TIP]
> 建议在前端把“数字人组件”做成**插件式接口**（统一接收 `audioChunk`、`lipSyncLevel`、`emotionState` 三个信号）。第一期用方案 A 零成本跑通所有交互，以后老板想要真人形象，换一个渲染组件就能无缝升级！

---

## 三、 网页端实时录音链路 + 阿里云全栈对接（可插拔换接口）

### 1. 网页版怎么做到“跟原生 App 一样实时”？
传统网页录音是“录完一段上传”，延迟很大；我们要用的是现代浏览器的**实时流水线方案**，正常 Wi-Fi 下**端到端转写延迟约 300~800 毫秒**（说完半句话，屏幕上字就同步蹦出来了）：

- **采集层（`AudioWorklet`）**：在独立音频线程里以 16kHz 采样率持续切片，每 **100 毫秒**吐出一小块原始 PCM 音频，绝不卡顿网页动画（保证 2D 数字人丝滑不掉帧）。
- **传输层（`WebSocket` 双向长连接）**：一开会就和 `ruoyi-fastapi` 拉起一条双车道水管，上行不停送 100ms 语音片，下行不停收实时字幕和数字人语音。
- **网页端防坑 3 件套**：
  1. 部署必须开启 **HTTPS**（否则浏览器禁止打开麦克风）；
  2. 调用浏览器原生 **`Screen Wake Lock API`**，开会期间阻止平板/电脑自动息屏（防止后台挂起断麦）；
  3. 开启 `getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })`，再配合桌面全向麦，效果非常稳。

### 2. 阿里云百炼（DashScope）具体选型与单场成本测算

全部通过**阿里云百炼一个平台的 API-Key** 就能打通（统一账单、网络延迟最低），以 **1 小时会议（小美开口回复约 2000 字）** 粗略估算：

| 角色 | 推荐阿里云模型 | 核心作用与特点 | 1小时会议参考成本 |
| :--- | :--- | :--- | :--- |
| **会中实时耳朵** | `paraformer-realtime-v2` | WebSocket 实时流式转写，低延迟、支持自定义公司热词表 | 约 **¥0.90** |
| **会后精校耳朵（可选）** | `paraformer-v2`（录音文件识别） | 散会后对完整录音跑一次离线精校，开启 `diarization_enabled=True` 精准区分每个人（张三/李四） | 约 **¥0.80** |
| **前台快对话脑** | `qwen-flash` / `qwen-turbo` | 首字响应极快（< 0.5s），专门接住“小美同学”的实时问答 | 约 **¥0.05 ~ ¥0.20** |
| **后台慢思考脑 & 纪要** | `qwen-max` / `qwen-plus` | 逻辑推理强，负责定时摘要、抓明显不合理漏洞、生成最终结构化纪要 | 约 **¥0.30 ~ ¥1.00** |
| **数字人嘴巴** | `cosyvoice-v3-flash`（或 `v3.5-flash`） | WebSocket 双向流式 TTS，支持按句边生成边播报，音色自然 | 约 **¥0.20 ~ ¥0.40** |
| **2D 数字人形象** | 前端 `Live2D` 本地渲染 | 零云端显卡费用，延迟 < 100ms，打断秒停 | **¥0** |

> [!TIP]
> **算总账**：开一场 1 小时、全程带“实时字幕 + 2D 数字人思考插话 + 随时语音问答 + 会后精美纪要”的会议，云端 AI 总成本大约只需要 **2~3 元人民币**！
>
> **关于“区分谁在说话”的巧思**：阿里云 `paraformer-realtime-v2` 实时流主打极速出字，但多人混杂时实时分角色不如离线版稳。推荐采用**“会中实时字幕极速上屏 + 会后自动跑一次离线录音文件识别补全精准说话人标签”**的组合拳，既保实时互动体验，又保正式纪要的发言人准确无误。

### 3. “可随时换其他厂商接口”的可插拔架构设计

为了以后随时能把阿里云换成**火山引擎豆包、DeepSeek、OpenAI、甚至公司内网本地模型**（而不用重写业务代码），我们在 `module_ai` 里把所有 AI 能力做成**“标准插座 + 可替换插头（策略模式 + 工厂模式）”**：

```mermaid
flowchart LR
    Core["会议大脑编排层 (session_manager / fast_brain / slow_brain)"]

    subgraph Plugs["统一抽象接口 (只认标准插座)"]
        IASR["BaseASRProvider (流式听写接口)"]
        ILLM["BaseLLMProvider (OpenAI兼容协议接口)"]
        ITTS["BaseTTSProvider (流式合成接口)"]
    end

    subgraph ImplASR["ASR 可替换实现"]
        A1["AliyunParaformerASR (默认)"]
        A2["VolcengineASR (备选)"]
        A3["LocalFunASR (私有化备选)"]
    end

    subgraph ImplLLM["LLM 可替换实现 (改配置即切)"]
        L1["阿里云百炼 Qwen (默认)"]
        L2["DeepSeek / 火山方舟 / OpenAI"]
        L3["本地 vLLM / Ollama"]
    end

    subgraph ImplTTS["TTS 可替换实现"]
        T1["AliyunCosyVoiceTTS (默认)"]
        T2["VolcengineTTS (备选)"]
        T3["MiniMax / 本地 CosyVoice"]
    end

    Core --> IASR
    Core --> ILLM
    Core --> ITTS

    IASR -.-> A1 & A2 & A3
    ILLM -.-> L1 & L2 & L3
    ITTS -.-> T1 & T2 & T3
```

**怎么做到改个配置就切换？**
1. **大模型层（最省事）**：阿里云百炼、DeepSeek、火山方舟、OpenAI、本地 vLLM **全都兼容 OpenAI 接口协议**！后端只用一套 `AsyncOpenAI` 客户端，把 `base_url`、`api_key`、`model_name` 存在 `ruoyi-fastapi` 的后台配置表里，换模型连代码都不用动。
2. **语音层（ASR / TTS）**：定义统一的异步生成器接口（比如 `stream_transcribe(audio_queue)` 和 `stream_synthesize(text_stream)`），阿里云实现类负责对接 DashScope WebSocket 协议；将来想加火山或讯飞，只需新写一个 100 行左右的适配器文件注册进工厂，后台下拉框一切换立即生效。
3. **异常自动降级（加分项）**：如果阿里云某个模型临时限流或抖动，工厂层可自动切到备用模型（比如 `qwen-flash` 异常时自动兜底到 `deepseek-chat`），保证开会不冷场。

---

## 四、 基于 `ruoyi-fastapi` 的后端架构与表设计

完全尊重 `ruoyi-fastapi` 的原有规范，不魔改它自带的 `module_admin`（用户、角色、部门、菜单、字典、操作日志直接白嫖！），新增 3 个高内聚业务模块：

### 1. 后端目录规划
```text
ruoyi-fastapi-backend/
├── module_admin/                 # 原生系统管理（用户/权限/部门/字典，直接复用）
├── module_meeting/               # 【新增】会议与纪要管理模块
│   ├── controller/
│   │   ├── meeting_controller.py # 会议 CRUD、开始/结束会议、手动触发纪要
│   │   ├── minutes_controller.py # 会议纪要查看、在线编辑、导出 Word/Markdown、版本对比
│   │   ├── action_controller.py  # 行动项/待办管理
│   │   └── ws_controller.py      # FastAPI WebSocket 实时会议室通道
│   ├── service/                  # 业务逻辑层
│   ├── dao/                      # SQLAlchemy 异步数据库操作
│   └── entity/                   # Do (表模型) & Vo (接口入参/出参)
├── module_ai/                    # 【新增】AI 实时引擎与可插拔供应商模块
│   ├── session_manager.py        # 管理每场在线会议的协程、状态机与打断信号
│   ├── fast_brain.py             # 前台快对话脑（唤醒词问答、流式回答）
│   ├── slow_brain.py             # 后台慢思考脑（滚动摘要、合理性巡检、冷却阀门）
│   ├── minutes_generator.py      # 会后深度结构化纪要生成器
│   └── providers/                # 可插拔“插座与插头”目录（随时换厂商不动业务代码）
│       ├── base.py               # BaseASRProvider / BaseLLMProvider / BaseTTSProvider 抽象基类
│       ├── factory.py            # 根据后台配置(sys_config)动态加载对应供应商，支持降级兜底
│       ├── llm_openai_compat.py  # 通用 OpenAI 兼容大模型客户端（阿里云Qwen/DeepSeek/豆包/本地通用）
│       ├── aliyun/               # 阿里云百炼实现（Paraformer实时&离线ASR + CosyVoice流式TTS）
│       └── volcengine/           # 预留：其他厂商适配器目录（按需扩展）
└── module_feishu/                # 【新增】飞书对接模块
    ├── auth_service.py           # 飞书 OAuth2 扫码登录 -> 映射 sys_user
    ├── doc_service.py            # 创建/写入飞书云文档
    ├── bot_service.py            # 推送会议纪要交互卡片到飞书群
    └── task_service.py           # 一键把会议待办同步到飞书任务
```

### 2. 核心数据库表设计（MySQL）

```mermaid
erDiagram
    MT_MEETING ||--o{ MT_TRANSCRIPT : "包含多条逐字稿"
    MT_MEETING ||--o{ MT_INSIGHT : "产生多条主动观点"
    MT_MEETING ||--o{ MT_QA_LOG : "包含多轮小美对话"
    MT_MEETING ||--o{ MT_MINUTES : "生成纪要版本"
    MT_MEETING ||--o{ MT_ACTION_ITEM : "拆解待办任务"

    MT_MEETING {
        bigint meeting_id PK "会议ID"
        varchar title "会议主题"
        varchar status "0未开始 1进行中 2已结束 3纪要已生成"
        varchar wake_word "唤醒词(默认:小美同学)"
        varchar interject_mode "插话策略(0关闭 1仅弹窗 2允许主动开口)"
        varchar feishu_chat_id "关联飞书群ID"
        bigint host_user_id "主持人ID(关联sys_user)"
        datetime start_time "开始时间"
        datetime end_time "结束时间"
    }

    MT_TRANSCRIPT {
        bigint transcript_id PK "逐字稿ID"
        bigint meeting_id FK "会议ID"
        varchar speaker_label "说话人标签(Speaker_1/张三)"
        text content "转写内容"
        int start_ms "相对开会起始毫秒"
        int end_ms "结束毫秒"
        tinyint is_final "是否最终确认句"
    }

    MT_INSIGHT {
        bigint insight_id PK "观点ID"
        bigint meeting_id FK "会议ID"
        varchar category "类型(逻辑冲突/数据异常/遗漏风险/实时摘要)"
        int severity "严重度1-10分"
        text content "小美的分析观点"
        varchar trigger_quote "触发提醒的会议原话"
        varchar notify_type "0仅侧边栏 1弹窗提示 2主动语音插话"
        varchar user_feedback "0未处理 1已采纳 2已忽略"
    }

    MT_QA_LOG {
        bigint qa_id PK "对话ID"
        bigint meeting_id FK "会议ID"
        varchar input_type "voice语音 / text文字"
        text question "参会人提问"
        text full_answer "大模型完整生成的回答"
        text spoken_answer "实际播报出来的回答(被打断时截断)"
        tinyint was_interrupted "是否被语音打断"
        datetime create_time "问答时间"
    }

    MT_MINUTES {
        bigint minutes_id PK "纪要ID"
        bigint meeting_id FK "会议ID"
        int version "版本号(支持人工二次修改)"
        text summary_md "结构化纪要Markdown"
        varchar feishu_doc_url "同步后的飞书云文档链接"
        varchar push_status "0未推送 1已推飞书"
    }

    MT_ACTION_ITEM {
        bigint action_id PK "待办ID"
        bigint meeting_id FK "会议ID"
        varchar task_title "待办事项内容"
        varchar assignee_name "负责人"
        varchar feishu_open_id "负责人飞书OpenID"
        date due_date "截止日期"
        varchar feishu_task_guid "同步后的飞书任务ID"
        varchar status "0待处理 1已完成"
    }
```

### 3. Redis 实时状态设计（支撑高并发低延迟）
会议进行中，如果每次思考都去查 MySQL 会拖慢速度，因此热数据放 Redis，落盘异步写 MySQL：
- `meeting:{id}:state`：小美当前状态（`LISTENING` / `THINKING` / `SPEAKING`）
- `meeting:{id}:rolling_summary`：慢思考脑实时维护的“会议压缩摘要”
- `meeting:{id}:recent_turns`：最近 3 分钟的原文列表（List 结构）
- `meeting:{id}:cooldown`：带过期时间（TTL=180秒）的冷却锁，存在期间禁止再次主动语音插话

### 4. 前后端 WebSocket 实时通信协议（极简清单）

| 方向 | 事件类型 (`type`) | 说明 |
| :--- | :--- | :--- |
| **前端 → 后端** | `AUDIO_CHUNK` | 实时发送麦克风采集的 16kHz PCM/Opus 音频帧 |
| **前端 → 后端** | `INTERRUPT` | 用户开口打断或点击“闭嘴”按钮（附带已播放音频毫秒数） |
| **前端 → 后端** | `TEXT_QUERY` | 用户在输入框文字向小美提问 |
| **前端 → 后端** | `CONTROL` | 切换小美模式（静音旁听 / 允许插话 / 手动让小美总结一下） |
| **后端 → 前端** | `TRANSCRIPT_UPDATE` | 实时推送转写字幕（区分临时句和定稿句，流畅刷新） |
| **后端 → 前端** | `AVATAR_STATE` | 控制 2D 数字人切换状态（`listening` / `thinking` / `speaking` / `alert`） |
| **后端 → 前端** | `TTS_AUDIO` | 流式下发语音切片 + 口型驱动振幅/时间参数 + 对应文字 |
| **后端 → 前端** | `PROACTIVE_INSIGHT` | 推送慢思考脑发现的不合理预警卡片 / 实时阶段摘要 |

---

## 五、 飞书怎么无缝联动？（把飞书用到刀刃上）

虽然飞书不开放实时语音流，但咱们把飞书作为**人员账号 + 纪要分发 + 待办执行**的入口，体验反而极佳：

1. **免注册登录**：在 `ruoyi-fastapi` 接入飞书 OAuth2，员工用飞书扫码即可登录会议后台和会议室平板，自动绑定部门和飞书 `open_id`。
2. **会前快捷拉会**：在咱们前端创建会议时，可以直接选一个已有的**飞书群**作为“纪要接收群”。
3. **会后一键闭环（最爽的环节）**：
   - 点击“结束会议” → `ruoyi-fastapi` 后台异步调用强推理大模型，结合**全程逐字稿 + 小美会中提醒记录 + 问答记录**，生成一份结构化纪要（会议主题、核心结论、争议与风险点、行动项清单）。
   - 主持人可在 `ruoyi-fastapi` 管理后台（Vue3 界面）微调纪要，点一下**“同步飞书”**：
     - 自动创建一篇排版漂亮的**飞书云文档**；
     - 往指定**飞书群**发一张带摘要和文档链接的卡片消息；
     - 自动把行动项建为对应负责人的**飞书待办任务**，到点飞书自己催他！

---

## 六、 推荐开发路线图（先跑通，再打磨）

建议按 **4 个小步快跑阶段** 推进，每一步都有可演示的成果：

- **第 1 阶段（约 1~2 周）：打通“能听、能记、能发飞书”的骨架**
  - 拉起 `ruoyi-fastapi`，建好 `module_meeting` 数据库表与后台管理界面（会议列表、纪要编辑）。
  - 接通云端流式 ASR，实现网页端实时录音转写字幕。
  - 跑通散会后一键生成纪要 + 推送飞书群和云文档。
- **第 2 阶段（约 2 周）：让“小美同学”活过来（唤醒 + 2D形象 + 随时打断）**
  - 前端接入 Live2D 2D 数字人，完成口型同步与 4 种状态动画。
  - 接通“快对话脑（LLM + 流式 TTS）”，支持喊“小美同学”和文字提问。
  - 实现 **VAD 语音打断（Barge-in）** 与后端 `asyncio.Task.cancel()` 急刹车，连全向麦实地调优回声消除。
- **第 3 阶段（约 1~2 周）：装上“后台慢思考脑”**
  - 实现定时滚动摘要与合理性巡检 Prompt 调优。
  - 加上 3 道防烦人阀门（打分门槛 + 冷却时间 + 静默间隙插话），支持用户点“采纳/忽略”反哺优化。
- **第 4 阶段（按需扩展）：越用越懂你们公司**
  - 给 `ruoyi-fastapi` 加上简单文档知识库（RAG），开会前上传本次会议的 PPT / 方案 PDF，小美就能对照方案挑错。
  - 如需移动端原生体验，将会议室前端打包为平板 App（Flutter / Capacitor / UniApp），或按需切换云端 2D 真人数字人。
