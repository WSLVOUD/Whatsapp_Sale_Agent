"""Phase 25 · AI 接入开关（从 follow_system_service 抽出）。"""

from services.follow_data_access import (
    clear_takeover,
    get_agent_mode,
    get_ai_state,
    set_ai_state,
)
from services.kickoff_service import kickoff_async
from services.thanks_service import maybe_send_deal_thanks


async def impl_read_ai_state(
    phone: str  = "",
    recipient: str  = "",
):
    state = await get_ai_state(phone=phone, recipient=recipient or None)
    return {
        "state": "success",
        "phone": phone,
        "ai_state": state,
        "ai_on": bool(state),
    }


async def impl_write_ai_state(
    phone: str  = "",
    enabled: int  = "",
    recipient: str  = "",
):
    if enabled not in (0, 1):
        return {"state": "failed", "response": "enabled 只能是 1 或 0"}
    ok = await set_ai_state(phone=phone, enabled=enabled, recipient=recipient or None)
    if ok and enabled == 1 and recipient:
        await clear_takeover(phone, recipient)
    if not ok:
        return {"state": "failed", "response": "更新失败，请检查 phone 是否正确"}

    msg = "已恢复AI自动回复" if enabled == 1 else "已暂停AI自动回复"
    thanks = None
    if enabled == 1 and recipient:
        try:
            if await get_agent_mode(phone, recipient) == "post_deal":
                thanks = await maybe_send_deal_thanks(
                    phone=phone, recipient=recipient)
                if thanks and thanks.get("sent"):
                    msg += "，成交感谢信已发给客户"
        except Exception as _te:
            print(f"[感谢信] 开启AI时发送失败（忽略）: {_te}")

    if enabled == 1:
        resumed_steps = 0
        if recipient and await get_agent_mode(phone, recipient) in ("followup", "activation"):
            from services.followup_plan_service import resume_paused_steps
            resumed_steps = await resume_paused_steps(phone, recipient)
        if resumed_steps:
            msg += f"，已恢复原跟进计划（{resumed_steps} 个待发送步骤）"
        elif thanks and thanks.get("sent"):
            pass
        else:
            kickoff_async(phone, reason="ai_on", recipient=recipient)
            msg += "，AI 正在根据聊天上下文发第一条"
    else:
        from services.followup_plan_service import clear_next, pause_pending_steps
        await clear_next(phone, "AI 已暂停", recipient=recipient or None)
        await pause_pending_steps(phone, recipient=recipient or "")

    return {"state": "success", "phone": phone, "ai_state": enabled, "response": msg}
