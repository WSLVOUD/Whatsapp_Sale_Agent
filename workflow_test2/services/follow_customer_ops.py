"""Phase 25 · 客户列表/归属/人工接管（从 follow_system_service 抽出）。"""

from services.follow_data_access import (
    get_customer_by_sales,
    set_ai_state,
    set_takeover,
    update_pushname_by_phone,
)


async def impl_get_customer(
    recipient: str  = "",
    state: int  = "",
):
    return await get_customer_by_sales(recipient=recipient, state=state)


async def impl_update_pushname(
    phone: str  = "",
    pushname: str  = "",
):
    result = await update_pushname_by_phone(phone=phone, pushname=pushname)
    if result:
        return {"state": "success", "response": f"已更新客户{phone}姓名为{pushname}"}
    return {"state": "failed", "response": "更新失败，确保传入的phone格式正确"}


async def impl_read_owner(phone: str  = ""):
    try:
        from services.customer_owner_service import CustomerOwnerService
        _svc = CustomerOwnerService()
        owners = await _svc.list_owners(phone)
        takeovers = await _svc.takeover_map(phone)
        return {
            "state": "success",
            "phone": phone,
            "recipient": owners[0] if len(owners) == 1 else "",
            "recipients": owners,
            "takeover": takeovers.get(owners[0]) if len(owners) == 1 else None,
            "takeovers": takeovers,
        }
    except Exception as e:
        return {"state": "failed", "message": f"{type(e).__name__}: {e}"[:200]}


async def mark_human_sent(phone: str, recipient: str) -> bool:
    if not phone or not recipient:
        return False
    try:
        await set_ai_state(phone=phone, enabled=0, recipient=recipient)
        await set_takeover(phone, recipient, by=recipient, reason="human_message")
        return True
    except Exception as e:
        print(f"[人工发送] 接管标记失败（忽略）: {type(e).__name__}: {e}")
        return False
