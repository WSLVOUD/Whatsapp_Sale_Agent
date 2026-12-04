"""Phase 32：ToolPort 注册表（由 CompositionRoot 创建，不再惰性自建）。"""
from __future__ import annotations

_tool_port = None


def set_tool_port(port) -> None:
    global _tool_port
    if port is None:
        raise ValueError("tool port required")
    _tool_port = port


def get_tool_port():
    global _tool_port
    if _tool_port is None:
        from agent_runtime.tool_port import ToolPort
        _tool_port = ToolPort()
    return _tool_port


def reset() -> None:
    global _tool_port
    _tool_port = None
