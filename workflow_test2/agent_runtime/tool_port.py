"""Phase 29：Tool 访问端口。

Agent/Runtime 通过端口取得工具，不直接依赖具体 HTTP/DB/Provider 实现；
具体工具由组合根注册。
"""
from __future__ import annotations

from typing import Any, Dict

from agent_runtime.ports import ToolPortProtocol


class ToolPort(ToolPortProtocol):
    def __init__(self) -> None:
        self._tools: Dict[str, Any] = {}

    def register(self, name: str, tool: Any) -> None:
        if not name:
            raise ValueError("tool name required")
        self._tools[name] = tool

    def get(self, name: str) -> Any:
        if name not in self._tools:
            raise KeyError(f"tool not registered: {name}")
        return self._tools[name]

    def names(self):
        return sorted(self._tools)
