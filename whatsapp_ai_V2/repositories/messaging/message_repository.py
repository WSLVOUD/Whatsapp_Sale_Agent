"""Phase 13 · 消息读取 Repository（只读）。

先迁移 `api/dbchat.py` 的 `/new_chat` 单条查询；历史列表/搜索等更复杂的
查询仍留在原处，后续按计划逐步迁移。
"""
from __future__ import annotations

from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


class MessageRepository:
    async def get_latest_message(self, phone_number: str, recipient: str,
                                 role: str) -> Optional[dict]:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, chat, time FROM conversations "
                    "WHERE phone_number = %s AND recipient = %s AND role = %s "
                    "ORDER BY time DESC, id DESC LIMIT 1",
                    (phone_number, recipient, role),
                )
                return await cursor.fetchone()

    async def count_user_messages(self, phone_number: str, recipient: str = "") -> int:
        """客户在会话中发出的消息数（原 customer_msg_count 的 SQL）。"""
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                if recipient:
                    await cursor.execute(
                        "SELECT COUNT(*) FROM conversations "
                        "WHERE phone_number=%s AND recipient=%s AND role='user'",
                        (phone_number, recipient),
                    )
                else:
                    await cursor.execute(
                        "SELECT COUNT(*) FROM conversations "
                        "WHERE phone_number=%s AND role='user'",
                        (phone_number,),
                    )
                row = await cursor.fetchone()
                return int(row[0]) if row and row[0] is not None else 0
