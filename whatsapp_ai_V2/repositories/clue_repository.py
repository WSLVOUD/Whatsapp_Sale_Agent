"""Phase 13 · 线索（manage_clue）Repository（查询 + 写操作）。"""
from __future__ import annotations

from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection
from repositories.exceptions import EntityNotFoundError


class ClueRepository:
    async def query_page(self, page: int, page_size: int, owner=None) -> tuple[int, list[dict]]:
        offset = (page - 1) * page_size
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                if owner:
                    await cursor.execute(
                        "SELECT COUNT(*) AS total FROM manage_clue WHERE owner = %s",
                        (owner,))
                else:
                    await cursor.execute("SELECT COUNT(*) AS total FROM manage_clue")
                total_row = await cursor.fetchone()
                total_count = total_row["total"] if total_row else 0

                query_sql = """
                    SELECT
                        id,
                        customer_name,
                        create_time,
                        owner,
                        source,
                        lead_level,
                        follow_up_status,
                        company_name,
                        country_region,
                        product_category,
                        expected_return_public_date,
                        remark,
                        email,
                        whatsapp
                    FROM manage_clue
                """
                if owner:
                    query_sql += " WHERE owner = %s"
                    query_sql += " ORDER BY create_time DESC LIMIT %s OFFSET %s"
                    await cursor.execute(query_sql, (owner, page_size, offset))
                else:
                    query_sql += " ORDER BY create_time DESC LIMIT %s OFFSET %s"
                    await cursor.execute(query_sql, (page_size, offset))
                rows = list(await cursor.fetchall())

        return int(total_count or 0), rows

    async def insert(self, data) -> Optional[int]:
        """插入一条 manage_clue 记录（原 insert_manage_clue 的 SQL），返回自增 id。"""
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                insert_sql = """
                    INSERT INTO manage_clue
                        (customer_name, owner, source, follow_up_status,
                         product_category, lead_level, company_name,
                         country_region, remark, email, whatsapp)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """
                await cursor.execute(insert_sql, (
                    data.customer_name,
                    data.owner,
                    data.source,
                    data.follow_up_status,
                    data.product_category,
                    data.lead_level,
                    data.company_name,
                    data.country_region,
                    data.remark,
                    data.email,
                    data.whatsapp,
                ))
                await connection.commit()
                return cursor.lastrowid

    async def update_fields(self, clue_id: int, updates: dict) -> str:
        """按 id 动态更新 manage_clue（原 update_clue 的 UPDATE + 存在性查询）。

        返回 "updated" / "unchanged"；记录不存在时抛 404。
        """
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                from repositories.sql_utils import build_update
                sql, values = build_update("manage_clue", updates, "id = %s",
                                           [clue_id])
                affected = await cursor.execute(sql, values)
                await connection.commit()

                if affected > 0:
                    return "updated"

                # affected=0 不代表不存在：提交的值和原值完全一样时 MySQL 也返回 0
                # （以前这里直接抛 404，导致"什么都没改就点保存"就报「请求的资源不存在」）
                await cursor.execute(
                    "SELECT id FROM manage_clue WHERE id = %s", (clue_id,))
                if await cursor.fetchone():
                    return "unchanged"
                raise EntityNotFoundError(
                    "线索", clue_id, f"未找到 id={clue_id} 的线索记录")
