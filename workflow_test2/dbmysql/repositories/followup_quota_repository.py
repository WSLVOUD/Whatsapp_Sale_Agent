"""Phase 31 · followup_send_log 写入入口（从 service 迁入）。

接收调用方 cursor，不自行连接/提交。
"""
from __future__ import annotations


async def insert_part(cur, phone: str, recipient: str, task_id: str,
                      part_index: int, source: str) -> None:
    await cur.execute(
        "INSERT IGNORE INTO followup_send_log "
        "(phone_number, recipient, task_id, part_index, "
        " send_source, status) VALUES (%s,%s,%s,%s,%s,'reserved')",
        (phone, recipient, task_id, int(part_index), source))


async def mark_result(cur, task_id: str, part_index: int, status: str,
                      provider_msg_id: str = "", outbox_id=None) -> None:
    await cur.execute(
        "UPDATE followup_send_log SET status=%s, "
        "provider_msg_id=COALESCE(%s, provider_msg_id), "
        "outbox_id=COALESCE(%s, outbox_id), "
        "sent_at=IF(%s='success' AND sent_at IS NULL, NOW(3), sent_at) "
        "WHERE task_id=%s AND part_index=%s",
        (status, provider_msg_id or None, outbox_id,
         status, task_id, int(part_index)))
