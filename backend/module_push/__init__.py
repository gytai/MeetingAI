"""统一推送通道抽象包。

- `PushChannel`：推卡片/文本、建任务、更新状态、测连通的统一接口；
- `FeishuChannel`：包装现有 `module_feishu.feishu_service.FeishuService` 能力；
- `WeComChannel`：企业微信群机器人 Webhook（含 secret 签名），mock 模式返回稳定假结果；
- `get_enabled_channels`：按 sys_config 开关（meeting.push.feishu.enabled / meeting.push.wecom.enabled）
  返回已启用通道，纪要推送、待办提醒/催办一律经由此抽象。
"""

from module_push.channel import PushChannel, get_enabled_channels, load_push_settings
from module_push.feishu_channel import FeishuChannel
from module_push.wecom_channel import WeComChannel

__all__ = ['PushChannel', 'FeishuChannel', 'WeComChannel', 'get_enabled_channels', 'load_push_settings']