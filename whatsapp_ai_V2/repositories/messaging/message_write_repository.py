"""Phase 13/15.4 · 消息写入 Repository。

从 `api/dbchat.py` 的 `POST /db/new_chat`（`create_new_chat`）迁出的纯 SQL 读写：
  - 从存档补文件名
  - UltraMsg 媒体回显去重（查询 + 成对清理）
  - 从存档补引用
  - 主写入（customer_contacts + 动态表 INSERT）
  - Phase 15.4：客户消息里的画像/联系信息合并（client_infos/customers/sales）
  - Phase 15.4 补完：删除聊天记录（conversations/sales）、更新单条会话正文

只做数据访问与事务边界；来源分类、去重判断、日志、返回结构仍留在 API。
SQL 文本、参数顺序、执行顺序与原来逐字一致。
"""
from __future__ import annotations

from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


class MessageWriteRepository:
    # API 的 `_ALLOWED_CHAT_TABLES` 已做白名单；这里再断言一次，防止绕过。
    _ALLOWED_TABLES = {"conversations", "sales"}

    def __init__(self, connection_factory=None):
        # Phase 21 §5.1：连接工厂注入；None 时在调用点解析默认工厂。
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def find_archive_filename(self, url: str) -> Optional[str]:
        """按带后缀的媒体链接从存档里找文件名。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT filename FROM chat_history_archive "
                    "WHERE filename IS NOT NULL AND filename<>'' "
                    "AND chat LIKE CONCAT('%%', %s, '%%') "
                    "ORDER BY id DESC LIMIT 1", (url,))
                row = await cursor.fetchone()
        return (row or {}).get("filename") or None

    async def has_recent_media_echo(self, phone_number: str) -> bool:
        """20 秒内是否已有带文件名的媒体（用于判断无后缀 S3 回显）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id FROM chat_history_archive "
                    "WHERE phone_number=%s AND (filename IS NOT NULL AND filename<>'') "
                    "AND message_time >= NOW() - INTERVAL 20 SECOND LIMIT 1",
                    (phone_number,))
                return bool(await cursor.fetchone())

    async def cleanup_media_echo(self, phone_number: str) -> tuple[int, int]:
        """清理先入库的无后缀回显（archive + conversations，同一事务）。"""
        async with self._connect() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    "DELETE FROM chat_history_archive WHERE phone_number=%s "
                    "AND chat LIKE '%%ultramsgmedia%%' "
                    "AND (filename IS NULL OR filename='') "
                    "AND message_time >= NOW() - INTERVAL 20 SECOND", (phone_number,))
                d1 = cursor.rowcount
                await cursor.execute(
                    "DELETE FROM conversations WHERE phone_number=%s "
                    "AND chat LIKE '%%ultramsgmedia%%' "
                    "AND (filename IS NULL OR filename='') "
                    "AND time >= NOW() - INTERVAL 20 SECOND", (phone_number,))
                d2 = cursor.rowcount
            await connection.commit()
        return d1, d2

    async def find_archive_quote(self, phone_number: str, msg_id: str,
                                 body: str) -> Optional[dict]:
        """按 msgid 优先、正文兜底，从存档补引用。"""
        hit = None
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                if msg_id:
                    await cursor.execute(
                        "SELECT quoted_sender, quoted_text FROM chat_history_archive "
                        "WHERE msgid=%s AND (quoted_text IS NOT NULL AND quoted_text<>'') "
                        "ORDER BY id DESC LIMIT 1", (msg_id,))
                    hit = await cursor.fetchone()
                if not hit and body:
                    await cursor.execute(
                        "SELECT quoted_sender, quoted_text FROM chat_history_archive "
                        "WHERE phone_number=%s AND chat LIKE CONCAT(%s, '%%') "
                        "AND (quoted_text IS NOT NULL AND quoted_text<>'') "
                        "ORDER BY id DESC LIMIT 1", (phone_number, body))
                    hit = await cursor.fetchone()
        return hit

    async def insert_chat(self, *, table: str, phone_number: str, chat: str,
                          role: str, recipient: Optional[str], origin: str,
                          sender_name: Optional[str], filename: Optional[str],
                          quoted_sender: Optional[str], quoted_text: Optional[str],
                          msg_id: Optional[str],
                          conversation_id: Optional[str]) -> Optional[int]:
        """主写入：conversations 附带 customer_contacts，最后 commit。"""
        assert table in self._ALLOWED_TABLES, table
        record_id = None
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                if not conversation_id:
                    cols = ["phone_number", "chat", "role"]
                    vals = [phone_number, chat, role]
                    if table == "conversations":
                        await cursor.execute(
                            "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
                            "VALUES (%s, %s)",
                            (phone_number, recipient),
                        )
                        cols.append("recipient")
                        vals.append(recipient)
                        cols.append("origin")
                        vals.append(origin)
                    if sender_name:
                        cols.append("sender_name")
                        vals.append(sender_name)
                    if filename:
                        cols.append("filename")
                        vals.append(filename)
                    if quoted_sender:
                        cols.append("quoted_sender")
                        vals.append(quoted_sender)
                    if quoted_text:
                        cols.append("quoted_text")
                        vals.append(quoted_text)
                    if msg_id and table == "chat_history_archive":
                        cols.append("msgid")
                        vals.append(msg_id)
                    placeholders = ", ".join(["%s"] * len(vals))
                    if table not in ("conversations", "chat_history_archive", "sales"):
                        raise ValueError(f"unsupported table: {table}")
                    insert_query = ("INSERT INTO " + table + " ("
                                    + ", ".join(cols) + ") VALUES ("
                                    + placeholders + ")")
                    await cursor.execute(insert_query, tuple(vals))

                record_id = cursor.lastrowid

                await connection.commit()
        return record_id

    async def delete_chat_history(self, *, phone_number: Optional[str] = None,
                                  conversation_id: Optional[str] = None) -> Optional[dict]:
        """删除聊天记录（原 DELETE /db/chat_history 的删除 SQL）。

        按电话号码删 conversations，或按会话 ID 删 sales；两者二选一。
        单连接、一次 commit；SQL 顺序与原实现一致：
        COUNT → DELETE → commit → COUNT 复核（两条分支各 3 条，运行时只走一条）。
        没有记录时返回 None（调用方据此给出「未找到」提示，且不 commit）。
        """
        if bool(phone_number) == bool(conversation_id):
            raise ValueError("phone_number / conversation_id 必须二选一")

        if phone_number:
            table, column, value = "conversations", "phone_number", phone_number
        else:
            table, column, value = "sales", "conversation_id", conversation_id
        count_sql = ("SELECT COUNT(*) as total FROM " + table
                     + " WHERE " + column + " = %s")
        delete_sql = ("DELETE FROM " + table + " WHERE " + column + " = %s")

        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(count_sql, (value,))
                result = await cursor.fetchone()
                total_records = result["total"] if result else 0

                if total_records == 0:
                    return None

                await cursor.execute(delete_sql, (value,))
                await connection.commit()

                affected_rows = cursor.rowcount

                await cursor.execute(count_sql, (value,))
                after_result = await cursor.fetchone()
                remaining = after_result["total"] if after_result else 0

        return {
            "table": table,
            "total": total_records,
            "affected": affected_rows,
            "remaining": remaining,
        }

    async def update_chat_content(self, record_id: int, value: str) -> int:
        """更新单条会话正文（原 PATCH /db/new_chat 的 1 条 UPDATE）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                sql = """
                    UPDATE conversations 
                    SET chat = %s 
                    WHERE id = %s
                """
                affected_rows = await cursor.execute(sql, (value, record_id))
                await connection.commit()
        return affected_rows

    async def merge_extracted_profile(self, phone_number: str, found: dict) -> Optional[str]:
        """Phase 15.4：把客户消息里抽到的姓名/邮箱/网站/公司合并进客户资料。

        与主消息 INSERT 的关系（迁移前已确认）：
          * `insert_chat` 在自己的连接里提交后才返回，本方法用的是另一条连接；
          * 这 8 条 SQL 在原实现里也共用同一个 `_c2` 连接、只在最后 commit 一次；
          * 因此这里保持「一个连接、一次 commit、SQL 顺序不变」，不跨服务、不拆事务。

        业务判断（merge_user_info / 姓名来源保护）仍按原逻辑执行；任何异常由调用方
        `create_new_chat` 捕获并忽略，不影响消息入库。
        """
        from common_func.contact_extract import merge_user_info

        merged = None
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT user_info FROM client_infos WHERE phone_number=%s LIMIT 1",
                    (phone_number,))
                row = await cursor.fetchone()
                if row:
                    merged = merge_user_info(row.get("user_info"), found)
                    if merged:
                        await cursor.execute(
                            "UPDATE client_infos SET user_info=%s WHERE phone_number=%s",
                            (merged, phone_number))
                else:
                    merged = merge_user_info("", found)
                    if merged:
                        await cursor.execute(
                            "INSERT INTO client_infos (phone_number, user_info) VALUES (%s, %s)",
                            (phone_number, merged))
                # 邮箱顺手补进 customers（仅当原本为空）
                if found.get("email"):
                    from repositories.crm_customer_write_repository import set_email_if_empty
                    await set_email_if_empty(cursor, phone_number, found["email"])

                # 客户自报姓名 → 覆盖掉 WhatsApp 那个未经确认的昵称，
                # 并把来源标成 chat、清掉「姓名来源」备注；
                # 业务员人工改过的名字（manual）不动。
                if found.get("name"):
                    try:
                        await cursor.execute(
                            "SELECT pushname, pushname_source FROM customers "
                            "WHERE phone_number=%s LIMIT 1", (phone_number,))
                        _crow = await cursor.fetchone() or {}
                        _cur_name = str(_crow.get("pushname") or "").strip()
                        _src = str(_crow.get("pushname_source") or "").strip()
                        _new_name = str(found["name"]).strip()
                        if _src in ("", "whatsapp") and \
                                _new_name.lower() != _cur_name.lower():
                            from repositories.crm_customer_write_repository import set_pushname_chat
                            await set_pushname_chat(cursor, phone_number, _new_name)
                            from repositories.crm_sales_write_repository import update_pushname_by_phone
                            await update_pushname_by_phone(cursor, phone_number, _new_name)
                            print(f"[客户资料] 客户自报姓名，覆盖昵称: "
                                  f"{phone_number} {_cur_name!r} → {_new_name!r}")
                    except Exception as _ne:
                        print(f"[客户资料] 覆盖姓名失败（忽略）: {_ne}")

                # 公司同理（仅在原来为空时补）
                if found.get("company"):
                    from repositories.crm_customer_write_repository import set_company_if_empty
                    await set_company_if_empty(cursor, phone_number, found["company"])
                await connection.commit()
        return merged
