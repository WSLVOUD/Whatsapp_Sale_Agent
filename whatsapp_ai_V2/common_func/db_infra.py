"""6001 · 数据库基础设施（连接池与连接获取的唯一实现）。

Phase 21 §5.1/§5.2：

* 连接池不再定义在历史大文件 ``common_func/client_data.py``，而是集中在这里；
* Repository 只依赖本模块，不再反向依赖 ``client_data``；
* 提供可注入的连接工厂（``set_connection_factory``），供单元测试替换连接；
* ``client_data`` 保留同名兼容入口（re-export），旧调用方无需改动。

注意：连接归还前统一 ``rollback``（沿用原实现），避免未提交事务回到池中占锁。
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Awaitable, Callable, Optional

import aiomysql
from dotenv import load_dotenv


db_pool: Optional[aiomysql.Pool] = None

# 测试/上层可替换的连接工厂；None 表示使用连接池实现。
_connection_factory: Optional[Callable[[], object]] = None

# Schema 初始化回调：由 client_data 在 import 时注册（避免 db_infra 反向 import
# client_data 形成新的循环依赖）。
_schema_initializer: Optional[Callable[[], Awaitable[None]]] = None


def register_schema_initializer(initializer: Optional[Callable[[], Awaitable[None]]]) -> None:
    global _schema_initializer
    _schema_initializer = initializer


async def init_db_pool() -> None:
    """应用启动时初始化连接池（幂等：已初始化则直接返回）。"""
    global db_pool
    if db_pool is not None:
        return
    db_pool = await aiomysql.create_pool(
        host=os.environ["WHATSAPP_DB_HOST"],
        port=int(os.environ["WHATSAPP_DB_PORT"]),
        db=os.environ["WHATSAPP_DB_NAME"],
        user=os.environ["WHATSAPP_DB_USER"],
        password=os.environ["WHATSAPP_DB_PASSWORD"],
        charset="utf8mb4",
        minsize=2,
        maxsize=20,
        pool_recycle=7200,
        autocommit=False,
        init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
        connect_timeout=10,
        echo=False,
    )
    print("数据库连接池初始化成功")

    # 兼容：建表/回填逻辑仍在 client_data（历史兼容入口），由它注册回调，
    # 此处只负责调用，避免 db_infra 反向依赖 client_data。
    if _schema_initializer is not None:
        await _schema_initializer()


async def close_db_pool() -> None:
    """应用关闭时释放连接池。"""
    global db_pool
    if db_pool:
        db_pool.close()
        await db_pool.wait_closed()
        db_pool = None
        print("数据库连接池已关闭")


def set_connection_factory(factory: Optional[Callable[[], object]]) -> None:
    """注入连接工厂（测试用）；传 None 恢复正常连接池。"""
    global _connection_factory
    _connection_factory = factory


def get_connection_factory() -> Callable:
    return _connection_factory or get_db_connection


@asynccontextmanager
async def get_db_connection():
    """获取数据库连接（使用连接池；测试可替换工厂）。

    ⚠️ 归还前一定 rollback：未提交事务跟着连接回到池里会长期占行锁。
    """
    if _connection_factory is not None:
        async with _connection_factory() as connection:
            yield connection
        return

    if db_pool is None:
        raise RuntimeError("数据库连接池尚未初始化")

    async with db_pool.acquire() as connection:
        try:
            async with connection.cursor() as cursor:
                await cursor.execute("SET time_zone = '+08:00'")
            yield connection
        finally:
            try:
                await connection.rollback()
            except Exception as exc:  # noqa: BLE001
                print(f"[pool] 归还连接前 rollback 失败（忽略）: {exc}")
