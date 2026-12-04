"""Phase 31：状态写入 Infrastructure Adapter。

唯一允许直接触碰 `dbmysql.caozuo` 的状态写入实现。
"""
from __future__ import annotations


class StateWriterAdapter:
    async def set_ai_state(self, phone: str, value: int, recipient=None) -> None:
        from dbmysql import caozuo
        await caozuo.set_ai_state(phone, int(value), recipient)

    async def set_agent_mode(self, phone: str, value: str, recipient=None) -> None:
        from dbmysql import caozuo
        await caozuo.set_agent_mode(phone, str(value), recipient)
