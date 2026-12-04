"""Phase 30：会话流程端口（回复防抖/合并/跟进计划）。"""
from __future__ import annotations


class FlowPort:
    async def claim_slot(self, *a, **k):
        from services.reply_debounce import claim_slot
        return await claim_slot(*a, **k)

    async def latest_user_text(self, *a, **k):
        from services.burst_guard import latest_user_text
        return await latest_user_text(*a, **k)

    async def superseded(self, *a, **k):
        from services.burst_guard import superseded
        return await superseded(*a, **k)

    async def is_duplicate(self, *a, **k):
        from services.reply_dedupe import is_duplicate
        return await is_duplicate(*a, **k)

    async def current_plan_type(self, *a, **k):
        from services.followup_plan_service import current_plan_type
        return await current_plan_type(*a, **k)

    async def set_current_plan_type_if_missing(self, *a, **k):
        from services.followup_plan_service import set_current_plan_type_if_missing
        return await set_current_plan_type_if_missing(*a, **k)

    async def pending_plan_hint(self, *a, **k):
        from services.followup_plan_service import pending_plan_hint
        return await pending_plan_hint(*a, **k)

    async def decide_and_save(self, *a, **k):
        from services.followup_plan_service import decide_and_save
        return await decide_and_save(*a, **k)

    async def supersede_plan(self, *a, **k):
        from services.followup_plan_service import supersede_plan
        return await supersede_plan(*a, **k)

    async def clear_next(self, *a, **k):
        from services.followup_plan_service import clear_next
        return await clear_next(*a, **k)

    async def set_next(self, *a, **k):
        from services.followup_plan_service import set_next
        return await set_next(*a, **k)

    async def save_steps(self, *a, **k):
        from services.followup_plan_service import save_steps
        return await save_steps(*a, **k)

    def ifp_video_text(self) -> str:
        from services.ifp_video_service import IFP_VIDEO_TEXT
        return IFP_VIDEO_TEXT
