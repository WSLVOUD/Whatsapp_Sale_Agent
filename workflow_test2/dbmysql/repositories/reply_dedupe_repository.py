"""Phase 31 · reply_dedupe 写入入口（从 service 迁入）。"""
from __future__ import annotations


async def upsert(cur, phone: str, content_hash: str, content: str) -> None:
    await cur.execute(
        "INSERT INTO reply_dedupe "
        "(phone_number, content_hash, content, created_at) "
        "VALUES (%s,%s,%s,NOW()) "
        "ON DUPLICATE KEY UPDATE content_hash=VALUES(content_hash), "
        "content=VALUES(content), created_at=NOW()",
        (phone, content_hash, (content or "")[:1000]))
