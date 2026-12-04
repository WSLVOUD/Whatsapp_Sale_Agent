"""Phase 29：成交流程端口。Executor 不直接依赖 post_deal_service。"""
from __future__ import annotations


class PostDealPort:
    async def get_stage(self, phone: str) -> int:
        from services.post_deal_service import get_stage
        return await get_stage(phone)

    async def set_stage(self, phone: str, stage: int) -> None:
        from services.post_deal_service import set_stage
        await set_stage(phone, int(stage))
