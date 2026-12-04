"""Phase 13 · 邮件往来 Repository（查询 + 发送记录写入）。

从 `common_func/client_data.py` 的 `query_mails_by_recipient` 迁出：
先在 sent_mails / received_mails 精确匹配邮箱，为空再按域名兜底（公共域名不兜底）。
"""
from __future__ import annotations

from datetime import datetime

import aiomysql

from common_func.db_infra import get_db_connection

PUBLIC_DOMAINS = {
    "gmail.com", "googlemail.com", "qq.com", "163.com", "126.com", "yeah.net",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
    "yahoo.co.uk", "yahoo.com.cn", "icloud.com", "me.com", "aol.com",
    "mail.ru", "yandex.ru", "protonmail.com", "proton.me", "gmx.com",
    "web.de", "sina.com", "sohu.com", "foxmail.com", "vip.qq.com",
}


class EmailRepository:
    def __init__(self, connection_factory=None):
        # Phase 21 §5.1：连接工厂注入；None 时在调用点解析默认工厂。
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def find_by_email(self, recipient_email: str) -> list[dict]:
        email = (recipient_email or "").lower().strip()
        if not email or "@" not in email:
            return []

        domain = email.split("@")[-1]
        allow_domain = domain not in PUBLIC_DOMAINS

        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:

                async def _run(where_mail, where_recv, params):
                    sql = """
                        SELECT * FROM (
                            SELECT DISTINCT
                                sm.id, sm.uid, sm.subject, sm.sender, sm.send_date,
                                sm.recipient_list, sm.file_path, 'sent' AS direction
                            FROM sent_mails sm
                            INNER JOIN mail_recipients mr ON sm.id = mr.mail_id
                            WHERE """ + where_mail + """

                            UNION ALL

                            SELECT DISTINCT
                                rm.id, rm.uid, rm.subject, rm.sender, rm.send_date,
                                rm.recipient_list, rm.file_path, 'received' AS direction
                            FROM received_mails rm
                            WHERE """ + where_recv + """
                        ) t
                        ORDER BY send_date DESC
                    """
                    await cursor.execute(sql, params)
                    return list(await cursor.fetchall())

                results = await _run(
                    "LOWER(mr.recipient_email) = %s",
                    "LOWER(rm.sender) LIKE CONCAT('%%', %s, '%%')",
                    (email, email))
                if results:
                    return results

                if allow_domain:
                    results = await _run(
                        "LOWER(mr.recipient_email) LIKE %s",
                        "(LOWER(rm.sender) LIKE %s OR LOWER(rm.recipient_list) LIKE %s)",
                        ("%" + domain, "%" + domain, "%" + domain))
                    if results:
                        print("[邮件] " + email + " 精确匹配为空，按域名 " + domain
                              + " 找到 " + str(len(results)) + " 条")
                    return results

                return results

    async def insert_record(self, phone_number: str, recipient, send_time) -> None:
        """插入一条邮件发送记录（原 insert_email_record 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                insert_sql = """
                    INSERT INTO email_manage (phone_number, recipient, send_time)
                    VALUES (%s, %s, %s)
                """
                await cursor.execute(
                    insert_sql, (phone_number, recipient, send_time))
                await connection.commit()

    async def confirm_receipt(self, phone_number: str) -> dict:
        """确认邮件已读（原 GET /db/email/confirm 的 4 条 SQL）。

        事务边界与原实现完全一致：4 条 SQL 共用同一个连接，只在最后 commit 一次；
        查不到 email_manage 时提前返回、不 commit。
        返回结构：
          found       —— email_manage 是否有待确认记录
          recipient   —— email_manage.recipient（用于写 business_card / 响应）
          confirm_time—— 本次 confirm_time（未找到时为 None）
          rowcount    —— 最后一条 SQL 执行后的 cursor.rowcount
                         （原实现用它判断「是否真的更新了」，这里原样保留）
        """
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # 第一步：查询email_manage，获取收件人姓名recipient字段
                select_sql = """
                    SELECT recipient 
                    FROM email_manage 
                    WHERE phone_number = %s 
                    LIMIT 1
                """
                await cursor.execute(select_sql, (phone_number,))
                result = await cursor.fetchone()

                if not result:
                    return {
                        "found": False,
                        "recipient": None,
                        "confirm_time": None,
                        "rowcount": 0,
                    }

                recipient_name = result.get('recipient')

                # 第二步：更新 email_manage 的 confirm_time
                update_email_sql = """
                    UPDATE email_manage 
                    SET confirm_time = %s 
                    WHERE phone_number = %s 
                    AND confirm_time IS NULL
                """
                current_time = datetime.now()
                await cursor.execute(update_email_sql, (current_time, phone_number))

                # 第三步：先查询 client_infos 的 business_card 字段
                if recipient_name:
                    check_client_sql = """
                        SELECT business_card 
                        FROM new_client 
                        WHERE phone_number = %s
                    """
                    await cursor.execute(check_client_sql, (phone_number,))
                    client_result = await cursor.fetchone()

                    # 只有当 business_card 为空或不存在时才更新
                    if client_result and not client_result.get('business_card'):
                        from repositories.crm_state_write_repository import set_business_card_if_empty
                        await set_business_card_if_empty(cursor, phone_number, recipient_name)

                await connection.commit()

                # 与原实现一致：最后一条 SQL 的 rowcount 决定「成功 / 已确认过」
                rowcount = cursor.rowcount

        return {
            "found": True,
            "recipient": recipient_name,
            "confirm_time": current_time,
            "rowcount": rowcount,
        }
