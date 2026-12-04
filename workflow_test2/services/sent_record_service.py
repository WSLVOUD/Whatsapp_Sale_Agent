"""发送后写聊天记录（Phase 7：从 api/agent_kickoff 迁出）。

Phase 31：本模块是发送落库 Adapter（无 SQL，仅连接生命周期 + Repository 调用），
在架构规则中登记为允许持有连接的服务适配层。
"""
import aiomysql  # noqa: F401  (旧调用点兼容)
from time_utils import business_now


async def _db():
    from dbmysql.repositories.connection_helpers import open_autocommit_connection
    return await open_autocommit_connection()


async def save_sent(chat_id: str, recipient: str, text: str, client_id: str = "",
                    quoted_msgid: str = ""):
    """把发出去的话写进聊天记录（archive + conversations），CRM 才能看到

    client_id：这次发送的稳定身份（outbox action_id / oid）。它会随记录落库、
    并随 WebSocket 推送带给前端，前端据此把同一条消息的多路推送精确合并。
    quoted_msgid：被引用消息的稳定主键，点击引用条时精确跳转（同名文件不再靠猜）。
    """
    now = business_now()
    conv_id = f"{chat_id}+{recipient}"
    # archive.role 用业务员显示名，和人工发的保持一致
    try:
        from wa_send import salesperson_display_name
        role_name = salesperson_display_name(recipient) or recipient
    except Exception:
        role_name = recipient

    conn = await _db()
    try:
        # Phase 21 §9.2：SQL 持久化移到 Repository，服务层只保留编排。
        from dbmysql.repositories.sent_record_repository import record_sent
        await record_sent(conn, chat_id, recipient, text, now, role_name, conv_id,
                          client_id=client_id or "",
                          quoted_msgid=quoted_msgid or "")
        print(f"[切换即发] 已写库 {chat_id}")
    finally:
        conn.close()

    # 推给前端，CRM 实时出气泡（不推的话要手动刷新才看到）
    # Phase 21 §9.2：通知逻辑拆到 services/sent_notification.py，
    # 仍在落库之后调用，失败不影响已写入的记录。
    from services.sent_notification import notify_sent
    await notify_sent(chat_id, recipient, text, role_name, now,
                      client_id=client_id or "",
                      quoted_msgid=quoted_msgid or "")
