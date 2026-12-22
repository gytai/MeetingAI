# MeetingAI 桌面客户端真机人工验证清单（v0.2 · M3–M5）

状态：M3 已交付代码与单测，但 Electron 未在无显示环境实际启动，录音 / 加密容器 / 上传链路仅由单测与构建覆盖。
本文档供测试或主人在 Windows / macOS 真机上逐项核对。

## 0. 前置条件

- [ ] 已安装 Node 22.22.2+ 或 24.15.0+，`frontend/desktop` 已执行 `npm install`
- [ ] 后端已按 README 应用 Alembic 迁移到 head（`0005_v02_meeting_owner_backfill`），`alembic current` 确认
- [ ] 后端未开启强制传输层加密（`TRANSPORT_CRYPTO_MODE` 为 `off` 或 `optional`），否则连接测试会按版本不兼容拦截
- [ ] 已有 Web 后台账号，且对目标会议具备 `meeting:meeting:query`、`meeting:meeting:edit`、`meeting:minutes:edit`、
      `meeting:action:list`、`meeting:action:edit`、`meeting:feishu:push` 权限（缺权限时界面应给出「权限不足」提示）
- [ ] macOS：系统设置 → 隐私与安全性 → 麦克风 → 允许 MeetingAI（**首版不请求系统声音权限**）

## 1. 有界面环境实录上传流程（Windows / macOS）

| # | 步骤 | 预期结果 |
| --- | --- | --- |
| 1 | `cd frontend/desktop && npm run dev` | 主窗口启动，显示登录页；托盘出现 MeetingAI 图标 |
| 2 | 填写服务器地址（如 `http://192.168.1.20:8000`），必要时填接口前缀，点「测试连接」 | 显示「连接正常」；地址错误/超时/证书问题分别给出对应错误态 |
| 3 | 输入 Web 后台账号密码登录 | 进入「我的会议」，顶栏显示「已连接」，侧栏显示服务器与账号 |
| 4 | 打开任意会议详情页 | 出现「现场录音」卡片；macOS 只显示麦克风开关并提示「Mac 仅支持麦克风」；Windows 额外显示「系统声音 · Windows / WASAPI loopback」开关 |
| 5 | 点「开始录音」并说话 30 秒 | 计时器走动、状态为「录音中」；系统通知「录音已开始」 |
| 6 | 录音中点窗口关闭按钮 | 弹出「录音正在进行」提示，可选「返回会议」或「关闭到托盘」；录音不中断 |
| 7 | 点「结束并保存」 | 状态变为待上传；系统通知「录音已结束」；首页出现「有 N 段录音等待上传」提示 |
| 8 | 首页点「立即重试」 | 录音按 4MB 分片上传，完成后系统通知「上传完成」，提示消失 |
| 9 | 断网后重新录音并结束，再恢复网络 | 断网期间录音加密保存在本机、提示「等待上传」；恢复网络后自动续传，不重复上传已收分片 |
| 10 | 上传中途手动断网再联网 | 队列进入退避重试；恢复后先 `queryChunks` 再补传缺失分片，不从第 0 片重传 |
| 11 | 登录态过期（服务端使 token 失效）后上传 | 弹出「登录态已过期（401）」，队列暂停；重新登录同一账号后恢复，**本地会议、录音、uploadId 与分片元数据均保留** |
| 12 | 设置页查看「缓存与上传」 | 显示本地占用、保留天数 7 天、受保护条数；「手动清理」只清理已过保留期的已完成副本 |
| 13 | 核对 7 天自动清理 | 上传完成满 7 天后本地加密文件与元数据被清理；未同步/失败文件始终保留 |

## 2. Windows WASAPI loopback 采集助手配置

实现位置：`frontend/desktop/src/main/recording/systemAudio.ts`。

**契约**：助手进程必须以 WASAPI loopback 打开系统声音，并按 **16kHz、单声道、s16le（小端）PCM** 持续写入 **stdout**；
主进程按 100ms 一帧读取并与麦克风 PCM 混合。助手退出后采集器自动释放。

配置入口（Windows）：设置 → 「系统声音采集助手（Windows / WASAPI loopback）」，或直接写 `userData/config.json`：

```json
{
  "systemAudioHelper": {
    "command": "C:/tools/wasapi-loopback.exe",
    "args": ["--rate", "16000", "--channels", "1"],
    "sampleRate": 16000
  }
}
```

未配置 `command` 时使用 **Mock 采集器**（静音帧），仅用于联调，不能作为真机验收结果。

| # | 步骤 | 预期结果 |
| --- | --- | --- |
| 1 | 配置助手后开始录音，播放系统音频 | 录音卡片来源显示「麦克风 + 系统声音」，回放包含系统声音 |
| 2 | 只勾系统声音、不勾麦克风 | 来源显示「系统声音」，录音仅含系统声音 |
| 3 | 麦克风与系统声音同时大声输入 | 混合后采样被裁剪到 int16 边界，无爆音/溢出（`mixPcm16`） |
| 4 | 录音中拔掉 USB 麦克风 | 界面提示设备已断开、音频仍保存在本机；结束录音后重新选择设备可再次录音 |
| 5 | 录音前插入新麦克风 | 设备列表自动刷新；原设备不存在时自动重选第一个可用输入 |
| 6 | 助手进程异常退出或路径填错 | 采集器释放、不崩溃（已监听 child error 与 exit），界面提示助手启动失败/异常退出；已保存的音频不受影响 |

## 3. 已知限制与真机验证前置（M3）

- Electron 未在无显示环境实际启动：录音采集、AES-256-GCM 加密容器、分片上传链路仅由 `vitest` 单测与 `electron-vite build` 覆盖。
- 信封加密未实现：服务端 `transportCryptoMode=required` 或 `requiredPaths` 覆盖本客户端路径时，连接测试按「版本不兼容」拦截，不会静默失败。
- 单文件上限 500MB；同一会议可追加多段，**不设单会议累计上限**。
- Mac 首版仅麦克风，不请求系统声音权限；Windows 系统声音需外部采集助手，未配置时为 Mock。
- 本地原件上传成功后保留 7 天自动清理；失败、未完成、取消未确认的数据不清理。
- 登录凭据形态：使用 Electron `safeStorage`（macOS 密钥材料在 Keychain、Windows 走 DPAPI），密文落在 `userData/credentials.json`，**不是钥匙串凭据条目**；协议字面要求「存 macOS Keychain / Windows Credential Manager 条目」，当前实现与之有差异，是否改用原生钥匙串条目待主人决策（评估见交付说明）。


## 4. M4 会议前台功能验证（纪要 / 发言人 / 行动项 / 提醒 / 推送 / 系列）

| # | 步骤 | 预期结果 |
| --- | --- | --- |
| 1 | 会议详情 → 会议纪要 → 编辑 → 分别点「保存」「另存为新版本」 | 原地保存版本号不变、正文更新；另存后版本号 +1、推送状态回到「待推送」 |
| 2 | 用无 `meeting:minutes:edit` 权限的账号进入纪要页 → 编辑 → 保存 | 编辑按钮置灰或保存时提示「权限不足」，保留编辑态与已输入内容，不丢草稿 |
| 3 | 会议详情 → 实时原文 → 点某条「重命名」→ 改名保存 → 刷新/重启客户端 | 整场同名发言人均已改名且刷新后仍在 |
| 4 | 会议详情 → 行动项 → 勾选完成 | `mt_action_item.status` 变为 `2`；对同一状态重复选择不发起第二次 PUT；下拉逐档改 0/1/2/3 均落库且不覆盖标题/负责人/截止日期 |
| 5 | 行动项勾选失败（断网或无权限） | 出现错误提示，勾选框回到服务端状态（不回滚失败） |
| 6 | 待办提醒页与主进程调度对照 | 逾期 / 今天到期 / 未到期分组与通知口径一致；**本地 00:00–08:00 时段额外验证一次**（日期按本地时区计算） |
| 7 | 造一条逾期待办，等待 2 个以上 60 秒轮询周期 | 只收到 1 次系统通知；重启客户端后同日不再重复提醒 |
| 8 | 联网同步一次 → 断网 → 等待轮询 | 仍按本地缓存触发提醒；恢复网络后 `lastError` 清空、`syncedAt` 更新 |
| 9 | 登出后等待轮询 | 不再发送系统通知，提醒缓存被清空；换账号登录不出现上一账号的提醒 |
| 10 | 新建会议时填写「计划开始时间」并保存；或详情页「编辑会议」补填 | 会议列表/详情显示计划开始时间；距开始 ≤10 分钟且状态未开始时收到「将在 10 分钟内开始」通知，当天只提醒一次 |
| 11 | 开启飞书与企微通道 → 纪要页点「推送纪要」 | 飞书显示「已推送 · 时间」与云文档链接，企微显示「已推送 · 时间」；刷新页面或重启客户端后状态不回退 |
| 12 | 断开飞书配置制造失败 → 再点推送 | 飞书显示「推送失败，可重试」且刷新后仍可见；企微状态不受影响 |
| 13 | 关闭企微通道开关后进入纪要页 | 企微显示「通道未开启」，不显示「尚未推送」；能力边界两条说明固定展示 |
| 14 | 同一 `seriesKey` 建两场会议，第一场留未完成待办 → 打开第二场详情 | 「上期未完成待办」展示第一场的待办（标题/负责人/截止日期/状态），不包含第二场自己的待办 |
| 15 | Windows：助手路径填错后开始录音 | 不崩溃，界面提示助手启动失败；已保存音频不受影响 |

## 5. 安装包安装、首次启动、权限引导与升级替换（M5）

打包配置：`frontend/desktop/electron-builder.yml`；脚本：`npm run build:mac` / `npm run build:win` / `npm run build:dir`。
内部安装不做公证：macOS 由 `scripts/after-pack.mjs` 做 **ad-hoc 签名**，Windows 不签名。

| # | 步骤 | 预期结果 |
| --- | --- | --- |
| 1 | macOS：`npm run build:mac`，产物 `frontend/desktop/release/MeetingAI-<版本>-arm64.dmg` 与 `MeetingAI-<版本>.dmg`（x64） | dmg 生成；`codesign -dv` 显示 ad-hoc（Signature=adhoc） |
| 2 | Windows（**必须在 Windows 真机执行**，macOS 无 wine 无法产出）：`npm run build:win`，产物 `frontend/desktop/release/MeetingAI Setup <版本>.exe` | NSIS 安装包生成 |
| 2b | 打包机网络受限时的可行做法 | 设置 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`（本机验证过：默认 GitHub 下载 600s 超时，镜像 11s 完成 115MB） |
| 3 | macOS 安装：打开 dmg，拖 MeetingAI 到 Applications | 应用出现在启动台 |
| 4 | macOS 首次启动被 Gatekeeper 拦截 | 系统设置 → 隐私与安全性 → 「仍要打开」；命令行可用 `xattr -dr com.apple.quarantine /Applications/MeetingAI.app` |
| 5 | Windows 安装：双击 exe，SmartScreen 提示时选「更多信息 → 仍要运行」 | 可选安装目录、默认创建桌面与开始菜单快捷方式 |
| 6 | 首次启动 | 弹出「首次启动权限引导」：macOS 说明麦克风权限且声明不请求系统声音；Windows 说明麦克风与系统声音采集助手 |
| 7 | 点「我知道了」后再次启动 | 不再重复弹出引导 |
| 8 | 关于页 | 版本号与安装包版本一致（`package.json` 的 `version`） |
| 9 | 升级替换：用新版本安装包覆盖安装 | 旧版本被替换；`userData` 下的设置、登录凭据、本地录音与队列保留 |
| 10 | 卸载（Windows 控制面板 / macOS 删除应用） | 卸载不删除用户数据（`deleteAppDataOnUninstall: false`），重新安装后可继续同步未完成录音 |
| 11 | 检查安装包内容 | 只含 `out/` 运行产物与 `package.json`；不含测试、源码、构建中间产物、服务器地址或任何账号/凭据 |

## 6. 验证命令（提交前已执行）

```sh
cd backend
.venv/bin/python -m pytest tests/module_upload tests/test_meeting_recordings.py tests/test_meeting_access.py tests/test_meeting_m4.py -q
.venv/bin/python -m alembic heads            # 期望 0006_v02_planned_start_and_wecom_push
.venv/bin/python -m alembic upgrade head --sql
```

```sh
cd frontend/desktop
npx vitest run                                   # 单测
npx tsc --noEmit -p tsconfig.node.json           # 主进程/共享模块类型
npx vue-tsc --noEmit -p tsconfig.web.json        # 渲染进程类型
npx electron-vite build                          # 构建
npx electron-builder --dir                       # 本机打包可行性验证（macOS 目录产物）

cd ../../backend
.venv/bin/python -m pytest tests/module_upload tests/test_meeting_recordings.py -q
```
