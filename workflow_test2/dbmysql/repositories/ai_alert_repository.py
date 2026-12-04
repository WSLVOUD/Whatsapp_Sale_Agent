"""Phase 31 · ai_alert 写入入口（从 agents_tools.alert_tools 迁入）。"""
from __future__ import annotations


async def find_unresolved(cur, phone: str, recipient: str, question: str):
    await cur.execute(
        "SELECT id, message_id FROM ai_alert "
        "WHERE phone_number = %s AND recipient = %s "
        "AND resolved = 0 AND question = %s LIMIT 1",
        (phone, recipient, question))
    return await cur.fetchone()


async def set_message_id(cur, alert_id, message_id: str, message_time) -> None:
    await cur.execute(
        "UPDATE ai_alert SET message_id=%s, message_time=%s WHERE id=%s",
        (message_id, message_time, alert_id))


async def insert_alert(cur, phone: str, recipient, pushname, question: str,
                       summary: str, message_id, message_time) -> None:
    await cur.execute(
        """
        INSERT INTO ai_alert
            (phone_number, recipient, pushname, question, summary, resolved,
             message_id, message_time)
        VALUES (%s, %s, %s, %s, %s, 0, %s, %s)
        """,
        (phone, recipient, pushname, question, summary, message_id, message_time))


async def resolve_by_id(cur, alert_id: int) -> None:
    await cur.execute(
        "UPDATE ai_alert SET resolved = 1, resolved_at = NOW() WHERE id = %s",
        (int(alert_id),))


async def resolve_by_question(cur, phone: str, question: str) -> None:
    await cur.execute(
        "UPDATE ai_alert SET resolved = 1, resolved_at = NOW() "
        "WHERE phone_number = %s AND question = %s AND resolved = 0",
        (phone, question))


async def resolve_all_by_recipient(cur, recipient: str) -> int:
    """一键清除：只清当前业务员名下的未处理提醒。"""
    await cur.execute(
        "UPDATE ai_alert SET resolved = 1, resolved_at = NOW() "
        "WHERE recipient = %s AND resolved = 0",
        (recipient,))
    return int(getattr(cur, "rowcount", 0) or 0)
