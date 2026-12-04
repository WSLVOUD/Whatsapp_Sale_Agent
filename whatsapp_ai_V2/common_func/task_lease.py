"""Phase 27 · 6001 跨主机任务租约（MySQL task_leases 表）。"""
from __future__ import annotations

import os
import socket

_ensured = False


def _owner(name: str) -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{name}"


async def _ensure(conn) -> None:
    global _ensured
    if _ensured:
        return
    async with conn.cursor() as cur:
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS task_leases (
              name VARCHAR(64) NOT NULL PRIMARY KEY,
              owner VARCHAR(160) NOT NULL,
              expires_at DATETIME(3) NOT NULL,
              KEY idx_task_leases_expires (expires_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
    await conn.commit()
    _ensured = True


async def acquire(name: str, ttl_seconds: int = 300, owner: str = "") -> str:
    from common_func.db_infra import get_db_connection
    owner = owner or _owner(name)
    try:
        async with get_db_connection() as conn:
            await _ensure(conn)
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO task_leases (name, owner, expires_at)
                    VALUES (%s, %s, DATE_ADD(NOW(3), INTERVAL %s SECOND))
                    ON DUPLICATE KEY UPDATE
                      owner = IF(expires_at < NOW(3), VALUES(owner), owner),
                      expires_at = IF(expires_at < NOW(3), VALUES(expires_at), expires_at)
                    """,
                    (name, owner, int(ttl_seconds)))
                await conn.commit()
                await cur.execute(
                    "SELECT owner FROM task_leases WHERE name=%s", (name,))
                row = await cur.fetchone()
                got = row[0] if isinstance(row, (tuple, list)) else (row or {}).get("owner")
                return owner if got == owner else ""
    except Exception as e:
        print(f"[task-lease] acquire failed {name}: {type(e).__name__}: {e}")
        return ""


async def renew(name: str, owner: str, ttl_seconds: int = 300) -> bool:
    from common_func.db_infra import get_db_connection
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE task_leases SET expires_at="
                    "DATE_ADD(NOW(3), INTERVAL %s SECOND) "
                    "WHERE name=%s AND owner=%s",
                    (int(ttl_seconds), name, owner))
                await conn.commit()
                return cur.rowcount == 1
    except Exception:
        return False


async def release(name: str, owner: str) -> None:
    from common_func.db_infra import get_db_connection
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM task_leases WHERE name=%s AND owner=%s",
                    (name, owner))
                await conn.commit()
    except Exception:
        pass
