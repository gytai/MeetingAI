# MeetingAI 桌面客户端上传协议草案 v0.2

状态：供 PM、客户端和服务端评审。本文只做原型与协议设计，不代表五个分片接口已经在后端注册或已经联通。

## 1. 先确认当前实现和 URL 拼接

### 1.1 前端、代理和后端前缀

- `frontend/web/src/utils/request.ts` 创建 Axios 实例时使用 `import.meta.env.VITE_APP_BASE_API`。开发环境 `frontend/web/.env.development` 将它配置为 `/dev-api`，生产、staging、docker 分别是 `/prod-api`、`/stage-api`、`/docker-api`。
- 前端 API 文件传入的 `url` 是相对路径。例如登录使用 `/login`，建会使用 `/meeting`，录音整文件上传使用 `/meeting/{meetingId}/recordings/upload`。Axios 最终把 `baseURL + url` 拼成 `/dev-api/...`，不会再插入未配置的版本前缀。
- `frontend/web/vite.config.ts` 的 `/dev-api` 代理把请求转发到 `http://127.0.0.1:9199`，`rewrite` 只删除一次 `/dev-api`。所以浏览器请求 `/dev-api/meeting`，开发后端收到的是 `/meeting`。
- `backend/.env.dev` 配置 `APP_ROOT_PATH='/dev-api'`。`backend/app.py` 启动 Uvicorn 时把 `AppConfig.app_root_path` 传给 `root_path`。这是部署前缀元数据，FastAPI 控制器本身仍注册不带 `/dev-api` 的路径。
- `backend/module_meeting/controller/meeting_controller.py` 和 `recording_controller.py` 的路由器前缀都是 `/meeting`，由 `auto_register_routers` 自动注册。登录控制器注册 `/login`。因此开发环境的外部 URL 以 `/dev-api` 开头，后端注册路径不含它。

### 1.2 已实现与待开发的边界

| 能力 | 当前后端注册路径 | 当前状态 | 原型中的说明 |
| --- | --- | --- | --- |
| 登录 | `POST /login` | 已实现 | 前端发送表单，读取顶层 `token` |
| 建会 | `POST /meeting` | 已实现 | `meeting_controller.add_meeting` 返回真实 `meetingId`；支持 `X-Idempotency-Key` 幂等 |
| 按幂等键反查会议 | `GET /meeting/idempotency?key=` | 已实现 | 建会响应丢失后确认映射，未命中不新建会议 |
| 整文件导入并自动建会 | `POST /meeting/recordings/import` | 已实现 | multipart `files`，会创建会议并写入录音 |
| 向已有会议追加整文件 | `POST /meeting/{meetingId}/recordings/upload` | 已实现 | multipart `files`，每个文件单独校验并追加 |
| `initUpload`、`uploadChunk`、`queryChunks`、`completeUpload`、`abortUpload` | 下表中的路径 | **已实现**（M1，迁移 0002） | `upload_controller`，`order_num=21` 早于 recording/meeting 控制器 |

整文件服务层在 `backend/module_meeting/service/recording_service.py` 中按文件名后缀校验音频，并以 `500 * 1024 * 1024` 字节限制单个文件；分片上传复用同一常量。分片会话、已收分片查询、分片哈希校验、合并完成回执见 `backend/module_meeting/service/upload_service.py`；同一会议累计上限仍未启用。

**归属校验**：整文件接口（`POST /meeting/{meetingId}/recordings/upload`）与分片接口（`initUpload`）均**仅会议创建者或主持人可写**，越权返回 `MEETING_ACCESS_DENIED`；两者共用 `module_meeting/service/meeting_access.py` 的 `assert_meeting_writable`，空账号一律拒绝。`POST /meeting/recordings/import` 自建会议，天然满足该口径。

### 1.3 五个分片接口的逐项路径表

下表路径已在后端注册。它们统一挂在 `/meeting` 下。客户端最终路径是 `VITE_APP_BASE_API + 相对 url`，开发环境示例均以 `/dev-api` 开头。

| 接口 | HTTP 方法 | 后端注册路径（拟） | 客户端相对 `url` | 开发环境客户端最终路径示例 |
| --- | --- | --- | --- | --- |
| `initUpload` | `POST` | `/meeting/{meetingId}/uploads/init` | `/meeting/{meetingId}/uploads/init` | `/dev-api/meeting/mtg_123/uploads/init` |
| `uploadChunk` | `PUT` | `/meeting/uploads/{uploadId}/chunks/{seq}` | `/meeting/uploads/{uploadId}/chunks/{seq}` | `/dev-api/meeting/uploads/upl_123/chunks/0` |
| `queryChunks` | `GET` | `/meeting/uploads/{uploadId}/chunks` | `/meeting/uploads/{uploadId}/chunks` | `/dev-api/meeting/uploads/upl_123/chunks` |
| `completeUpload` | `POST` | `/meeting/uploads/{uploadId}/complete` | `/meeting/uploads/{uploadId}/complete` | `/dev-api/meeting/uploads/upl_123/complete` |
| `abortUpload` | `POST` | `/meeting/uploads/{uploadId}/abort` | `/meeting/uploads/{uploadId}/abort` | `/dev-api/meeting/uploads/upl_123/abort` |

拼接示例：`baseURL='/dev-api'`，`url='/meeting/mtg_123/uploads/init'`，浏览器发送 `/dev-api/meeting/mtg_123/uploads/init`，Vite 代理重写为后端 `/meeting/mtg_123/uploads/init`。正式部署把 `baseURL` 和代理前缀一起换成对应环境的 `/prod-api`、`/stage-api` 或 `/docker-api`，不能把 `/dev-api` 再手写进 API 文件。

## 2. 认证、请求头和会话生命周期

### 2.1 真实登录接口

桌面端复用现有 Web 后台登录，不创建独立账号，也不凭空增加刷新接口。

1. 首次登录前让用户填写并确认服务器地址。客户端向 `baseURL + '/login'` 发送 `application/x-www-form-urlencoded`，字段是 `username`、`password`，验证码开启时再带 `code`、`uuid`，可选 `locale`。
2. `login_controller.login` 调用现有认证服务。正常响应是 RuoYi 封装的顶层字段，关键字段如下。`request.ts` 返回 `response.data`，因此前端登录代码读取的是 `result.token`，不是 `result.data.token`。

   ```json
   {
     "code": 200,
     "msg": "登录成功",
     "success": true,
     "token": "<JWT>",
     "time": "2026-12-21T02:00:00Z"
   }
   ```

3. 后续请求带 `Authorization: Bearer <JWT>`。`frontend/web/src/utils/request.ts` 目前由 `getToken()` 读取 `Admin-Token`，再拼成该请求头。这个 cookie 细节属于 Web 前端实现，桌面端原型不得落明文 cookie。桌面端应把 token 按“服务器地址 + 账号”作为键，用 Electron safeStorage 加密后保存到系统凭据库（macOS 密钥材料在 Keychain、Windows 走 DPAPI），密文落 `userData`，不落明文 cookie/localStorage，内存中只保留当前会话所需的值（主人已拍板：保留 safeStorage，不改用原生钥匙串条目）。
4. 需要用户资料时调用 `GET baseURL + '/getInfo'`，响应由 `request.ts` 返回服务端封装的顶层字段，包含 `user`、`roles`、`permissions` 等。它只用于确认当前账号和权限，不能替代登录 token。

### 2.2 服务端会话行为和续期

后端登录成功后签发 JWT，并把 token 写入 Redis 的 `access_token:{session_id}`。开发配置默认 `JWT_REDIS_EXPIRE_MINUTES=30`，JWT 本身默认有效期是 `JWT_EXPIRE_MINUTES=1440`，实际值以服务端配置为准。每次受保护请求由 `LoginService._resolve_current_user` 同时校验 JWT 和 Redis token。普通接口会原子续期 Redis 会话 TTL，插件会话则明确不续期主会话。没有可供桌面端调用的 refresh token endpoint。

`APP_SAME_TIME_LOGIN=true` 时 Redis 键按 `session_id` 区分会话，允许同一账号同时登录。若服务端关闭该配置，键会按用户 ID 保存，新的登录可能使旧会话失效。桌面端因此要把账号和服务器地址显示在重新登录提示里，用户重新登录**同一账号**前先核对服务器地址，成功后再恢复队列。

### 2.3 过期、401 和重新登录

- 网络层的 HTTP `401`，或业务响应 `code=401`、`auth.tokenExpired`、`auth.signInRequired`，都视为登录态不可用。客户端立即暂停上传队列和自动重试，不删除本地会议、录音、`uploadId` 或分片元数据。
- 提示“登录已过期，请核对服务器地址后重新登录”。重新登录成功并确认账号与服务器地址一致后，先读取本地队列，再按恢复流程查询服务端已收分片。不要盲目从第 0 片重传。
- 连接失败、DNS、超时、408、429、500、502、503、504 只进入退避队列。429 遵守 `Retry-After`。401 不做无条件退避重试。
- 403、404、409、413、415、422、扩展名/MIME 错误和哈希错误显示可操作原因。用户取消时先停止新的分片请求，再确认 `abortUpload` 结果。未确认取消前不能把空间或本地文件当作已释放。

## 3. 音频格式、contentType 和 500 MB 规则

### 3.1 后端实际格式校验

`backend/module_ai/offline_transcriber.py` 的 `ALLOWED_AUDIO_EXTENSIONS` 是 `.wav`、`.mp3`、`.m4a`、`.webm`、`.ogg`、`.flac`、`.aac`、`.mp4`、`.amr`、`.opus`、`.wma`。`guess_audio_mime` 对应的规范 MIME 是：

| 扩展名 | `guess_audio_mime` 规范 MIME |
| --- | --- |
| `.wav` | `audio/wav` |
| `.mp3` | `audio/mpeg` |
| `.m4a`、`.mp4` | `audio/mp4` |
| `.webm` | `audio/webm` |
| `.ogg`、`.opus` | `audio/ogg` |
| `.flac` | `audio/flac` |
| `.aac` | `audio/aac` |
| `.amr` | `audio/amr` |
| `.wma` | `audio/x-ms-wma` |

当前整文件服务先看文件扩展名。`UploadFile.content_type` 为空或为 `application/octet-stream` 时才调用 `guess_audio_mime`，然后把 MIME 写入录音记录。当前代码没有把非空的浏览器 MIME 与扩展名做严格一致性拒绝。分片协议应在 `initUpload` 规范化 `contentType`，按上表和扩展名交叉校验，遇到不匹配返回 `UNSUPPORTED_MEDIA_TYPE`，避免只相信客户端头部。

原型的文件选择器与提示必须只列上述扩展名。浏览器对 `.mp4`、`.webm` 可能给出 `video/mp4`、`video/webm`，客户端按扩展名归一化为 `audio/mp4`、`audio/webm` 后再提交，服务端仍以扩展名和实际解码校验为准。

### 3.2 单文件和同一会议累计量

- 现状固定为**单文件不超过 500 MB**，代码按 `500 * 1024 * 1024` 字节判断。空文件拒绝。4 MB 分片大小保持不变，最后一片可以更小。
- 同一会议可以追加多段录音。当前后端和本协议草案默认**不设固定的单会议累计上限**。单会议累计上限是否启用、取值和错误码策略列为待主人确认的可配置策略，不能把单文件 500 MB 误写成会议总量上限。
- 举例：录音 A 为 490 MB，录音 B 为 490 MB。两段各自小于 500 MB，合计约 980 MB。默认草案应允许先后追加并分别创建上传会话，不返回“跨段合计超过 500 MB”的拒绝。只有主人确认并启用可配置会议配额后，服务端才在 `initUpload` 依据该配置返回 `MEETING_QUOTA_EXCEEDED`。

## 4. 分片数据结构和通用响应

### 4.1 UploadSession

```json
{
  "uploadId": "upl_01J...",
  "meetingId": "mtg_01J...",
  "localRecordingId": "rec_local_01J...",
  "fileName": "数据工程部周会.m4a",
  "contentType": "audio/mp4",
  "fileSize": 73400320,
  "fileSha256": "<optional-final-sha256>",
  "chunkSize": 4194304,
  "totalChunks": 18,
  "receivedBytes": 4194304,
  "status": "uploading",
  "expiresAt": "2026-12-27T08:00:00Z"
}
```

`totalChunks = ceil(fileSize / 4194304)`。`fileSize` 为 0 返回 `EMPTY_FILE`，大于 500 MB 返回 `FILE_TOO_LARGE`。若服务器启用主人确认的会议累计策略，才额外检查会议配额。

### 4.2 已收分片字段只保留 `receivedChunks`

所有协议响应只使用一个字段 `receivedChunks`。它是按 `seq` 升序排列的对象数组，既给出序号，也给出校验所需的元数据。客户端只维护这一份清单。

```json
{
  "receivedChunks": [
    {
      "seq": 0,
      "size": 4194304,
      "sha256": "<lowercase-hex-sha256>",
      "receivedAt": "2026-12-20T08:20:00Z"
    },
    {
      "seq": 5,
      "size": 1234,
      "sha256": "<lowercase-hex-sha256>",
      "receivedAt": "2026-12-20T08:21:00Z"
    }
  ]
}
```

通用 JSON 响应沿用 `{ code, msg, success, time, data }`。协议额外建议服务端回 `requestId`，客户端在请求头中发送 `X-Request-Id`。二进制片段使用 `Content-Type: application/octet-stream`，不能把 `X-Request-Id` 当幂等键。

## 5. 五个分片接口的请求和响应草案

### 5.1 `initUpload`

`POST /meeting/{meetingId}/uploads/init`

请求头至少包含 `Authorization: Bearer <JWT>`、`Content-Type: application/json`、`X-Client-Version: 0.2.0`、`X-Request-Id: <uuid>`。请求体：

```json
{
  "localRecordingId": "rec_local_01J...",
  "fileName": "数据工程部周会.m4a",
  "contentType": "audio/mp4",
  "fileSize": 73400320,
  "fileSha256": "<optional-final-sha256>"
}
```

服务端校验登录会话、**会议归属（仅创建者或主持人可写，否则 `MEETING_ACCESS_DENIED`）**、扩展名/MIME、单文件大小和可选会议配额。相同 `meetingId + localRecordingId + fileSha256` 返回已有活跃会话，避免重启时创建重复 `uploadId`（已实现）。

`X-Idempotency-Key` 在同一账号内由唯一约束 `uk_mt_upload_idem (create_by, idempotency_key)` 保证唯一：并发同键 init 由数据库拦截后回读已提交会话，不产生第二个 `uploadId`。幂等键命中时若 `meetingId`、`localRecordingId`、`fileSize` 或整文件 SHA-256 与已绑定会话不一致，返回 `IDEMPOTENCY_KEY_CONFLICT`，**不静默返回旧会话**；绑定的会话已中止时同样返回冲突，客户端须改用新的幂等键。init 命中已过期会话时，先把旧会话置为 `expired` 并释放幂等键与文件身份占用，再按本次请求新建会话（同键重建、不带键、同 `localRecordingId + fileSha256` 三种方式都能拿到新的 `uploadId`）；旧 `uploadId` 保留但后续 `uploadChunk`/`queryChunks`/`completeUpload`/`abortUpload` 一律返回 `410 UPLOAD_EXPIRED`。

成功响应示例：

```json
{
  "code": 200,
  "msg": "操作成功",
  "success": true,
  "data": {
    "uploadId": "upl_01J...",
    "meetingId": "mtg_01J...",
    "chunkSize": 4194304,
    "totalChunks": 18,
    "expiresAt": "2026-12-27T08:00:00Z",
    "receivedChunks": []
  }
}
```

### 5.2 `uploadChunk`

`PUT /meeting/uploads/{uploadId}/chunks/{seq}`

请求头：

```http
Authorization: Bearer <JWT>
Content-Type: application/octet-stream
Content-Length: 4194304
X-Chunk-SHA256: <lowercase-hex-sha256>
X-Meeting-Id: mtg_01J...
X-Request-Id: <uuid>
```

`seq` 从 0 到 `totalChunks - 1`。除最后一片外，片长必须为 4 MB；最后一片不得超过 `fileSize - seq * chunkSize`。服务端按 `(uploadId, seq)` 唯一保存，**先判累计配额再落盘**（超 500MB 直接返回 413，不留磁盘残留），再校验片长和 SHA-256 后写盘。相同摘要的重试返回幂等成功，摘要不同的重试在新片校验通过后覆盖旧片，不追加尾部。`X-Meeting-Id` 是**可选请求头**：提供时必须与上传会话归属会议一致，不一致返回 `MEETING_ID_MISMATCH`；不提供时服务端只按 `uploadId` 归属校验。会话过期返回 `410 UPLOAD_EXPIRED`。

成功响应只返回一个 `chunk` 对象，不再复制一份序号清单：

```json
{
  "code": 200,
  "success": true,
  "data": {
    "uploadId": "upl_01J...",
    "chunk": {
      "seq": 0,
      "size": 4194304,
      "sha256": "<sha256>",
      "receivedAt": "2026-12-20T08:20:00Z",
      "overwrote": false
    }
  }
}
```

### 5.3 `queryChunks`

`GET /meeting/uploads/{uploadId}/chunks`

服务端校验 token、上传会话和会议归属，只返回当前用户可见会话；会话过期返回 `410 UPLOAD_EXPIRED`。响应只使用 `receivedChunks`：

```json
{
  "code": 200,
  "success": true,
  "data": {
    "uploadId": "upl_01J...",
    "status": "uploading",
    "receivedChunks": [
      { "seq": 0, "size": 4194304, "sha256": "<sha256>", "receivedAt": "2026-12-20T08:20:00Z" },
      { "seq": 5, "size": 1234, "sha256": "<sha256>", "receivedAt": "2026-12-20T08:21:00Z" }
    ],
    "expiresAt": "2026-12-27T08:00:00Z"
  }
}
```

客户端以 `receivedChunks[].seq` 和 `receivedChunks[].sha256` 为准，只补传缺失或摘要不同的片段。

### 5.4 `completeUpload`

`POST /meeting/uploads/{uploadId}/complete`

请求体：

```json
{
  "meetingId": "mtg_01J...",
  "fileSha256": "<full-file-sha256>",
  "totalChunks": 18,
  "totalBytes": 73400320
}
```

服务端按以下顺序处理：校验会话和权限（会话过期返回 `410 UPLOAD_EXPIRED`），确认所有序号存在并核对片长、分片摘要及总字节数，**合并前逐片重算 SHA-256 与登记摘要比对**（不一致返回 `CHUNK_HASH_MISMATCH`，分片文件缺失返回 `UPLOAD_INCOMPLETE`），按序合并到临时文件并校验整文件 SHA-256，原子替换最终文件，再把会话标为 `completed`。**整文件 SHA-256 必填**（init 或 complete 任一提供），缺失返回 `FILE_HASH_REQUIRED`，不允许跳过整文件校验。以 `uploadId` 建立唯一转写触发记录。重复 complete 直接返回第一次的成功结果和同一个 `transcriptionJobId`，不能重复触发。

并发 complete 由条件 UPDATE 原子抢占（`uploading -> completing`）保证只有一方合并，另一方读到已完成结果或 `UPLOAD_IN_PROGRESS`；合并失败把会话放回 `uploading` 并保留分片，客户端可 query 后重试。合并成功后按现有 reprocess 口径真正触发一次后台转写。

`transcriptionTriggered` 口径：仅表示**本次请求是否真正启动了后台转写**。以下情况返回 `false` 并在 `transcriptionMessage` 给出原因，合并本身仍成功、录音保持 `pending`，客户端可稍后调用重新转写接口：

- 该会议已有转写任务在运行（不重复触发）；
- 语音识别或大模型服务不可达等触发失败；
- 重复 complete（返回第一次的同一 `transcriptionJobId`，不再触发）。

成功示例：

```json
{
  "code": 200,
  "success": true,
  "data": {
    "uploadId": "upl_01J...",
    "status": "completed",
    "transcriptionJobId": "trn_01J...",
    "transcriptionTriggered": true,
    "transcriptionMessage": "",
    "recordingId": 123,
    "fileSha256": "<full-file-sha256>"
  }
}
```

### 5.5 `abortUpload`

`POST /meeting/uploads/{uploadId}/abort`

```json
{ "meetingId": "mtg_01J...", "reason": "user_cancelled" }
```

服务端校验归属与 `meetingId` 一致（不一致返回 `MEETING_ID_MISMATCH`）后把会话标为 `aborted`，删除未合并临时片段。重复 abort 返回成功，不触发转写。已完成会话返回 `UPLOAD_ALREADY_COMPLETED`；合并进行中返回 `UPLOAD_IN_PROGRESS`；会话过期返回 `410 UPLOAD_EXPIRED`。未收到成功响应时保留本地 `aborting` 状态，下一次联网再查询和清理。

## 6. 离线临时会议、录音关联和恢复

### 6.1 本地持久化

离线新建会议时先生成随机 `localMeetingId`，立即写入受保护的本地数据库或加密文件。每段录音再生成 `localRecordingId`，持久化 `localMeetingId`、安全本地路径、文件名、扩展名、规范 `contentType`、字节数、文件 SHA-256、录音状态和最近错误。token 只进 safeStorage 加密的系统凭据库（密文落 `userData`），不写入录音 JSON、日志或明文 cookie。

原型状态可以这样展示：

```json
{
  "localMeetingId": "local_mtg_01J...",
  "serverMeetingId": null,
  "title": "数据工程部周会",
  "recordings": [
    {
      "localRecordingId": "rec_local_01J...",
      "localPath": "<protected-local-path>",
      "fileName": "周会.m4a",
      "contentType": "audio/mp4",
      "fileSize": 73400320,
      "fileSha256": "<sha256>",
      "status": "waiting_meeting"
    }
  ],
  "syncState": "offline"
}
```

### 6.2 联网恢复的顺序

1. 启动或网络恢复时先检查本地路径、文件大小和 SHA-256。文件不存在或被改动时暂停该条并保护其余录音。
2. 先用**同一个幂等键**建会。客户端发送 `X-Idempotency-Key: localMeetingId`，服务端把该键与当前账号绑定，并让同一键的重试返回同一真实 `meetingId`。**已实现**：`POST /meeting` 读取该请求头，映射存 `mt_meeting_idempotency`（`create_by + idempotency_key` 唯一），映射与建会在同一事务写入；并发同键由唯一约束拦截后回滚并改查已提交的那一条。
3. 如果建会响应丢失，客户端不得换新键再次 POST。使用同一个键重试，或调用 `GET /meeting/idempotency?key=<localMeetingId>` 反查（**已实现**，未命中返回 `data` 为 `null`，不会新建会议）。重启后继续使用同一键。幂等键绑定的会议若已被删除，服务端返回 `IDEMPOTENCY_KEY_BOUND_TO_DELETED_MEETING`，客户端不得复用该键重试。
4. 建会成功后，客户端以原子事务持久化 `localMeetingId -> serverMeetingId` 映射，再处理这场会议的录音。建会明确失败时保留录音和本地会议，按退避重试，不删除数据。
5. 每段录音使用真实 `serverMeetingId` 调用 `initUpload`。保存返回的 `uploadId` 和 `chunkSize`，再调用 `queryChunks`，只上传 `receivedChunks` 中没有或摘要不一致的片段，最后调用 `completeUpload`。
6. `initUpload` 也使用 `localRecordingId + fileSha256` 做幂等键。响应丢失时用同样身份重试并复用服务器会话。重启后从本地映射恢复，不重新生成文件或 `uploadId`。
7. 服务器返回 completed 但客户端响应丢失时，下一次先 query 或 complete 同一 `uploadId`，读取同一个 `transcriptionJobId`。服务器返回 expired 时保留原文件并新建会话，不能复用旧 `uploadId`。

上传会话表、按文件身份复用 `uploadId` 和转写触发唯一约束已实现（迁移 0002/0003）。`completeUpload` 已实现合并权原子抢占（`uploading -> completing`），并发 complete 只有一方合并，另一方读到已完成结果或 `UPLOAD_IN_PROGRESS`；合并失败把会话放回 `uploading` 并保留分片，客户端可 query 后重试。合并成功后按现有 reprocess 口径真正触发一次转写，触发失败不回滚合并，录音保持 `pending`，响应中 `transcriptionTriggered=false` 并带 `transcriptionMessage`。原型可以演示 `waiting_meeting`、`meeting_create_retry`、`mapping_saved`、`querying_chunks`、`uploading`、`completed`、`auth_paused`、`protected_after_failure` 等状态。

## 7. 状态、错误和配额提示

```text
local_draft
  ├─ 离线录音 → waiting_meeting
  ├─ 联网建会成功并保存映射 → meeting_ready
  └─ 建会明确失败 → meeting_create_retry（保留全部录音）
meeting_ready
  └─ initUpload 成功 → uploading
uploading
  ├─ 网络失败 → retry_wait
  ├─ 401 或业务过期 → auth_paused
  ├─ queryChunks → 只补传缺失/摘要不同的 seq
  ├─ 用户取消 → aborting → aborted
  ├─ 上传会话过期 → expired（保留原文件，新建会话）
  └─ completeUpload 校验成功 → completed → transcribing
```

| 错误码/场景 | 处理 |
| --- | --- |
| `401`、`AUTH_EXPIRED`、`auth.tokenExpired` | 暂停队列，核对服务器地址后重新登录，恢复前先 query |
| 网络失败、408、429、500、502、503、504 | 指数退避并保留本地数据，429 遵守 `Retry-After` |
| `MEETING_NOT_FOUND`、`MEETING_ACCESS_DENIED` | 停止该条并提示核对账号/服务器，不泄露其他会议 |
| `EMPTY_FILE`、`FILE_TOO_LARGE` | 单文件为空或超过 500 MB，阻止该文件，保留其他录音 |
| `UNSUPPORTED_MEDIA_TYPE` | 扩展名、规范 MIME 或实际解码不一致，要求重新选择支持格式 |
| `CHUNK_HASH_MISMATCH` | 丢弃该片，重新读取本地片段后重传（含合并前复核发现磁盘分片被篡改） |
| `UPLOAD_INCOMPLETE` | 回到 query，只发送缺失或摘要不一致的片段（含分片文件缺失） |
| `FILE_HASH_REQUIRED` | 整文件 SHA-256 必填，init 或 complete 任一提供，否则不允许跳过整文件校验 |
| `FILE_HASH_MISMATCH` | 不触发转写，保护本地原件并要求重新校验 |
| `IDEMPOTENCY_KEY_CONFLICT` | 幂等键已绑定其他会议、其他录音身份或已中止会话，改用新的幂等键，不静默复用旧会话 |
| `MEETING_ID_MISMATCH` | 请求 `meetingId` 或 `X-Meeting-Id` 与会话归属不一致，停止该条并核对客户端数据 |
| `UPLOAD_IN_PROGRESS` | 另一请求正在合并该会话，稍后重试 complete，不并发重传 |
| `MEETING_QUOTA_EXCEEDED` | 只有主人确认并启用单会议累计策略时才可能出现，按配置提示，不把它当默认规则 |
| `UPLOAD_EXPIRED` | 会话过期返回 410；保留本地原件并新建 `uploadId`，不能复用旧会话 |
| 用户取消且 abort 未确认 | 保留 `aborting`，下次启动继续清理，不能假定配额已释放 |

## 8. 本地文件保护、清理和平台采集范围

- 上传成功且转写状态可追踪后，本地原件保留 7 天，再由清理任务删除。清理只针对已完成且可追踪的数据。
- 建会失败、响应丢失、登录过期、分片失败、未完成和取消未确认的数据继续受保护，不自动清理。用户明确删除前不覆盖原件。
- macOS 首版只请求麦克风权限。Windows 支持麦克风和系统声音，系统声音采集使用 WASAPI loopback，并在设备选择中明确标注。原型不把 macOS 系统声音列为可选项。
- 日志只记录 `localMeetingId`、`meetingId`、`localRecordingId`、`uploadId`、`seq`、摘要前 8 位和 `requestId`。不记录 token、密码或完整音频。

## 9. 当前待主人确认/待开发项

1. 是否启用单会议累计配额，启用时的数值、计算范围和错误码。
2. 服务端建会幂等键已按账号隔离存储（`mt_meeting_idempotency`），**过期时间仍未定义**：当前映射长期保留，绑定会议被删除后同键重试返回 `IDEMPOTENCY_KEY_BOUND_TO_DELETED_MEETING`。是否引入过期时间、跨服务器隔离是否只靠客户端本地维度，仍待确认。
3. 五个分片接口的路由、数据库模型和转写唯一触发已实现；**临时文件清理任务与分片并发上限仍未实现**（过期会话与孤儿分片目前不自动清理）。
4. `contentType` 与扩展名交叉校验已在 `initUpload` 落地；**实际音频解码探测与浏览器 `video/*` MIME 归一化仍由客户端负责**。
5. 桌面端 safeStorage 系统凭据库加密存储（已定口径，不改用原生钥匙串条目）、退出登录时的清理范围和多服务器账号选择。
6. 整文件接口继续作为兼容路径。它已实现单文件 500 MB 校验，但不提供上述五个分片接口的断点语义。
7. **会议归属口径（主人已拍板）**：整文件接口与分片接口统一为**仅会议创建者或主持人可写**，越权返回 `MEETING_ACCESS_DENIED`。实现：`module_meeting/service/meeting_access.py` 的 `assert_meeting_writable` 为唯一口径，`upload_service` 与 `recording_service.upload_recordings_services` 共用；`POST /meeting/{meetingId}/recordings/upload` 与 `POST /meeting/recordings/import`（自建会议，天然满足）均已收紧，鉴权头与响应形状不变。
