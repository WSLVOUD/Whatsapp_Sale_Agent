"""Phase 31 · 出站媒体记录写入入口（从 agents_tools.media_record 迁入）。"""
from __future__ import annotations


async def fill_archive_filename(cur, filename: str, phone: str,
                                recipient: str, url: str) -> int:
    await cur.execute(
        "UPDATE chat_history_archive SET filename=%s "
        "WHERE phone_number=%s AND recipient=%s "
        "  AND (filename IS NULL OR filename='') AND chat=%s",
        (filename, phone, recipient, url))
    return int(cur.rowcount or 0)


async def fill_conversation_filename(cur, filename: str, phone: str,
                                     recipient: str, url: str) -> int:
    await cur.execute(
        "UPDATE conversations SET filename=%s "
        "WHERE phone_number=%s AND recipient=%s "
        "  AND (filename IS NULL OR filename='') "
        "  AND (chat=%s OR chat LIKE CONCAT('%%', %s))",
        (filename, phone, recipient, url, url))
    return int(cur.rowcount or 0)


async def insert_conversation_media(cur, phone: str, url: str,
                                    recipient: str, name: str) -> None:
    await cur.execute(
        "INSERT INTO conversations "
        "(phone_number, chat, time, role, recipient, filename) "
        "VALUES (%s, %s, NOW(), 'ai', %s, %s)", (phone, url, recipient, name))


async def insert_archive_media(cur, conv_id: str, phone: str, recipient: str,
                               url: str, name: str, client_id: str = "") -> None:
    await cur.execute(
        "INSERT INTO chat_history_archive "
        "(conversation_id, phone_number, recipient, chat, role, message_time, "
        " filename, client_id) "
        "VALUES (%s, %s, %s, %s, 'ai', NOW(), %s, %s)",
        (conv_id, phone, recipient, url, name, client_id or None))


async def fill_archive_client_id(cur, client_id: str, phone: str,
                                 recipient: str, url: str) -> int:
    """给已存在的媒体行补上发送方稳定身份（回显先行落库时用）。"""
    if not client_id:
        return 0
    await cur.execute(
        "UPDATE chat_history_archive SET client_id=%s "
        "WHERE phone_number=%s AND recipient=%s AND chat=%s "
        "  AND (client_id IS NULL OR client_id='')",
        (client_id, phone, recipient, url))
    return int(cur.rowcount or 0)
