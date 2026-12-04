"""Phase 13 · sales 表 Repository（查询 + 动态字段更新）。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


class SalesRepository:
    async def exists_pushname(self, phone_number: str, recipient: Optional[str]) -> bool:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT pushname FROM sales WHERE phone_number = %s and recipient = %s",
                    (phone_number, recipient),
                )
                row = await cursor.fetchone()
                return bool(row and row.get("pushname"))

    async def update_pushname_pair(self, phone_number: str, pushname: str,
                                   recipient: Optional[str]) -> None:
        """同一事务内更新 sales 与 customers（原 update_pushname_by_phone 的两条 SQL）。"""
        async with get_db_connection() as connection:
            try:
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    from repositories.crm_sales_write_repository import update_pushname_pair
                    await update_pushname_pair(cursor, phone_number, pushname, recipient)
                    from repositories.crm_customer_write_repository import set_pushname_if_empty
                    await set_pushname_if_empty(cursor, phone_number, pushname)
                await connection.commit()
            except Exception:
                await connection.rollback()
                raise

    async def insert_record(self, conversation_id: str,
                            pushname: Optional[str] = None) -> bool:
        """Phase 15.5：插入 sales 首聊记录（原 client_data.insert_sales_record 的 SQL）。

        保持原事务边界：一个连接、一条 INSERT、一次 commit；
        conversation_id 不是 `phone+recipient` 时照旧抛错，由调用方转成 False。
        """
        phone_number = conversation_id.split('+')[0]
        recipient = conversation_id.split('+')[1]
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                record_time = datetime.now()
                from repositories.crm_sales_write_repository import insert_record
                await insert_record(cursor, phone_number, conversation_id,
                                    record_time, recipient, pushname)
                await connection.commit()
                return True

    async def get_by_conversation(self, conversation_id: str) -> Optional[dict]:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT pushname, user_info, project_info FROM sales "
                    "WHERE conversation_id = %s",
                    (conversation_id,),
                )
                return await cursor.fetchone()

    async def update_fields(self, conversation_id: str, fields: dict) -> bool:
        """按 conversation_id 动态更新 sales 字段（原 update_sales_info 的 SQL）。

        fields 为空返回 False；包含 time 抛 ValueError（首聊时间不可改）。
        """
        if not fields:
            return False
        if "time" in fields:
            raise ValueError("sales.time is the first-chat timestamp and cannot be updated")

        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                from repositories.crm_sales_write_repository import update_fields_by_conversation
                await update_fields_by_conversation(cursor, conversation_id, fields)
                await connection.commit()
                return True
