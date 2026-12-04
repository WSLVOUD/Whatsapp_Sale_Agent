"""Phase 31 · 阶段 2：AgentRuntime 应用服务（构造注入 Port）。

用法：
    runtime = AgentRuntime(RuntimePorts(state_port=..., model_port=...))
    await runtime.call_sales(body)

依赖在构造时显式传入；请求执行期间通过 ContextVar 生效。
"""
from __future__ import annotations

from agent_runtime.ports_bundle import RuntimePorts


class AgentRuntime:
    def __init__(self, ports: RuntimePorts):
        if ports is None:
            raise ValueError("AgentRuntime requires RuntimePorts (no silent fallback)")
        missing = [name for name in (
            "state_port", "model_port", "tool_port", "agent_port",
            "post_deal_port", "reliability_port", "flow_port", "metrics_port")
            if getattr(ports, name, None) is None]
        if missing:
            raise ValueError(f"AgentRuntime missing ports: {missing}")
        self._ports = ports

    @property
    def ports(self) -> RuntimePorts:
        return self._ports

    async def call_sales(self, body):
        from agent_runtime.executor import impl_call_sales
        return await impl_call_sales(body, ports=self._ports)

    async def suggestions(self, body):
        from agent_runtime.executor import impl_suggestions_post
        return await impl_suggestions_post(body, ports=self._ports)

    # 生命周期占位：由调用方负责连接池/任务的启停
    async def startup(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None
