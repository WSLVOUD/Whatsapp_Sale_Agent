"""Phase 31 · task_leases 写入入口（从 services.task_lease 迁入）。"""
from __future__ import annotations

from dbmysql.caozuo import get_db_connection
from dbmysql.unit_of_work import UnitOfWork

_ensured = False

_TASK_LEASES_DDL = """
            CREATE TABLE IF NOT EXISTS task_leases (
              name VARCHAR(64) NOT NULL PRIMARY KEY,
              owner VARCHAR(160) NOT NULL,
              expires_at DATETIME(3) NOT NULL,
              KEY idx_task_leases_expires (expires_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """


def _new_uow() -> UnitOfWork:
    """本次事务边界（Phase 34.9）；默认工人在调用时解析模块级连接符号。"""
    return UnitOfWork(get_db_connection)


async def _ensure(conn) -> None:
    """首次使用时建表。

    Phase 34.9：`CREATE TABLE IF NOT EXISTS` 是 DDL，MySQL 会隐式提交，
    因此不需要（也不应该）在 UoW 内再显式 commit 一次。
    """
    global _ensured
    if _ensured:
        return
    async with conn.cursor() as cur:
        await cur.execute(_TASK_LEASES_DDL)
    _ensured = True


async def acquire(name: str, owner: str, ttl_seconds: int, uow_factory=None) -> str:
    async with (uow_factory or _new_uow)() as uow:
        await _ensure(uow.conn)
        async with uow.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO task_leases (name, owner, expires_at)
                VALUES (%s, %s, DATE_ADD(NOW(3), INTERVAL %s SECOND))
                ON DUPLICATE KEY UPDATE
                  owner = IF(expires_at < NOW(3), VALUES(owner), owner),
                  expires_at = IF(expires_at < NOW(3), VALUES(expires_at), expires_at)
                """,
                (name, owner, int(ttl_seconds)))
        # 先提交再回读：与改造前顺序一致（提交后读到的才是最终归属）。
        await uow.commit()
        async with uow.cursor() as cur:
            await cur.execute(
                "SELECT owner FROM task_leases WHERE name=%s", (name,))
            row = await cur.fetchone()
        got = row[0] if isinstance(row, (tuple, list)) else (row or {}).get("owner")
        return owner if got == owner else ""


async def renew(name: str, owner: str, ttl_seconds: int, uow_factory=None) -> bool:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE task_leases SET expires_at="
                "DATE_ADD(NOW(3), INTERVAL %s SECOND) "
                "WHERE name=%s AND owner=%s",
                (int(ttl_seconds), name, owner))
            affected = cur.rowcount
        await uow.commit()
    return affected == 1


async def release(name: str, owner: str, uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "DELETE FROM task_leases WHERE name=%s AND owner=%s",
                (name, owner))
        await uow.commit()
