"""Phase 31 · IFP 视频日志与聊天记录写入入口（从 service 迁入）。"""
from __future__ import annotations


async def mark_sent(cur, phone: str) -> None:
    """把这一轮的发送时间推进到当前时间。

    旧实现是 INSERT IGNORE：客户以前收过视频时主键冲突，sent_at 永远停留在
    上一轮，`already_sent()` 按「视频时间 >= 本次开场白时间」判断就会一直放行，
    于是每轮对话都会重发视频。这里必须 upsert 更新时间。
    """
    await cur.execute(
        "INSERT INTO ifp_video_log (phone_number, sent_at) VALUES (%s, NOW()) "
        "ON DUPLICATE KEY UPDATE sent_at=NOW()", (phone,))


async def claim_send(cur, phone: str, greeting_time) -> bool:
    """原子预占「这一轮视频发送权」。

    返回 True 表示本次调用抢到了发送权；False 表示这一轮已经发过/正在发。
    用一条 upsert 完成 check-and-set，避免 n8n 触发和 IFP Agent 兜底触发
    在 check 与 mark 之间同时通过去重（旧实现的 TOCTOU 竞态）。
    """
    await cur.execute(
        "INSERT INTO ifp_video_log (phone_number, sent_at) VALUES (%s, NOW()) "
        "ON DUPLICATE KEY UPDATE sent_at = IF(sent_at >= %s, sent_at, NOW())",
        (phone, greeting_time))
    return int(cur.rowcount or 0) in (1, 2)


async def release_claim(cur, phone: str, greeting_time) -> None:
    """发送明确失败时释放预占，让本轮还能重试。"""
    from datetime import timedelta
    await cur.execute(
        "UPDATE ifp_video_log SET sent_at=%s WHERE phone_number=%s",
        (greeting_time - timedelta(seconds=1), phone))


async def insert_conversation_video(cur, phone: str, url: str, recipient: str) -> None:
    await cur.execute(
        "INSERT INTO conversations (phone_number, chat, time, role, recipient) "
        "VALUES (%s, %s, DATE_SUB(NOW(), INTERVAL 1 SECOND), 'ai', %s)",
        (phone, "ai: " + url, recipient))


async def insert_archive_video(cur, conv_id: str, phone: str, recipient: str,
                               url: str) -> None:
    await cur.execute(
        "INSERT INTO chat_history_archive "
        "(conversation_id, phone_number, recipient, chat, role, message_time) "
        "VALUES (%s, %s, %s, %s, 'Sam', DATE_SUB(NOW(), INTERVAL 1 SECOND))",
        (conv_id, phone, recipient, url))


async def insert_conversation_text(cur, phone: str, chat: str, recipient: str) -> None:
    await cur.execute(
        "INSERT INTO conversations (phone_number, chat, time, role, recipient) "
        "VALUES (%s, %s, NOW(), 'ai', %s)", (phone, chat, recipient))


async def insert_archive_text(cur, conv_id: str, phone: str, recipient: str,
                              chat: str) -> None:
    await cur.execute(
        "INSERT INTO chat_history_archive "
        "(conversation_id, phone_number, recipient, chat, role, message_time) "
        "VALUES (%s, %s, %s, %s, 'Sam', NOW())",
        (conv_id, phone, recipient, chat))
