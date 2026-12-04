"""Phase 13 · 商机（business）Repository（查询 + 写操作）。"""
from __future__ import annotations

import aiomysql

from common_func.db_infra import get_db_connection


class BusinessRepository:
    async def query_page(self, page: int, page_size: int, recipient=None,
                         state=None, search=None) -> tuple[int, list[dict]]:
        conditions: list[str] = ["1=1"]
        params: list = []
        if recipient:
            conditions.append("recipient = %s")
            params.append(recipient)
        if state:
            conditions.append("state = %s")
            params.append(state)
        if search:
            conditions.append("(order_name LIKE %s OR pushname LIKE %s)")
            params.extend([f"%{search}%", f"%{search}%"])

        where_clause = " AND ".join(conditions)
        offset = (page - 1) * page_size

        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    f"SELECT COUNT(*) AS total FROM business WHERE {where_clause}",
                    params)
                total_row = await cursor.fetchone()
                total_count = total_row["total"] if total_row else 0

                await cursor.execute(
                    f"SELECT * FROM business WHERE {where_clause} "
                    "ORDER BY create_at DESC LIMIT %s OFFSET %s",
                    params + [page_size, offset])
                rows = list(await cursor.fetchall())

        return int(total_count or 0), rows

    async def insert(self, data) -> int:
        """插入一条 business 记录（原 insert_business 的 SQL），返回自增 id。"""
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                insert_sql = """
                    INSERT INTO business
                        (order_name, company, pushname, type_label, recipient, state, stage,
                         win_rate, expected_amount, deal_amount, remarks)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """
                await cursor.execute(insert_sql, (
                    data.order_name,
                    data.company,
                    data.pushname,
                    data.type_label,
                    data.recipient,
                    data.state,
                    data.stage,
                    data.win_rate,
                    data.expected_amount,
                    data.deal_amount,
                    data.remarks,
                ))
                await connection.commit()
                return cursor.lastrowid

    async def update_fields(self, business_id: int, updates: dict) -> int:
        """按 id 动态更新 business（原 update_business 的 SQL），返回受影响行数。"""
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                from repositories.sql_utils import build_update
                sql, values = build_update("business", updates, "id = %s",
                                           [business_id])
                affected = await cursor.execute(sql, values)
                await connection.commit()
                return affected

    async def delete(self, business_id: int) -> int:
        """按 id 删除 business（原 delete_business 的 SQL），返回受影响行数。"""
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                sql = "DELETE FROM business WHERE id = %s"
                affected = await cursor.execute(sql, (business_id,))
                await connection.commit()
                return affected
