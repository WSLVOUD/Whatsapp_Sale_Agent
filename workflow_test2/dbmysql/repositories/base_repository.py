"""公共数据访问能力：统一从 caozuo 的连接池取连接。

不在这里新建连接池：`get_db_connection` 延迟导入 `dbmysql.caozuo`，
避免 caozuo 与 repositories 的循环导入，同时保证全系统仍只有一个池。
"""
from contextlib import asynccontextmanager


@asynccontextmanager
async def db():
    from dbmysql.connection import get_db_connection
    async with get_db_connection() as conn:
        yield conn


B1_READ_FUNCTIONS = (
    "get_client_by_phone",
    "get_card",
    "get_user_info_by_phone",
    "get_contact_name",
    "query_customers",
)
