"""Agent 只读 CRM 数据（Phase 6 · Batch 2）。

只返回 Agent 工具真正使用的窄字段，避免把整张表通过 HTTP 暴露：
- client_infos: id / web / images
- new_client: business_card
- customers: id / recipient

只读，无业务判断。
"""
from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


async def client_row(phone: str) -> Optional[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, web, images FROM client_infos "
                "WHERE phone_number=%s LIMIT 1", (phone,))
            return await cur.fetchone()


async def card_row(phone: str) -> Optional[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT business_card FROM new_client "
                "WHERE phone_number=%s LIMIT 1", (phone,))
            return await cur.fetchone()


async def customer_row(phone: str) -> Optional[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, recipient FROM customers "
                "WHERE phone_number=%s LIMIT 1", (phone,))
            return await cur.fetchone()


async def business_states(phones: list[str]) -> dict:
    """批量读取 customers.state_follow（只读）。"""
    if not phones:
        return {}
    placeholders = ",".join(["%s"] * len(phones))
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                f"SELECT phone_number, state_follow FROM customers "
                f"WHERE BINARY phone_number IN ({placeholders})",
                tuple(phones))
            rows = await cur.fetchall() or []
    return {r["phone_number"]: int(r["state_follow"] or 0) for r in rows}
