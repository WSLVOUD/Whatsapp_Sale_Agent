"""Phase 25 · dbchat 历史查询路由（chat_meta/all_chat/search_chat）。"""
from datetime import timedelta, timezone

from fastapi import APIRouter

from common_func.client_data import canonical_recipient, pull_chat_history

BUSINESS_TIMEZONE = timezone(timedelta(hours=8))

db_history_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_history_router.get("/chat_meta")
async def get_chat_meta(conversation_id: str):
    """只返回后补的元数据：文件名 + 引用内容。"""
    try:
        if not conversation_id:
            return {"status": "failed", "message": "conversation_id 不能为空"}
        from repositories.messaging.message_archive_repository import MessageArchiveRepository
        rows = await MessageArchiveRepository().get_chat_meta_rows(conversation_id)
        return {"status": "success", "data": [
            {
                "id": str(r["id"]),
                "msg_id": r.get("msgid") or "",
                "time_sec": int(
                    r["message_time"].replace(tzinfo=BUSINESS_TIMEZONE).timestamp()
                ) if r.get("message_time") else 0,
                "chat_preview": (r.get("chat") or "")[:40],
                "filename": r.get("filename") or "",
                "quoted_sender": r.get("quoted_sender") or "",
                "quoted_text": r.get("quoted_text") or "",
            } for r in rows
        ]}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@db_history_router.get("/all_chat")
async def get_all_history(conversation_id: str):
    """获取指定会话的所有聊天记录。"""
    try:
        if not conversation_id:
            return {"status": "failed", "message": "conversation_id 不能为空"}
        results = await pull_chat_history(conversation_id=conversation_id)
        messages = []
        for row in results:
            messages.append({
                "id": str(row["id"]),
                "msg_id": row["msgid"],
                # 发送方稳定身份：与 messages_since 一致，前端缓存/对账靠它合并
                "client_id": row.get("client_id") or "",
                "phone_number": row["phone_number"],
                "chat": row["chat"],
                "role": row["role"],
                "time": row["time"].isoformat() if row["time"] else None,
                "recipient": row["recipient"],
                "filename": row.get("filename") or "",
                "sender_name": row.get("sender_name") or "",
                "quoted_sender": row.get("quoted_sender") or "",
                "quoted_text": row.get("quoted_text") or "",
                "quoted_msgid": row.get("quoted_msgid") or "",
                "revoked": bool(row.get("revoked") or 0),
                "reaction": row.get("reaction") or "",
            })
        return {"status": "success", "conversation_id": conversation_id,
                "messages": messages, "total": len(messages)}
    except Exception as e:
        return {"status": "error", "message": f"获取历史记录失败: {str(e)}"}


@db_history_router.get("/search_chat_all")
async def search_chat_all(recipient: str, q: str = "",
                          limit: int = 200, days: int = 0):
    """当前业务账号名下所有客户的聊天记录搜索（全局搜索）。"""
    try:
        recipient = canonical_recipient(recipient)
        if not recipient:
            return {"status": "failed", "message": "recipient 不能为空"}
        keyword = (q or "").strip()
        if not keyword:
            return {"status": "failed", "message": "关键词不能为空"}
        try:
            limit = max(1, min(int(limit), 500))
        except Exception:
            limit = 200
        try:
            days = int(days)
        except Exception:
            days = 0
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        total, rows = await MessageHistoryRepository().search_archive_global(
            recipient, keyword, limit, days)
        out = []
        for row in rows:
            role = (row.get("role") or "")
            label = "客户" if role == "user" else "AI" if role == "ai" else (role or "业务员")
            out.append({
                "id": row.get("id"),
                "msg_id": row.get("msgid") or "",
                "phone_number": row.get("phone_number") or "",
                "pushname": row.get("pushname") or "",
                "role": role,
                "role_label": label,
                "chat": row.get("chat") or "",
                "time": row["message_time"].isoformat() if row.get("message_time") else None,
                "sender_name": row.get("sender_name") or "",
                "filename": row.get("filename") or "",
            })
        return {"status": "success", "recipient": recipient, "keyword": keyword,
                "total": total, "returned": len(out), "messages": out}
    except Exception as e:
        return {"status": "error", "message": f"全局搜索失败: {str(e)}"}


@db_history_router.get("/search_chat")
async def search_chat(userID: str, recipient: str, q: str = "",
                      limit: int = 200, days: int = 0):
    """按关键词搜索某个客户的聊天记录。"""
    try:
        if not userID:
            return {"status": "failed", "message": "userID 不能为空"}
        recipient = canonical_recipient(recipient)
        if not recipient:
            return {"status": "failed", "message": "recipient 不能为空"}
        keyword = (q or "").strip()
        if not keyword:
            return {"status": "failed", "message": "关键词不能为空"}
        try:
            limit = int(limit)
        except Exception:
            limit = 200
        limit = max(1, min(limit, 1000))
        try:
            days = int(days)
        except Exception:
            days = 0
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        total, rows = await MessageHistoryRepository().search_archive(
            userID, recipient, keyword, limit, days)
        out = []
        for row in rows:
            role = (row.get("role") or "")
            label = "客户" if role == "user" else "AI" if role == "ai" else (role or "业务员")
            out.append({
                "id": row.get("id"),
                "role": role,
                "role_label": label,
                "chat": row.get("chat") or "",
                "time": row["message_time"].isoformat() if row.get("message_time") else None,
                "sender_name": row.get("sender_name") or "",
                "filename": row.get("filename") or "",
            })
        return {"status": "success", "userID": userID, "keyword": keyword,
                "total": total, "returned": len(out), "messages": out}
    except Exception as e:
        return {"status": "error", "message": f"搜索失败: {str(e)}"}
