"""Phase 13 · 历史兼容客户表（client_infos）Repository（读写）。

`client_infos` 是早期客户表，仍被部分接口使用；按计划只迁移数据访问，
不做任何业务判断。
"""
from __future__ import annotations

from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


async def merge_transfer_info(cur, phone_number: str, user_info: str,
                              project_info: str) -> None:
    """交接时把客户资料/项目信息写入 `client_infos`（手机号维度，只补空）。

    调用方传入自己的 cursor，与交接同一事务；已有内容不覆盖。
    """
    if not user_info and not project_info:
        return
    await cur.execute(
        "SELECT id FROM client_infos WHERE phone_number=%s ORDER BY id DESC LIMIT 1",
        (phone_number,))
    row = await cur.fetchone()
    if row:
        sets, params = [], []
        if user_info:
            sets.append("user_info=COALESCE(NULLIF(TRIM(user_info), ''), %s)")
            params.append(user_info)
        if project_info:
            sets.append("project_info=COALESCE(NULLIF(TRIM(project_info), ''), %s)")
            params.append(project_info)
        params.append(phone_number)
        await cur.execute(
            "UPDATE client_infos SET " + ", ".join(sets) +
            " WHERE phone_number=%s", tuple(params))
    else:
        await cur.execute(
            "INSERT INTO client_infos (phone_number, user_info, project_info, time) "
            "VALUES (%s, %s, %s, NOW())",
            (phone_number, user_info or None, project_info or None))


class LegacyClientRepository:
    def __init__(self, connection_factory=None):
        # Phase 21 §5.1：连接工厂注入；None 时在调用点解析默认工厂。
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def get_recent_client_infos(self, since) -> list[dict]:
        """最近 48 小时每个手机号的最新一条（原 get_two_days_client_infos 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT ci.* FROM client_infos ci "
                    "INNER JOIN ("
                    "  SELECT phone_number, MAX(id) AS max_id FROM client_infos "
                    "  WHERE time >= %s GROUP BY phone_number"
                    ") AS t ON ci.phone_number = t.phone_number AND ci.id = t.max_id "
                    "ORDER BY ci.time DESC",
                    (since,),
                )
                return list(await cursor.fetchall())

    async def get_email_recipient_by_phone(self, phone_number: str) -> Optional[dict]:
        """email_manage 表中的负责人（原 get_recipient_by_phone 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, recipient FROM email_manage WHERE phone_number = %s",
                    (phone_number,),
                )
                return await cursor.fetchone()

    async def get_client_info_by_phone(self, phone_number: str) -> Optional[dict]:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, sent_video FROM client_infos WHERE phone_number = %s",
                    (phone_number,),
                )
                return await cursor.fetchone()

    async def update_business_card(self, phone_number: str, consultant: str) -> int:
        """更新 client_infos.business_card（原 update_client_business_card 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                sql = """
                    UPDATE client_infos
                    SET business_card = %s
                    WHERE phone_number = %s
                """
                affected_rows = await cursor.execute(sql, (consultant, phone_number))
                await connection.commit()
                return affected_rows

    async def update_email_by_phone(self, phone_number: str, email) -> int:
        """更新 client_infos.email（原 update_client_email_by_phone 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                sql = """
                    UPDATE client_infos
                    SET email = %s
                    WHERE phone_number = %s
                """
                affected_rows = await cursor.execute(sql, (email, phone_number))
                await connection.commit()
                return affected_rows

    async def try_acquire_lock(self, phone_number: str,
                               stale_seconds: int = 180) -> str:
        """尝试上锁；返回 locked / stale / ''。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "UPDATE client_infos SET locker = 1, lock_at = NOW() "
                    "WHERE phone_number = %s AND locker = 0", (phone_number,))
                await connection.commit()
                if (cursor.rowcount or 0) > 0:
                    return "locked"
                await cursor.execute(
                    "UPDATE client_infos SET locker = 1, lock_at = NOW() "
                    "WHERE phone_number = %s AND locker = 1 "
                    "AND (lock_at IS NULL OR lock_at < DATE_SUB(NOW(), INTERVAL %s SECOND))",
                    (phone_number, int(stale_seconds)))
                await connection.commit()
                return "stale" if (cursor.rowcount or 0) > 0 else ""

    async def release_lock(self, phone_number: str) -> bool:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "UPDATE client_infos SET locker = 0, lock_at = NULL "
                    "WHERE phone_number = %s AND locker = 1", (phone_number,))
                affected = cursor.rowcount or 0
                await connection.commit()
                return affected > 0

    async def insert_history(self, phone_number: str, chat_history: str,
                             web: str, locker: int = 1) -> None:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "INSERT INTO client_infos (phone_number, chat_history, web, locker) "
                    "VALUES (%s, %s, %s, %s)",
                    (phone_number, chat_history, web, locker))
                await connection.commit()

    async def update_history(self, phone_number: str, chat_history: str,
                             web: str) -> int:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "UPDATE client_infos SET chat_history = %s, web = %s "
                    "WHERE phone_number = %s AND locker = 1",
                    (chat_history, web, phone_number))
                affected = cursor.rowcount or 0
                await connection.commit()
                return affected

    async def release_all_locks(self) -> int:
        """启动清锁：释放所有残留 locker=1。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "UPDATE client_infos SET locker = 0 WHERE locker = 1")
                n = cursor.rowcount or 0
                await connection.commit()
                return n

    async def update_locker(self, phone_number: str, value: int) -> int:
        """更新 client_infos.locker（原 update_client_locker 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                sql = """
                    UPDATE client_infos
                    SET locker = %s
                    WHERE phone_number = %s
                """
                affected_rows = await cursor.execute(sql, (value, phone_number))
                await connection.commit()
                return affected_rows

    async def update_email_by_id(self, record_id: int, value) -> int:
        """按 id 更新 client_infos.email（原 update_client_email_by_id 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                sql = """
                    UPDATE client_infos 
                    SET email = %s 
                    WHERE id = %s
                """
                affected_rows = await cursor.execute(sql, (value, record_id))
                await connection.commit()
                return affected_rows

    async def delete_by_phone(self, phone_number: str) -> int:
        """删除 client_infos 中该号码的记录（原 delete_client_by_phone 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                delete_sql = """
                    DELETE FROM client_infos
                    WHERE phone_number = %s
                """
                affected_rows = await cursor.execute(delete_sql, (phone_number,))
                await connection.commit()
                return affected_rows
