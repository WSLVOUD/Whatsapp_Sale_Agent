"""Application 层的事务端口（Phase 34.9）。

Application 只依赖该协议，不依赖 aiomysql / dbmysql 具体实现。
具体实现见 `dbmysql/unit_of_work.py`。
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class UnitOfWorkPort(Protocol):
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
    def cursor(self, *args: Any, **kwargs: Any) -> Any: ...
