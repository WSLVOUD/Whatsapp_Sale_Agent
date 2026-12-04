"""发送记录的前端实时通知适配器。

Phase 21 §9.2 C：把 WebSocket 推送从 ``sent_record_service`` 拆出，
只负责「通知前端」，不控制发送结果、不影响落库事务。

语义保持：
* 在数据库写入完成之后调用；
* 推送失败只记录日志，不向上抛（与拆分前一致）；
* 消息体字段与拆分前完全一致。
"""
from __future__ import annotations


async def notify_sent(chat_id: str, recipient: str, text: str,
                      role_name: str, when, client_id: str = "",
                      quoted_msgid: str = "") -> None:
    try:
        from services.websocket_manager import manager
        await manager.broadcast_to_recipient(recipient, {
            "type": "new_message",
            "phone": chat_id,
            "role": role_name,
            "chat": text,
            "time": when.isoformat(),
            "msg_id": "",
            # 发送方稳定身份：让前端能把这条推送与随后的回显/历史拉取精确合并
            "client_id": client_id or "",
            # 被引用消息主键：前端点击引用条按 id 精确跳转
            "quoted_msgid": quoted_msgid or "",
            "sender_name": "",
        })
    except Exception as we:  # noqa: BLE001
        print(f"[实时推送] 失败（忽略）: {we}")
