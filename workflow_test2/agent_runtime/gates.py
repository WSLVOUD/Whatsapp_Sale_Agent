"""AI 闸门包装（Phase 7：从 executor 拆出，供媒体/编排复用）。"""


async def deny_reason(phone: str, recipient: str) -> str:
    from services.crm_state_service import CrmStateService
    return await CrmStateService().deny_reason(phone, recipient or "")
