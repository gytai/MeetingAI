# “小美同学”实时智能会议助手 —— REST & WebSocket 详细接口文档

> **版本**：v1.0  
> **技术栈对齐**：`RuoYi-FastAPI 2.0`（FastAPI + SQLAlchemy Async + Redis）  
> **统一约定**：
> - 所有 REST 接口遵循 RuoYi-FastAPI 响应封装：`{ code: 200, msg: "操作成功", success: true, time: "...", data / rows / total }`。
> - JSON 字段统一使用 **camelCase（小驼峰）**，后端 Pydantic 模型继承 `CamelModel` 自动双向映射。
> - 认证头：`Authorization: Bearer <JWT_TOKEN>`；WebSocket 通过 Query 参数 `?token=<JWT_TOKEN>` 认证。
> - 开发环境经 Vite 代理前缀为 `/dev-api`（后端实际路由不带 `/dev-api`）。

---

## 一、REST API 接口清单

### 1. 会议管理（`prefix: /meeting`）

| 方法 | 路径 | 权限标识 | 说明 |
| :--- | :--- | :--- | :--- |
| `GET` | `/meeting/list` | `meeting:meeting:list` | 分页查询会议列表（支持按标题、状态、日期范围筛选） |
| `GET` | `/meeting/{meetingId}` | `meeting:meeting:query` | 获取会议详情（含统计信息：逐字稿数、观点数、问答数、待办数、最新纪要版本） |
| `POST` | `/meeting` | `meeting:meeting:add` | 创建新会议 |
| `PUT` | `/meeting` | `meeting:meeting:edit` | 修改会议配置（主题、预设规则、唤醒词、插话模式、门槛、冷却时长、飞书群） |
| `DELETE` | `/meeting/{meetingIds}` | `meeting:meeting:remove` | 批量逻辑删除会议（逗号分隔 ID） |
| `POST` | `/meeting/{meetingId}/start` | `meeting:meeting:control` | 开始会议（状态 `0 -> 1`，初始化 Redis 实时会话态） |
| `POST` | `/meeting/{meetingId}/end` | `meeting:meeting:control` | 结束会议（状态 `1 -> 2`，释放实时协程，可选自动触发纪要生成 `autoGenerateMinutes=true`） |
| `GET` | `/meeting/{meetingId}/transcripts` | `meeting:meeting:query` | 获取会议逐字稿列表（支持 `isFinal`、`speakerLabel` 过滤） |
| `GET` | `/meeting/{meetingId}/insights` | `meeting:meeting:query` | 获取慢思考脑主动观点/预警列表（支持 `category`、`minSeverity`、`userFeedback` 过滤） |
| `PATCH` | `/meeting/insight/{insightId}/feedback` | `meeting:meeting:control` | 参会人对小美观点标记反馈（`userFeedback`: `1`已采纳 / `2`已忽略） |
| `GET` | `/meeting/{meetingId}/qa-logs` | `meeting:meeting:query` | 获取小美前台快对话问答历史（含是否打断、完整回复与实际已播回复） |

#### 1.1 创建会议 `POST /meeting`
**请求体（JSON）**：
```json
{
  "title": "Q2 智能硬件新品发布与预算评审会",
  "description": "讨论研发排期与预算分配",
  "contextRules": "1. Q2总预算不超过10万元\n2. 5月15日上线前必须预留5天安全压测",
  "wakeWord": "小美同学",
  "interjectMode": "2",
  "severityThreshold": 8,
  "cooldownSeconds": 180,
  "feishuChatId": "oc_demo_product_group",
  "feishuChatName": "产品研发核心评审群"
}
```
**响应体（200 OK）**：
```json
{
  "code": 200,
  "msg": "新增成功",
  "success": true,
  "time": "2026-12-17T11:20:00.123Z",
  "data": {
    "meetingId": 1002,
    "title": "Q2 智能硬件新品发布与预算评审会",
    "status": "0",
    "wakeWord": "小美同学",
    "interjectMode": "2"
  }
}
```

#### 1.2 结束会议 `POST /meeting/{meetingId}/end`
**请求体（可选 JSON）**：
```json
{
  "autoGenerateMinutes": true
}
```
**响应体（200 OK）**：
```json
{
  "code": 200,
  "msg": "会议已结束，结构化纪要已生成",
  "success": true,
  "data": {
    "meetingId": 1001,
    "status": "3",
    "minutesId": 12,
    "minutesVersion": 1,
    "actionCount": 4
  }
}
```

#### 1.3 标记观点反馈 `PATCH /meeting/insight/{insightId}/feedback`
**请求体（JSON）**：
```json
{
  "userFeedback": "1"
}
```
**响应体**：标准 `ResponseBaseModel`。

---

### 2. 会议纪要管理（`prefix: /meeting/minutes`）

| 方法 | 路径 | 权限标识 | 说明 |
| :--- | :--- | :--- | :--- |
| `GET` | `/meeting/minutes/{meetingId}` | `meeting:meeting:query` | 获取指定会议的全部纪要版本列表与最新正文 |
| `POST` | `/meeting/minutes/{meetingId}/generate` | `meeting:minutes:edit` | 基于逐字稿 + 采纳观点 + 问答记录，调用强推理模型生成新版本纪要并自动拆解待办 |
| `PUT` | `/meeting/minutes/{minutesId}` | `meeting:minutes:edit` | 人工在线编辑纪要 Markdown（可选择原地保存或另存为新版本 `createNewVersion: boolean`） |
| `GET` | `/meeting/minutes/{minutesId}/export` | `meeting:meeting:query` | 导出会议纪要为 `.md` 文件下载（`Content-Disposition: attachment`） |
| `POST` | `/meeting/minutes/{minutesId}/push-feishu` | `meeting:feishu:push` | 一键同步飞书：创建云文档 + 发群消息卡片 + 同步关联待办为飞书任务 |

#### 2.1 一键同步飞书 `POST /meeting/minutes/{minutesId}/push-feishu`
**请求体（JSON）**：
```json
{
  "feishuChatId": "oc_demo_product_group",
  "syncDoc": true,
  "sendCard": true,
  "syncActions": true
}
```
**响应体（200 OK）**：
```json
{
  "code": 200,
  "msg": "同步飞书成功",
  "success": true,
  "data": {
    "mode": "mock",
    "feishuDocToken": "doccnDemo1001v1",
    "feishuDocUrl": "https://feishu.cn/docx/doccnDemo1001v1",
    "feishuMsgId": "om_demo_1001_card",
    "syncedActionCount": 4,
    "pushStatus": "1",
    "pushTime": "2026-12-17T11:35:10.000Z"
  }
}
```

---

### 3. 会议行动项 / 待办管理（`prefix: /meeting/action`）

| 方法 | 路径 | 权限标识 | 说明 |
| :--- | :--- | :--- | :--- |
| `GET` | `/meeting/action/list` | `meeting:action:list` | 分页查询待办列表（可按 `meetingId`、`status`、`assigneeName`、`priority` 筛选） |
| `POST` | `/meeting/action` | `meeting:action:add` | 手动新增会议待办 |
| `PUT` | `/meeting/action` | `meeting:action:edit` | 修改待办标题、负责人、截止日期、优先级、状态 |
| `DELETE` | `/meeting/action/{actionIds}` | `meeting:action:remove` | 批量删除待办 |
| `POST` | `/meeting/action/{actionId}/sync-feishu` | `meeting:feishu:push` | 单条待办同步为飞书任务并返回 `feishuTaskGuid` |

---

### 4. 可插拔 AI 引擎与飞书配置（`prefix: /meeting/config`）

| 方法 | 路径 | 权限标识 | 说明 |
| :--- | :--- | :--- | :--- |
| `GET` | `/meeting/config/ai` | `meeting:config:list` | 读取当前 AI 引擎（ASR/LLM/TTS/阀门）及飞书联动配置（敏感 Key 脱敏返回） |
| `PUT` | `/meeting/config/ai` | `meeting:config:edit` | 动态保存配置到 `sys_config` 并立即刷新 Redis 缓存与 Provider 工厂 |
| `POST` | `/meeting/config/ai/test` | `meeting:config:edit` | 测试当前大模型 / 飞书配置连通性，返回延迟与当前生效模式（`cloud` / `mock`） |
| `GET` | `/meeting/config/feishu/chats` | `meeting:meeting:query` | 获取可选飞书群列表（`real` 模式查飞书接口，`mock` 模式返回演示群列表） |

---

## 二、WebSocket 实时会议室通信协议

### 1. 连接端点与鉴权
- **URL**：`ws(s)://<host>/dev-api/ws/meeting/{meetingId}?token=<JWT_TOKEN>`
  （后端实际路由：`/ws/meeting/{meeting_id}`）
- **鉴权逻辑**：
  1. 解析 Query 参数 `token`（兼容 `Sec-WebSocket-Protocol` 或 `Authorization` 头）。
  2. 复用 RuoYi `LoginService` JWT + Redis 会话校验；校验失败返回 WebSocket close code `4001` (`Unauthorized`)。
  3. 校验 `meetingId` 存在且未被删除；不存在返回 close code `4004` (`Meeting not found`)。
  4. 校验通过后，将会议状态自动置为 `1`（进行中，若为 `0`），并向客户端推送 `SESSION_READY`。

### 2. 数字人状态机（Redis 热状态 `meeting:{id}:state`）
- `LISTENING`：静默旁听（默认）
- `THINKING`：快对话脑思考中（收到唤醒词或文字提问）
- `SPEAKING`：语音播报回答或主动语音插话中
- `ALERT`：慢思考脑发现中高度风险，举手/皱眉提醒态
- `FOLLOWUP`：回答结束后 10 秒追问免唤醒窗口（或被打断后等待参会人说完新问题）

### 3. 上行消息协议（前端 → 后端）

> 支持两种帧类型：
> 1. **Binary 帧**：原始 `16kHz / 16bit / 单声道 PCM` 音频流切片（每 100ms = 3200 bytes），直接喂给当前 `ASRProvider`。
> 2. **Text 帧（JSON）**：统一信封 `{ "type": "...", "requestId": "uuid", "payload": { ... } }`。

| `type` | `payload` 字段说明 | 作用 |
| :--- | :--- | :--- |
| `AUDIO_CHUNK` | `{ "audioBase64": "...", "sampleRate": 16000, "rms": 0.08, "isSpeech": true }` | JSON 封装的音频切片（便于调试或浏览器不支持裸二进制帧时使用） |
| `SIMULATE_SPEECH` | `{ "speaker": "张三", "text": "...", "isFinal": true, "triggerSlowBrain": false }` | **演示/无麦联调专用**：直接注入一条拟真发言，走完整转写落库 → 唤醒词检测 → 慢思考脑巡检全链路 |
| `TEXT_QUERY` | `{ "question": "刚才预算定了多少？", "asker": "李四", "quickAction": "" }` | 文字框直接提问（`quickAction` 可选 `summary_5min` / `check_risks`） |
| `INTERRUPT` | `{ "turnId": "t_xxx", "spokenCharIndex": 28, "playedAudioMs": 2400, "reason": "vad_barge_in" }` | **秒级打断急刹车**：前端 VAD 检测到持续人声或用户点击“闭嘴”按钮时立即发送；后端 `cancel()` 正在运行的 LLM/TTS 任务，并按 `spokenCharIndex` 截断上下文与 `mt_qa_log.spoken_answer` |
| `CONTROL` | `{ "action": "set_interject_mode" \| "trigger_slow_brain" \| "mute_avatar" \| "end_followup", "value": ... }` | 实时控制小美策略（切换插话模式、立即手动触发一次慢思考挑错、静音闭嘴等） |
| `PING` | `{ "ts": 1765969200000 }` | 心跳保活（每 20s 一次） |

### 4. 下行消息协议（后端 → 前端）

统一 JSON 信封：`{ "type": "...", "ts": 1765969200123, "payload": { ... } }`

| `type` | `payload` 结构示例 | 说明 |
| :--- | :--- | :--- |
| `SESSION_READY` | `{ "meetingId": 1001, "title": "...", "state": "LISTENING", "wakeWord": "小美同学", "interjectMode": "2", "providerMode": "mock", "rollingSummary": "..." }` | 握手成功后立即下发当前会议快照与 AI 运行模式 |
| `TRANSCRIPT_UPDATE` | `{ "transcriptId": 88, "seqNo": 12, "speakerLabel": "张三", "content": "我们Q2硬件采购打算批15万...", "startMs": 42000, "endMs": 46500, "isFinal": true }` | 实时字幕上屏（`isFinal=false` 覆盖当前临时行，`true` 固化） |
| `AVATAR_STATE` | `{ "state": "speaking", "emotion": "friendly", "reason": "answering_query", "turnId": "t_101", "followupRemainSec": 0 }` | 驱动 2D 数字人切换状态与表情（`listening` / `thinking` / `speaking` / `alert` / `followup`） |
| `QA_STARTED` | `{ "turnId": "t_101", "question": "预算超了吗？", "askerLabel": "张三", "inputType": "voice" \| "followup" \| "text" \| "quick_summary" }` | 快问答受理后**首字之前**立即下发，前端可先行渲染“小美同学正在回答”占位（快捷指令“总结刚才 5 分钟”走 `quick_summary`，界面显示“正在思考”）；计时起点为收到语音定稿或文字提问的时刻（含预处理） |
| `QA_DELTA` | `{ "turnId": "t_101", "question": "预算超了吗？", "delta": "根据刚才记录，", "accumulatedText": "根据刚才记录，", "isFinal": false }` | 快对话脑流式吐字，前端实时展示在对话气泡里 |
| `TTS_AUDIO` | `{ "turnId": "t_101", "seq": 1, "text": "根据刚才记录，总预算超了5万元。", "audioBase64": "...", "audioFormat": "mp3" \| "pcm" \| "browser_tts", "durationMs": 2200, "lipSyncLevels": [0.1, 0.7, 0.9, 0.4, 0.2], "charStart": 0, "charEnd": 17, "isEnd": false }` | 流式语音切片 + 口型振幅包络 + 对应字符偏移区间（`charStart..charEnd` 用于打断时精确计算已播字数；当无云端 TTS 时 `audioFormat="browser_tts"`，前端自动用 Web Speech API 播报并同步动画） |
| `QA_DONE` | `{ "turnId": "t_101", "qaId": 15, "fullAnswer": "...", "spokenAnswer": "...", "wasInterrupted": false, "firstTokenMs": 320 }` | 本轮回答正常结束落库回执 |
| `INTERRUPTED_ACK` | `{ "turnId": "t_101", "spokenAnswer": "根据刚才记录，总预算超了...", "discardedChars": 42, "state": "FOLLOWUP" }` | 打断急刹车确认，告知前端后端已取消上游任务并截断记忆 |
| `PROACTIVE_INSIGHT` | `{ "insightId": 9, "category": "data_anomaly", "severity": 9, "title": "预算超出预设红线 5 万元", "content": "...", "spokenScript": "不好意思打断一下，刚才提到的15万预算比会前定的10万红线超了5万，要不要确认一下？", "triggerQuote": "硬件采购打算批15万", "notifyType": "1", "cooldownSeconds": 180 }` | 慢思考脑巡检结果推送：初次下发 `notifyType` 只会是 `0`（进侧边栏）或 `1`（弹窗+数字人举手），`2` 仅在语音确认后由 `INSIGHT_VOICE_CONFIRMED` 升级出现。**卡片先落库下发**（`insightId` 为真实主键，可直接采纳/忽略），随后再在后台等待语音插话时机 |
| `INSIGHT_VOICE_CONFIRMED` | `{ "insightId": 9, "notifyType": "2" }` | 提醒卡通过喘气间隙与冷却检查、且语音播报任务成功安排后下发，前端将该卡升级为语音播报态；若此时快问答进行中，问答优先，卡片保持弹窗态、不会收到本确认 |
| `ROLLING_SUMMARY` | `{ "summary": "当前已确认议题：...", "updatedAt": "2026-12-17T11:25:00Z", "turnCount": 14 }` | 慢思考脑滚动压缩后的阶段摘要更新 |
| `ERROR` | `{ "code": "PROVIDER_FALLBACK", "message": "云端模型响应超时，已自动切换至备用引擎" }` | 非致命告警或错误提示 |
| `PONG` | `{ "ts": 1765969200000 }` | 心跳响应 |

> **巡检触发规则（2/8 秒）**：首句定稿后等 2 秒合并发言；持续发言自首句定稿起最迟 8 秒触发，临时字幕（`isFinal=false`）只延长当前批次等待、不单独启动模型。`meeting.ai.slow_brain.interval` 生效区间 5~8 秒，旧配置 25 按 8 处理。同场巡检不并发，推理期间的新发言排队为下一批、不丢失；`CONTROL.trigger_slow_brain` 手动触发跳过等待立即执行。快问答（`QA_STARTED`/`QA_DELTA`）与主动语音插话冲突时问答优先。

---

## 三、Redis 实时上下文 Key 规范

| Key | 数据类型 | TTL | 用途 |
| :--- | :--- | :--- | :--- |
| `meeting:{id}:state` | String | 4h | 当前状态机状态（`LISTENING`/`THINKING`/`SPEAKING`/`ALERT`/`FOLLOWUP`） |
| `meeting:{id}:rolling_summary` | String | 4h | 慢思考脑维护的滚动压缩摘要（始终控制在 500 字以内） |
| `meeting:{id}:recent_turns` | List (JSON) | 4h | 最近 30 条定稿逐字稿（裁剪保留近 3~5 分钟原话） |
| `meeting:{id}:recent_qa` | List (JSON) | 4h | 最近 8 轮小美对话上下文（打断后仅写入 `spoken_answer` + `[此处被参会人打断]` 标记） |
| `meeting:{id}:cooldown` | String | `cooldown_seconds`（默认 180s） | 主动语音插话冷却锁，Key 存在时严禁触发 `notifyType=2` |
| `meeting:{id}:last_speech_ts` | String (ms) | 4h | 最近一次检测到人声结束的时间戳，用于判断是否满足 **1.5 秒喘气间隙** |
