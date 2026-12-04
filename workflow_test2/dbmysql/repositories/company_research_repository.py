"""Phase 31 · Company Research 数据访问门面（从 services 迁入）。

只把 `company_research_service` 对 `dbmysql.caozuo` 的直接依赖收口到本模块；
不改变 SQL、缓存 Key、字段或返回结构。
"""
import aiomysql

from dbmysql.caozuo import (  # noqa: F401
    get_company_research,
    save_company_research,
    query_customers,
    get_contact_name,
)


async def get_customer_country(phone: str) -> str:
    """只读客户国家；失败返回空串，不改变调研主流程。"""
    from dbmysql.connection import get_db_connection
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT country FROM customers WHERE phone_number = %s LIMIT 1",
                (phone,))
            row = await cur.fetchone()
            return str((row or {}).get("country") or "").strip()


__all__ = [
    "get_company_research", "save_company_research", "query_customers",
    "get_contact_name", "get_customer_country",
]
