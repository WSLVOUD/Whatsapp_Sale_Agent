"""Phase 32 · 阶段 2：运行时 Port 集合（必需依赖，不允许 None）。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimePorts:
    state_port: object
    model_port: object
    tool_port: object
    agent_port: object
    post_deal_port: object
    reliability_port: object
    flow_port: object
    metrics_port: object

    def get(self, name: str):
        value = getattr(self, name, None)
        if value is None:
            raise ValueError(f"runtime port missing: {name}")
        return value
