"""Phase 25 · Follow System 通知/在线状态（从 follow_system_service 抽出）。"""
from datetime import datetime


from dbmysql.pmodels import NewChatNotification, NewCustomerNotification
from services.token_service import verify_token
from services.websocket_manager import manager


async def impl_is_online(recipient: str  = ""):
    connections = manager.active_connections.get(recipient, [])
    return {"recipient": recipient, "online": len(connections) > 0}


async def impl_verify_token_endpoint(token: str  = ""):
    user = verify_token(token)
    if user:
        return {"success": True, "user": user}
    return {"success": False, "message": "Token无效或已过期"}


async def impl_notify_new_msg(data: NewChatNotification):
    # 客户对业务员消息发表情：单独推 message_reaction，前端只更新目标气泡上的 badge
    if data.reaction is not None:
        await manager.broadcast_to_recipient(data.recipient, {
            "type": "message_reaction",
            "phone": data.phone,
            "msg_id": data.msg_id or "",
            "reaction": data.reaction or "",
            "recipient": data.recipient,
            "time": data.time or "",
        })
        return {"status": "ok", "type": "message_reaction"}
    await manager.broadcast_to_recipient(data.recipient, {
        "type": "new_message",
        "phone": data.phone,
        "role": data.role,
        "chat": data.chat,
        "time": data.time,
        "msg_id": data.msg_id or "",
        "client_id": data.client_id or "",
        "filename": data.filename or "",
        "sender_name": data.sender_name or "",
        "quoted_sender": data.quoted_sender or "",
        "quoted_text": data.quoted_text or "",
    })
    return {"status": "ok"}


async def impl_notify_new_customer(data: NewCustomerNotification):
    now = data.time or datetime.now().isoformat()
    await manager.broadcast_to_recipient(data.recipient, {
        "type": "new_customer",
        "phone": data.phone,
        "recipient": data.recipient,
        "conversation_id": data.conversation_id,
        "time": now,
    })
    return {"status": "ok"}


async def impl_create_alert(
    phone: str  = "",
    recipient: str  = "",
    question: str  = "",
    reason: str  = "",
):
    try:
        from agents_tools.alert_tools import create_ai_alert
        ok = await create_ai_alert(
            phone=phone, recipient=recipient or "",
            question=question or "客户有新消息，请及时跟进",
            reason=reason or "")
        return {"state": "success" if ok else "failed"}
    except Exception as e:
        print(f"[AI提醒] 手动写入失败: {type(e).__name__}: {e}")
        return {"state": "failed", "message": str(e)}
