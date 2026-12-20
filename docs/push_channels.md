# 推送通道配置（飞书 / 企业微信）

## 企业微信群机器人配置步骤（主人照做）

1. 企业微信目标群 → 群设置 → 群机器人 → 添加机器人，命名如「MeetingAI」。
2. 复制 Webhook 地址（形如 `https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxx`）。
3. 开启「签名校验」并复制签名密钥（可选但建议开启；开启后系统侧必须填同一密钥）。
4. 系统设置页 → 卡片 5「推送通道」→ 打开企微通道开关 → 粘贴 Webhook 与签名密钥 → 保存。
5. 点「测试企微连通」，群内应收到测试消息。敏感值（Webhook key、签名密钥）不要在群里粘贴。

飞书通道沿用既有飞书联动配置（app_id/app_secret/群机器人 webhook），开关在卡片 5 独立控制。

## 能力边界（不静默降级）

- 企微群机器人：仅单向推送（纪要卡片、催办、连通测试）。**不支持企微侧待办状态回写、原生任务创建**；待办状态以站内与飞书任务为准，界面与回执中显式标注 unsupported。
- 飞书：纪要 bundle（云文档+卡片+任务 v2）、待办状态轮询回写（幂等）、逾期催办。

## 试点：数据工程部周会

- 新建/编辑会议时「会议系列」填 `数据工程部周会`（series_key）。
- 同系列下次新建会议自动带出上次会议未完成待办（`GET /meeting/series/pending?seriesKey=数据工程部周会`）。

## 存量库升级步骤

1. 迁移：`cd backend && alembic upgrade head`（首个版本 0001：mt_meeting 加 series_key、建 mt_action_reminder）。
2. 或手动执行 `backend/sql/meeting_ai_init.sql` 第 11 节增量（加列/建表）。
3. 补 sys_config 四键：meeting.push.feishu.enabled（默认 1）、meeting.push.wecom.enabled（默认 0）、meeting.push.wecom.webhook_url、meeting.push.wecom.secret。
4. 补 sys_job 两条：7 飞书待办状态对账（每 10 分钟，调用目标 module_meeting.jobs.sync_feishu_action_status）、8 逾期催办（每日 9:30，module_meeting.jobs.remind_overdue_actions），状态置「正常」。