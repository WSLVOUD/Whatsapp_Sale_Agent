"""Phase 13 · 消息归档查询 Repository（只读）。

从 `api/dbchat.py` 的 `/chat_meta` 路由中迁出的纯查询 SQL。
只负责数据读取，不做响应格式化（格式化仍留在 API 层，保持返回结构不变）。
"""
from __future__ import annotations

import aiomysql

from common_func.db_infra import get_db_connection

_SQL_CHAT_META = (
    "SELECT id, msgid, chat, message_time, filename, quoted_sender, quoted_text "
    "FROM chat_history_archive "
    "WHERE conversation_id = %s AND ("
    "      (filename IS NOT NULL AND filename <> '') "
    "   OR (quoted_text IS NOT NULL AND quoted_text <> '') )"
)


class MessageArchiveRepository:
    async def get_chat_meta_rows(self, conversation_id: str) -> list[dict]:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(_SQL_CHAT_META, (conversation_id,))
                return list(await cursor.fetchall())
