"""Phase 31 · 阶段 2：请求级 Port 注入上下文。

入口可显式传入 RuntimePorts；请求期间依赖解析优先使用注入值，
不再回退模块内部单例。用 ContextVar 保证并发请求隔离。
"""
from __future__ import annotations

import contextvars
from typing import Optional

from agent_runtime.ports_bundle import RuntimePorts

_ports: contextvars.ContextVar[Optional[RuntimePorts]] = contextvars.ContextVar(
    "phase31_runtime_ports", default=None)


def bind(ports: RuntimePorts):
    return _ports.set(ports)


def reset(token) -> None:
    _ports.reset(token)


def current() -> Optional[RuntimePorts]:
    return _ports.get()
