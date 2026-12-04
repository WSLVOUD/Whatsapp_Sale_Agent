"""Phase 25 · 6003 连接池提供者。

单独模块，避免 `dbmysql.caozuo` 与 Repository 之间的循环导入。
业务逻辑仍在 `caozuo`/Repository；本模块只负责连接池生命周期。

Phase 34：按事件循环缓存连接池。
视频/IFP 等同步路径会用 run_coro_sync 在子线程里新建事件循环，
复用主循环的 aiomysql 池会触发 "Future attached to a different loop"，
导致 AI 状态查询 fail-closed、媒体被拒。这里为每个 loop 建独立池。
"""
import os
import sys
from contextlib import asynccontextmanager

import aiomysql
from dotenv import load_dotenv

_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _APP not in sys.path:
    sys.path.insert(0, _APP)
_REPO = os.path.dirname(_APP)
if _REPO not in sys.path:
    sys.path.append(_REPO)

db_pool = None
_pools: dict = {}


async def _create_pool():
    from config.settings import load_settings
    s = load_settings()
    if not s.database.name:
        raise RuntimeError("database settings missing (fail-closed)")
    return await aiomysql.create_pool(
        host=s.database.host,
        port=s.database.port,
        db=s.database.name,
        user=s.database.user,
        password=s.database.password,
        charset="utf8mb4",
        minsize=1,
        maxsize=12,
        pool_recycle=7200,
        autocommit=False,
        init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
        connect_timeout=10,
        echo=False,
    )


async def _pool_for_current_loop():
    import asyncio

    global db_pool
    loop = asyncio.get_running_loop()
    key = id(loop)
    pool = _pools.get(key)
    if pool is not None and not pool.closed:
        db_pool = pool
        return pool
    pool = await _create_pool()
    _pools[key] = pool
    db_pool = pool
    print(f"数据库连接池已就绪（loop={key}）")
    return pool


async def init_db_pool():
    """应用启动时初始化连接池（按当前事件循环）。"""
    load_dotenv()
    await _pool_for_current_loop()


async def close_db_pool():
    """应用关闭时释放所有事件循环的连接池。"""
    global db_pool
    for key, pool in list(_pools.items()):
        try:
            pool.close()
            await pool.wait_closed()
        except Exception:
            pass
        _pools.pop(key, None)
    db_pool = None
    print("数据库连接池已关闭")


@asynccontextmanager
async def get_db_connection():
    """获取数据库连接（按当前事件循环选择连接池）。"""
    pool = await _pool_for_current_loop()
    async with pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("SET time_zone = '+08:00'")
        yield connection
