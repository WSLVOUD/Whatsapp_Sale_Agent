"""Phase 25 · dbchat 统计类路由（从 dbchat 拆出）。"""
from fastapi import APIRouter

from common_func.client_data import canonical_recipient

db_stats_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_stats_router.get("/customer_msg_count")
async def customer_msg_count(phone: str = "", recipient: str = ""):
    """统计该会话里客户发过多少条消息。

    失败时返回 count = -1（不是 0），调用方按“无法判断”处理。
    """
    phone = (phone or "").strip()
    if not phone:
        return {"count": -1, "error": "no_phone"}
    rec = canonical_recipient(recipient or "")
    try:
        from repositories.messaging.message_repository import MessageRepository
        count = await MessageRepository().count_user_messages(phone, rec)
        return {"count": count, "phone": phone, "recipient": rec}
    except Exception as e:
        print(f"[归属] 统计客户消息失败（不推断）: {type(e).__name__}: {e}")
        return {"count": -1, "error": f"{type(e).__name__}: {e}"}
