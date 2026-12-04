"""Unit of Work（Phase 34.9）：一个用例一个事务边界。

规则：
  - `async with UnitOfWork() as uow:` 取得连接与事务；
  - 成功路径显式 `await uow.commit()`，且只允许提交一次；
  - 异常 / 未提交退出 → 自动 rollback；
  - `commit()` 在 rollback 之后调用会抛错（防止"回滚后又提交"）；
  - 连接通过 `get_db_connection` 获取并归还连接池，不自行建池。

用法：

    async with UnitOfWork() as uow:
        async with uow.cursor(aiomysql.DictCursor) as cur:
            await repository.write(cur, ...)
        await uow.commit()
"""
from __future__ import annotations

from typing import Any, Callable, Optional


class UnitOfWork:
    def __init__(self, connection_factory: Optional[Callable[[], Any]] = None,
                 begin: bool = False):
        self._factory = connection_factory
        self._begin = begin
        self._cm = None
        self.conn = None
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def _connection_factory(self):
        if self._factory is not None:
            return self._factory
        from dbmysql.connection import get_db_connection
        return get_db_connection

    async def __aenter__(self) -> "UnitOfWork":
        self._cm = self._connection_factory()()
        self.conn = await self._cm.__aenter__()
        # 自动提交连接需要显式开启事务；普通连接已处于事务模式，无需 begin。
        if self._begin and hasattr(self.conn, "begin"):
            await self.conn.begin()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        try:
            if exc_type is not None:
                await self.rollback()
            elif not self.committed and not self.rolled_back:
                # 没有显式提交 = 事务未完成，回滚避免部分写入
                await self.rollback()
        finally:
            self.closed = True
            await self._cm.__aexit__(exc_type, exc, tb)
        return False

    def cursor(self, *args, **kwargs):
        if self.conn is None:
            raise RuntimeError("UnitOfWork is not entered")
        return self.conn.cursor(*args, **kwargs)

    async def commit(self) -> None:
        if self.committed:
            raise RuntimeError("transaction already committed")
        if self.rolled_back:
            raise RuntimeError("cannot commit after rollback")
        await self.conn.commit()
        self.committed = True

    async def rollback(self) -> None:
        if self.committed:
            return
        if self.rolled_back:
            return
        await self.conn.rollback()
        self.rolled_back = True


class UnitOfWorkFactory:
    """便于注入：`uow_factory=UnitOfWorkFactory(conn_factory)`。"""

    def __init__(self, connection_factory: Optional[Callable[[], Any]] = None,
                 begin: bool = False):
        self._connection_factory = connection_factory
        self._begin = begin

    def __call__(self) -> UnitOfWork:
        return UnitOfWork(self._connection_factory, begin=self._begin)


class _ExistingConnection:
    """把调用方已持有的连接包装成上下文管理器（不打开、也不关闭连接）。"""

    def __init__(self, conn: Any):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


def borrowed(conn: Any, begin: bool = False) -> UnitOfWork:
    """把已建立好的连接纳入事务边界。

    用于自建连接的 CLI 脚本（例如批量回填）：脚本自己负责连接生命周期，
    这里只借用它来做「一批 = 一个事务」的提交/回滚。
    """
    return UnitOfWork(lambda: _ExistingConnection(conn), begin=begin)
