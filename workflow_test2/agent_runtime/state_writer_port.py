"""Phase 31：状态写入 Port（纯协议，不含任何具体实现）。

具体 DB 写入只能在 `state_writer_adapter.StateWriterAdapter` 中完成，
由 Runtime 容器（dependencies）构造并注入。
"""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class StateWriterPort(Protocol):
    async def set_ai_state(self, phone: str, value: int,
                           recipient: Optional[str] = None) -> None: ...

    async def set_agent_mode(self, phone: str, value: str,
                             recipient: Optional[str] = None) -> None: ...
