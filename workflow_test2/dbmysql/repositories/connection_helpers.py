"""Phase 31 · 连接生命周期入口（服务适配层可依赖）。

只转发连接/游标类型，不包含业务 SQL；让事务编排型服务无需直接依赖
`dbmysql.caozuo` / `aiomysql` 低层模块。
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from aiomysql import DictCursor  # noqa: F401
from dbmysql.connection import get_db_connection

__all__ = ["get_db_connection", "get_autocommit_connection",
           "open_autocommit_connection", "DictCursor"]


@asynccontextmanager
async def get_autocommit_connection():
    """从统一连接池取连接，并保持调用方原有的 autocommit=True 语义。

    进入时开启 autocommit，退出时恢复 0 再归还连接池，避免污染其他请求。
    """
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET autocommit=1")
        try:
            yield conn
        finally:
            try:
                async with conn.cursor() as cur:
                    await cur.execute("SET autocommit=0")
            except Exception:
                pass


async def open_autocommit_connection():
    """为仍需独立连接的旧服务提供统一构造点。

    行为与原 `aiomysql.connect(..., autocommit=True)` 一致，配置统一来自 Settings。
    新代码应优先使用 `get_autocommit_connection()`（连接池）。
    """
    import aiomysql
    from config.settings import load_settings

    s = load_settings().database
    return await aiomysql.connect(
        host=s.host, port=s.port, db=s.name,
        user=s.user, password=s.password, charset="utf8mb4",
        autocommit=True, init_command="SET time_zone = '+08:00'")
