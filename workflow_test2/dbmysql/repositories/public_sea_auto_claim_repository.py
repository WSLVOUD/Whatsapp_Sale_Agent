"""公海自动捞起的数据访问（Phase 36）。只读，不做业务判断。

- `pick_candidates`：按公海列表顺序（`return_time DESC`）取客户，只排除群聊/新闻号；
- `count_public_sea`：公海剩余单聊客户数；
- `cooldown_remaining_seconds`：读 `task_leases` 里的 24h 冷却租约。
"""
import aiomysql

from dbmysql.connection import get_db_connection


def _cm():
    """运行时解析连接，保留测试替换能力。"""
    return get_db_connection()


async def pick_candidates(limit: int) -> list[dict]:
    async with _cm() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT phone_number, pushname FROM customers "
                "WHERE state_follow = 4 "
                "AND phone_number NOT LIKE %s AND phone_number NOT LIKE %s "
                "ORDER BY return_time DESC, id DESC LIMIT %s",
                ("%@g.us", "%@newsletter", int(limit)))
            rows = list(await cur.fetchall() or [])
    return [{"phone_number": r["phone_number"], "pushname": r.get("pushname") or ""}
            for r in rows]


async def count_public_sea() -> int:
    async with _cm() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT COUNT(*) FROM customers "
                "WHERE state_follow = 4 "
                "AND phone_number NOT LIKE %s AND phone_number NOT LIKE %s",
                ("%@g.us", "%@newsletter"))
            row = await cur.fetchone()
    return int((row or (0,))[0] or 0)


async def cooldown_remaining_seconds(lease_name: str) -> int:
    """返回租约剩余秒数；没有租约或已过期返回 0。"""
    async with _cm() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT TIMESTAMPDIFF(SECOND, NOW(3), expires_at) "
                "FROM task_leases WHERE name=%s", (lease_name,))
            row = await cur.fetchone()
    if not row:
        return 0
    value = row[0] if isinstance(row, (tuple, list)) else None
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
