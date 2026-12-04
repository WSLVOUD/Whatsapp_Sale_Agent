"""客户归属数据访问（Phase 2 · 6001 侧）。只读查询，不做业务判断。"""
from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


async def list_owners(phone: str) -> list[str]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT DISTINCT recipient FROM customer_contacts "
                "WHERE phone_number=%s AND recipient IS NOT NULL AND recipient<>''",
                (phone,))
            rows = await cur.fetchall() or []
            cur2 = await conn.cursor(aiomysql.DictCursor)
            await cur2.execute(
                "SELECT recipient FROM customers WHERE phone_number=%s LIMIT 1", (phone,))
            row = await cur2.fetchone()
    owners = [str((r.get("recipient") if isinstance(r, dict) else r[0])) for r in rows]
    if row and row.get("recipient"):
        owners.append(str(row["recipient"]))
    out = []
    for o in owners:
        if o and o not in out:
            out.append(o)
    return out


async def get_business_state(phone: str) -> Optional[int]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT state_follow FROM customers WHERE phone_number=%s LIMIT 1", (phone,))
            row = await cur.fetchone()
    if not row or row.get("state_follow") is None:
        return None
    return int(row["state_follow"])


async def is_in_highsea(phone: str) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT 1 FROM highseas WHERE phone_number=%s LIMIT 1", (phone,))
            return bool(await cur.fetchone())
