"""AI 闸门（Phase 7：指标迁到 services/gate_metrics，deny_reason 保留）。"""

from services.gate_metrics import REASONS, record, snapshot, reset  # noqa: F401


async def deny_reason(phone: str, recipient: str) -> str:
    """生成前 / 返回前的统一闸门。空串表示放行。"""
    from services.crm_state_service import CrmStateService
    return await CrmStateService().deny_reason(phone, recipient or "")
