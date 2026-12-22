"""企微文档导出扩展点（预留接口 + 占位实现）。

默认关闭（meeting.wecom.doc_export_enabled=0），返回 supported=False，
不阻断主流程；后续接入企微文档 API 时替换实现即可。
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_wecom.config import KEY_DOC_EXPORT_ENABLED


class WeComDocExporter:
    """企微文档导出器（占位）。"""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.enabled = str(config.get(KEY_DOC_EXPORT_ENABLED) or '0').strip() == '1'

    async def export_minutes(
        self,
        db: AsyncSession,
        *,
        title: str,
        markdown: str,
        meeting_id: int | None = None,
    ) -> dict[str, Any]:
        """导出纪要为企微文档；未开启时明确返回不支持。"""
        if not self.enabled:
            return {'ok': False, 'supported': False, 'reason': 'doc_export_disabled'}
        # 占位：真实企微文档 API 尚未接入，明确标注 unsupported 而非静默成功
        return {'ok': False, 'supported': False, 'reason': 'doc_export_not_implemented', 'title': title}
