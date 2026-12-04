"""运维修复脚本用的数据访问（Phase 36）。只做单表 SQL，不做业务判断。

`tools/` 下的修复脚本不允许直接写 CRM 表（Phase 26 边界检查），
所以把语句集中到这里；连接/事务仍由调用方持有与提交。
"""
from __future__ import annotations


async def add_missing_contact_rows(conn, pairs) -> int:
    """补齐缺失的 `customer_contacts` 关系行（INSERT IGNORE，调用方 commit）。"""
    rows = list(pairs or [])
    if not rows:
        return 0
    async with conn.cursor() as cur:
        await cur.executemany(
            "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
            "VALUES (%s, %s)", rows)
        return int(cur.rowcount or len(rows))


async def clear_public_sea_state_overrides(conn) -> int:
    """清掉公海客户残留的按业务员状态（调用方 commit）。"""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE customer_contact_states cs "
            "JOIN customers c ON c.phone_number = cs.phone_number "
            "SET cs.state_follow = NULL "
            "WHERE c.state_follow = 4 "
            "  AND cs.state_follow IS NOT NULL "
            "  AND cs.state_follow <> 4")
        return int(cur.rowcount or 0)
