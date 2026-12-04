"""Phase 13 · Customer Repository（客户基础数据访问层）。

职责边界（对应 rebuild_phase13.md §13.1）：
  - 只负责 customers / new_client 的基础读写 SQL；
  - 不判断 AI 开关、不判断接管、不做业务员分配、不做业务规则。

迁移策略：先建立 Repository，再让旧函数作为兼容入口委托到这里；
迁移完成后旧实现中的 SQL 删除，保证只有一套权威实现。
"""
from __future__ import annotations

from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection
from repositories.exceptions import EntityNotFoundError


def _set_clause(updates: dict) -> str:
    """把 {列: 值} 渲染成参数化的 SET 片段（保持调用方传入的列顺序）。"""
    return ", ".join([f"{col} = %s" for col in updates.keys()])


class CustomerRepository:
    def __init__(self, connection_factory=None):
        # Phase 21 §5.1：连接工厂注入。None 表示使用模块级默认连接
        # （运行时解析，便于测试 patch 模块属性；显式传入则完全隔离）。
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def get_by_phone(self, phone_number: str) -> Optional[dict]:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT * FROM customers WHERE phone_number = %s LIMIT 1",
                    (phone_number,),
                )
                return await cursor.fetchone()

    async def get_contact_by_phone(self, phone_number: str) -> Optional[dict]:
        """客户联系信息（country / pushname / email / company），原 get_country_by_phone 的 SQL。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT country, pushname, email, company FROM customers "
                    "WHERE phone_number = %s",
                    (phone_number,),
                )
                return await cursor.fetchone()

    async def list_with_sales(self) -> list[dict]:
        """CRM 客户列表基础数据（customers LEFT JOIN sales，原 customers_tables 的 SQL）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT c.*, s.user_info, s.project_info, s.time "
                    "FROM customers c "
                    "LEFT JOIN sales s ON c.phone_number = s.phone_number "
                    "                  AND c.recipient = s.recipient "
                    "WHERE c.state_follow IN (0, 1, 2, 3) "
                    "ORDER BY s.time DESC"
                )
                return list(await cursor.fetchall())

    async def query_page(self, page: int, page_size: int, state_follow=None,
                         recipient=None, search=None) -> tuple[int, list[dict]]:
        """CRM 客户分页查询（原 query_customers 的两条 SQL），返回 (总数, 行)。"""
        conditions = ["c.state_follow IN (0, 1, 2, 3, 5, 6)"]
        params: list = []

        if state_follow is not None:
            conditions.append("c.state_follow = %s")
            params.append(state_follow)

        if recipient:
            conditions.append(
                "EXISTS (SELECT 1 FROM customer_contacts cc "
                "WHERE cc.phone_number = c.phone_number AND cc.recipient = %s)"
            )
            params.append(recipient)

        if search:
            conditions.append("(c.phone_number LIKE %s OR c.pushname LIKE %s)")
            params.extend([f"%{search}%", f"%{search}%"])

        where_clause = " AND ".join(conditions)
        offset = (page - 1) * page_size
        sales_owner_join = (
            "AND s.recipient = %s" if recipient else "AND c.recipient = s.recipient"
        )

        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    f"SELECT COUNT(*) AS total FROM customers c WHERE {where_clause}",
                    params,
                )
                total_row = await cursor.fetchone()
                total_count = total_row["total"] if total_row else 0

                query_sql = f"""
                    SELECT c.*, s.user_info, s.project_info, s.time,
                           (SELECT COUNT(*) FROM business b WHERE b.pushname = c.pushname) AS business_count
                    FROM customers c
                    LEFT JOIN sales s ON c.phone_number = s.phone_number
                                      {sales_owner_join}
                    WHERE {where_clause}
                    ORDER BY s.time DESC
                    LIMIT %s OFFSET %s
                """
                query_params = ([recipient] if recipient else []) + params + [page_size, offset]
                await cursor.execute(query_sql, query_params)
                rows = list(await cursor.fetchall())

        return int(total_count or 0), rows

    async def query_public_page(self, page: int, page_size: int, search=None,
                                recipient=None) -> tuple[int, list[dict]]:
        """公海客户分页（state_follow=4，原 query_public_customers 的两条 SQL）。"""
        conditions = ["c.state_follow = 4"]
        params: list = []
        if recipient:
            conditions.append("c.recipient = %s")
            params.append(recipient)
        if search:
            conditions.append("(c.phone_number LIKE %s OR c.pushname LIKE %s)")
            params.extend([f"%{search}%", f"%{search}%"])

        where_clause = " AND ".join(conditions)
        offset = (page - 1) * page_size

        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    f"SELECT COUNT(*) AS total FROM customers c WHERE {where_clause}",
                    params,
                )
                total_row = await cursor.fetchone()
                total_count = total_row["total"] if total_row else 0

                query_sql = f"""
                    SELECT c.*,
                           (SELECT COUNT(*) FROM business b WHERE b.pushname = c.pushname) AS business_count
                    FROM customers c
                    WHERE {where_clause}
                    ORDER BY c.return_time DESC
                    LIMIT %s OFFSET %s
                """
                await cursor.execute(query_sql, params + [page_size, offset])
                rows = list(await cursor.fetchall())

        return int(total_count or 0), rows

    async def get_id_by_phone(self, phone_number: str) -> Optional[int]:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id FROM customers WHERE phone_number = %s LIMIT 1",
                    (phone_number,),
                )
                row = await cursor.fetchone()
                return int(row["id"]) if row else None

    async def exists_by_phone(self, phone_number: str) -> bool:
        return (await self.get_id_by_phone(phone_number)) is not None

    async def create(self, phone_number: str, recipient: str,
                     pushname: Optional[str] = None) -> int:
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                from repositories.crm_customer_write_repository import insert_customer
                cid = await insert_customer(cursor, phone_number, recipient, pushname)
                await connection.commit()
                return cid

    async def insert_legacy_new_client(self, phone_number: str) -> None:
        """向历史兼容表 new_client 插入一行（调用方依赖重复时抛错的语义）。"""
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                from repositories.crm_state_write_repository import ensure_new_client
                await ensure_new_client(cursor, phone_number)
                await connection.commit()

    async def insert_sync_userinfo(self, phone_number: str, name, email, company) -> str:
        """`/db/sync` 的客户同步写入（原 sync_userinfo 的 2 条 SQL）。

        先按 phone_number 查 customers：
          * 已存在且 recipient == 'Mike' → 原实现只计数、不写库，返回 "exists_mike"；
          * 已存在但 recipient 不是 Mike → 跳过，返回 "exists_other"；
          * 不存在 → INSERT（recipient='Mike'）并 commit，返回 "inserted"。
        只有 INSERT 分支 commit，与原实现的事务边界一致。
        """
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # 1. 先根据 phone_number 查询记录
                await cursor.execute(
                    "SELECT id, recipient FROM customers WHERE phone_number = %s",
                    (phone_number,)
                )
                existing_record = await cursor.fetchone()

                if existing_record:
                    if existing_record.get('recipient') == 'Mike':
                        return "exists_mike"
                    return "exists_other"

                # 2. 无记录，插入新记录，recipient 设为 'Mike'
                from repositories.crm_customer_write_repository import insert_sync_customer
                await insert_sync_customer(cursor, phone_number, name, email, company, 'Mike')
                await connection.commit()
                return "inserted"

    async def update_with_sales(self, customer_id: int, customer_updates: dict,
                                sales_updates: dict) -> None:
        """同一事务内更新 customers 与 sales（原 update_customer 的两条 UPDATE）。

        customers 先按 id 更新；sales 通过刚查到的 phone_number 关联更新；
        两条写与一次 commit 必须在同一个连接里完成。
        记录不存在时抛 404（与旧实现一致）。
        """
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT phone_number FROM customers WHERE id = %s", (customer_id,))
                result = await cursor.fetchone()

                if not result:
                    raise EntityNotFoundError(
                        "客户", customer_id,
                        f"未找到 id={customer_id} 的客户记录")

                phone_number = result["phone_number"]

                if customer_updates:
                    from repositories.crm_customer_write_repository import update_by_id
                    await update_by_id(cursor, customer_id, customer_updates)

                if sales_updates:
                    from repositories.crm_sales_write_repository import update_fields_by_phone
                    await update_fields_by_phone(cursor, phone_number, sales_updates)

                await connection.commit()

    async def update_public(self, customer_id: int, updates: dict) -> str:
        """更新公海客户（原 update_public_customer 的 UPDATE + 存在性查询）。

        返回 "updated" / "unchanged"；记录不存在时抛 404（affected=0 也可能是原值未变）。
        """
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                values = list(updates.values())
                values.append(customer_id)

                # customers 表没有 time 列，不能再写 time = time（会报 1054）
                from repositories.crm_customer_write_repository import update_by_id
                affected = await update_by_id(cursor, customer_id, updates)
                await connection.commit()

                if affected > 0:
                    return "updated"

                # affected=0 也可能是「提交的值和原值一样」，先确认记录是否存在
                await cursor.execute(
                    "SELECT id FROM customers WHERE id = %s", (customer_id,))
                if await cursor.fetchone():
                    return "unchanged"
                raise EntityNotFoundError(
                    "公海客户", customer_id,
                    f"未找到 id={customer_id} 的公海客户记录")

    async def set_emoji(self, phone_number: str) -> int:
        """写入 new_client.business_card = 'human'（原 set_client_emoji 的 SQL）。

        返回 affected_rows：插入 1、更新 2、未变化 0。
        """
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # 使用 INSERT ... ON DUPLICATE KEY UPDATE 实现原子操作
                # phone_number 有 UNIQUE 索引 (uk_phone)，完美支持
                from repositories.crm_state_write_repository import upsert_business_card_required
                affected_rows = await upsert_business_card_required(
                    cursor, phone_number, 'human')
                await connection.commit()
                return affected_rows

    async def update_pushname_if_owner(self, phone_number: str, pushname: Optional[str],
                                       recipient: str) -> tuple[str, Optional[str]]:
        """负责人一致时更新 customers.pushname（原 update_customer_pushname 的 SQL）。

        返回 (status, existing_recipient)：
          status = "updated" | "mismatch" | "missing"。
        只有 updated 分支会 commit（与旧实现一致）。
        """
        async with self._connect() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT recipient FROM customers WHERE phone_number = %s",
                    (phone_number,),
                )
                customer = await cursor.fetchone()

                if not customer:
                    return "missing", None

                existing_recipient = customer.get("recipient")
                if existing_recipient == recipient:
                    from repositories.crm_customer_write_repository import set_pushname_by_recipient
                    await set_pushname_by_recipient(cursor, phone_number, recipient, pushname)
                    await connection.commit()
                    return "updated", existing_recipient

                return "mismatch", existing_recipient
