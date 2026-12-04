"""Phase 35 · 撤回消息落库。

前端撤回成功只改了 IndexedDB；刷新后从 archive 重新拉取时又恢复原消息。
这里把「撤回」持久化到 chat_history_archive.revoked，刷新后仍显示撤回状态。
"""
from __future__ import annotations


async def mark_revoked(conn, msg_id: str, recipient: str = "") -> int:
    """按 Provider msgid 标记归档消息为已撤回，返回影响行数。

    只匹配非空 msgid；recipient 非空时限定业务账号，避免同 msgid 跨账号误标。
    """
    mid = (msg_id or "").strip()
    if not mid:
        return 0
    sql = ("UPDATE chat_history_archive SET revoked=1 "
           "WHERE msgid=%s AND revoked=0")
    params = [mid]
    if (recipient or "").strip():
        sql += " AND recipient=%s"
        params.append(recipient.strip())
    async with conn.cursor() as cur:
        await cur.execute(sql, tuple(params))
        return int(cur.rowcount or 0)
