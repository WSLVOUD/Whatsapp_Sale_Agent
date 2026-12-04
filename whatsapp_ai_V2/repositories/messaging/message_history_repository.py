"""Phase 13 · 消息历史读取 Repository（只读）。

从 `common_func/client_data.py` 迁出的两条历史查询：
  - `dbchat_history` 的最近 N 条（conversations）
  - `pull_chat_history` 的会话全量（chat_history_archive）

只做数据访问；时间格式化、`Mike` 前缀等展示逻辑仍留在原函数。
"""
from __future__ import annotations

import aiomysql

from common_func.db_infra import get_db_connection

_SQL_RECENT = (
    "SELECT chat, time FROM ("
    "  SELECT id, chat, time FROM conversations "
    "  WHERE phone_number = %s "
    "  ORDER BY time DESC, id DESC "
    "  LIMIT %s"
    ") AS recent_chats "
    "ORDER BY id ASC"
)

_SQL_ARCHIVE = (
    "SELECT id, msgid, client_id, phone_number, chat, role, message_time as time, recipient, "
    "filename, sender_name, quoted_sender, quoted_text, quoted_msgid, revoked, reaction "
    "FROM chat_history_archive "
    "WHERE conversation_id = %s "
    "ORDER BY message_time ASC"
)


_ALLOWED_HISTORY_TABLES = {"conversations", "sales"}

# Phase 15.6：与 `/db/search_chat` 的 1..1000 保持一致（默认值仍为 30）。
# 放在 Repository 里做兜底：即使上层忘了校验，也不会把超大 LIMIT 传给 MySQL。
DEFAULT_HISTORY_LIMIT = 30
MAX_HISTORY_LIMIT = 1000


def _normalize_limit(limit) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = DEFAULT_HISTORY_LIMIT
    return max(1, min(value, MAX_HISTORY_LIMIT))


class MessageHistoryRepository:
    def __init__(self, connection_factory=None):
        # Phase 21 §5.1：连接工厂注入；None 时在调用点解析默认工厂，
        # 便于沿用既有测试的模块级 patch 点。
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def get_recent_history(self, table: str, phone: str, recipient: str,
                                 limit: int) -> list[dict]:
        """`/db/chat_history` 的最近 N 条（conversations / sales 都按 recipient 过滤）。

        `table` 已由 dbchat 的 `_ALLOWED_CHAT_TABLES` 校验，这里再断言一次。
        Phase 15.6：
          * `sales` 也必须提供 recipient，避免跨负责人读取；
          * limit 统一收敛到 1..1000（默认值仍由调用方传入）。
        SQL 文本与原 API 内联版本逐字一致。
        """
        assert table in _ALLOWED_HISTORY_TABLES, table
        limit = _normalize_limit(limit)
        if table == "sales" and not str(recipient or "").strip():
            raise ValueError("读取 sales 必须提供 recipient")
        if table == "conversations":
            id_col = "id, "
            order_desc = "ORDER BY time DESC, id DESC"
            order_asc = "ORDER BY id ASC"
        else:
            id_col = ""
            order_desc = "ORDER BY time DESC"
            order_asc = "ORDER BY time ASC"
        # Phase 15.6：sales 之前走空 else 分支（无 recipient 约束，可跨负责人读）。
        recipient_clause = " AND recipient = %s"
        query = f"""
                    SELECT chat, time, role, sender_name, filename, quoted_sender, quoted_text FROM (
                        SELECT {id_col}chat, time, role, sender_name, filename, quoted_sender, quoted_text FROM {table}
                        WHERE phone_number = %s {recipient_clause}
                        {order_desc}
                        LIMIT %s
                    ) AS recent_chats
                    {order_asc};
                """
        query_params = (phone, recipient, limit)
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(query, query_params)
                return list(await cursor.fetchall())

    async def get_recent_chats(self, phone_number: str, limit: int) -> list[dict]:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(_SQL_RECENT, (phone_number, limit))
                return list(await cursor.fetchall())

    async def get_archive_history(self, conversation_id: str) -> list[dict]:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(_SQL_ARCHIVE, (conversation_id,))
                return list(await cursor.fetchall())

    async def search_archive_global(self, recipient: str, keyword: str,
                                    limit: int, days: int = 0) -> tuple[int, list[dict]]:
        """当前业务账号名下、所有客户的聊天归档搜索。"""
        esc = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{esc}%"
        where = ["a.recipient = %s", "a.chat LIKE %s"]
        params = [recipient, like]
        if days > 0:
            where.append("a.message_time >= NOW() - INTERVAL %s DAY")
            params.append(days)

        sql = (
            "SELECT a.id, a.msgid, a.role, a.chat, a.message_time, "
            "a.sender_name, a.filename, a.phone_number, "
            "(SELECT c.pushname FROM customers c "
            " WHERE c.phone_number = a.phone_number LIMIT 1) AS pushname "
            "FROM chat_history_archive a "
            f"WHERE {' AND '.join(where)} "
            "ORDER BY a.message_time DESC, a.id DESC LIMIT %s"
        )
        count_sql = (
            "SELECT COUNT(*) AS n FROM chat_history_archive a "
            f"WHERE {' AND '.join(where)}"
        )

        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(count_sql, tuple(params))
                total = int(((await cursor.fetchone()) or {}).get("n") or 0)
                await cursor.execute(sql, tuple(params) + (limit,))
                rows = list(await cursor.fetchall())
        return total, rows

    async def search_archive(self, phone_number: str, recipient: str, keyword: str,
                             limit: int, days: int = 0) -> tuple[int, list[dict]]:
        """按关键词搜索归档（LIKE 通配符按普通字符处理）。"""
        esc = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{esc}%"
        where = ["phone_number = %s", "recipient = %s", "chat LIKE %s"]
        params = [phone_number, recipient, like]
        if days > 0:
            where.append("message_time >= NOW() - INTERVAL %s DAY")
            params.append(days)

        sql = (
            "SELECT id, role, chat, message_time, sender_name, filename "
            "FROM chat_history_archive "
            f"WHERE {' AND '.join(where)} "
            "ORDER BY message_time DESC, id DESC LIMIT %s"
        )
        count_sql = f"SELECT COUNT(*) AS n FROM chat_history_archive WHERE {' AND '.join(where)}"

        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(count_sql, tuple(params))
                total = int(((await cursor.fetchone()) or {}).get("n") or 0)
                await cursor.execute(sql, tuple(params) + (limit,))
                rows = list(await cursor.fetchall())
        return total, rows
