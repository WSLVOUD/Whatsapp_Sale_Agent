"""Phase 25 · 客户星级/公海/对接历史（从 follow_system_service 抽出）。"""

from dbmysql.pmodels import CustomerStarsUpdate
from services.follow_data_access import (
    get_client_by_phone,
    get_highseas_by_phone,
    update_stars_by_phone,
)


async def impl_set_stars(update_data: CustomerStarsUpdate):
    result = await update_stars_by_phone(
        phone=update_data.phone,
        follow_lable=update_data.follow_lable,
        star_rating=update_data.star_rating,
        remarks=update_data.remarks,
        recipient=update_data.recipient)
    if result:
        return {"state": "success", "response": f"已更新客户{update_data.phone}信息"}
    return {"state": "failed", "response": "更新失败，确保传入的phone格式正确"}


async def impl_get_mike(phone_number: str  = ""):
    result = await get_client_by_phone(phone_number=phone_number)
    if result:
        return {"status": "success", "message": "有mike聊天的记录"}
    return {"status": "failed", "message": "无mike聊天的记录"}


async def impl_take_over_customer(
    phone: str  = "",
    recipient: str  = "",
    state: int  = 0,
):
    from services.customer_owner_service import CustomerOwnerService
    r = await CustomerOwnerService().transfer(
        phone=phone, new_recipient=recipient, state=state)
    if not r.get("ok"):
        return {"state": "failed", "message": r.get("error") or "交接失败", "detail": r}
    return {
        "state": "success",
        "message": f"已把客户交给 {recipient}（主业务），AI 当前为暂停，可手动开启",
        "detail": r,
    }


async def impl_get_highseas(
    phone: str  = "",
):
    return await get_highseas_by_phone(phone=phone)


async def impl_contact_history(phone: str  = ""):
    try:
        from services.agent_data_service import AgentDataService
        rows = await AgentDataService().contact_history_rows(phone)
        out = []
        for r in rows:
            out.append({
                "recipient": r["recipient"],
                "time": r["last_t"].isoformat() if r.get("last_t") else None,
                "first_time": r["first_t"].isoformat() if r.get("first_t") else None,
                "count": int(r.get("n") or 0),
                "conversation_id": f"{phone}+{r['recipient']}",
            })
        return out
    except Exception as e:
        print(f"[对接历史] 查询失败: {e}")
        return []


async def impl_process_expireds():
    return {"state": "sucess", "message": "先暂时下线该功能"}
