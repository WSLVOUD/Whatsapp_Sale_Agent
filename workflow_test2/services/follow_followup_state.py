"""Phase 25 · 跟进状态/置顶接口（从 follow_system_service 抽出）。"""

from services.follow_data_access import (
    get_agent_mode,
    get_followup_flags,
    get_pinned,
    set_agent_mode,
    set_followup_state,
    set_pinned,
    set_profile_confirmed,
)


async def impl_read_followup_state(
    phone: str  = "",
    recipient: str  = "",
):
    flags = await get_followup_flags(phone=phone, recipient=recipient or None)
    return {
        "state": "success",
        "phone": phone,
        "profile_confirmed": flags["profile_confirmed"],
        "followup_state": flags["followup_state"],
        "agent_mode": await get_agent_mode(phone=phone, recipient=recipient or None),
    }


async def impl_confirm_profile(
    phone: str  = "",
    confirmed: int  = 1,
):
    ok = await set_profile_confirmed(phone=phone, confirmed=confirmed)
    if not ok:
        return {"state": "failed", "response": "写入失败，请检查 phone"}
    if confirmed == 0:
        await set_followup_state(phone=phone, enabled=0)
        try:
            await set_agent_mode(phone=phone, mode="turing")
        except Exception as _me:
            print(f"[画像] 退回 turing 失败（忽略）: {_me}")
    flags = await get_followup_flags(phone=phone)
    return {
        "state": "success",
        "phone": phone,
        "profile_confirmed": flags["profile_confirmed"],
        "followup_state": flags["followup_state"],
        "response": "已确认画像" if confirmed else "已取消确认（跟踪反馈 AI 已关闭）",
    }


async def impl_read_pin(
    phone: str  = "",
    recipient: str  = "",
):
    return {"state": "success", "phone": phone,
            "pinned": await get_pinned(phone, recipient or None)}


async def impl_write_pin(
    phone: str  = "",
    pinned: int  = "",
    recipient: str  = "",
):
    ok = await set_pinned(phone=phone, pinned=pinned, recipient=recipient or None)
    if not ok:
        return {"state": "failed", "response": "写入失败，请检查 phone"}
    return {
        "state": "success", "phone": phone, "pinned": 1 if pinned else 0,
        "response": "已置顶" if pinned else "已取消置顶",
    }
