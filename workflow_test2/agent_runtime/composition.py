"""Phase 32 · Composition Root + 生命周期。"""
from __future__ import annotations

from agent_runtime.ports_bundle import RuntimePorts

_REQUIRED = ("state_port", "model_port", "tool_port", "agent_port",
             "post_deal_port", "reliability_port", "flow_port", "metrics_port")

# Phase 34.7：多实例部署显式开启「每实例独立 Port」。
# 默认关闭 = 保持进程级单例（既有生产行为）；开启后，每个 CompositionRoot
# 都会拿到全新的 Port 实例，不再共享 `dependencies` 的模块级缓存。
# 配置来源：config.settings RuntimeSettings.isolated_ports（环境变量
# `RUNTIME_ISOLATED_PORTS`），业务代码不直接读环境变量。
ISOLATED_PORTS_ENV = "RUNTIME_ISOLATED_PORTS"


def _settings_isolated() -> bool:
    try:
        from config.settings import load_settings
        return bool(load_settings().runtime.isolated_ports)
    except Exception:
        return False


def build_ports(install_global: bool = True, fresh: bool = False) -> RuntimePorts:
    """创建一套 Runtime Ports。

    Phase 34.7：
      - `install_global=False` 时不写全局容器，用于多 Runtime 实例/测试；
      - `fresh=True` 时每个 Port 都是新实例（不共享进程级单例）；
      - 默认两种都是 False/True 的旧行为，保证生产兼容。
    """
    from agent_runtime import dependencies
    from agent_runtime.tool_port import ToolPort
    from agent_runtime import container
    from agents_team.tool_bootstrap import register_tools

    pick = (lambda create, get: create()) if fresh else (lambda create, get: get())
    tool_port = ToolPort()
    register_tools(tool_port)
    if install_global:
        container.set_tool_port(tool_port)
    return RuntimePorts(
        state_port=pick(dependencies.create_state_port, dependencies.get_state_port),
        model_port=pick(dependencies.create_model_port, dependencies.get_model_port),
        tool_port=tool_port,
        agent_port=pick(dependencies.create_agent_port, dependencies.get_agent_port),
        post_deal_port=pick(dependencies.create_post_deal_port,
                            dependencies.get_post_deal_port),
        reliability_port=pick(dependencies.create_reliability_port,
                              dependencies.get_reliability_port),
        flow_port=pick(dependencies.create_flow_port, dependencies.get_flow_port),
        metrics_port=pick(dependencies.create_metrics_port,
                          dependencies.get_metrics_port),
    )


class CompositionRoot:
    """唯一装配点；负责创建、复用与关闭 Runtime 资源。

    `isolated`：
      * None（默认）→ 读环境变量 `RUNTIME_ISOLATED_PORTS`（未设置即旧行为）；
      * True → 本次装配使用全新 Port（多实例安全）；
      * False → 强制复用进程级单例。
    无论哪种，`install_global_tool_port=False` 都意味着「不写全局容器」。
    """

    def __init__(self, port_factory=None, *, install_global_tool_port: bool = True,
                 isolated: bool | None = None):
        self._external_factory = port_factory
        self._install_global = install_global_tool_port
        self._isolated = isolated
        self._ports: RuntimePorts | None = None
        self._closed = False

    def _factory(self) -> RuntimePorts:
        if self._external_factory is not None:
            return self._external_factory()
        isolated = self._isolated
        if isolated is None:
            isolated = _settings_isolated()
        if not self._install_global:
            # 隔离根默认使用全新 Port，避免两个 Runtime 共享进程级单例。
            isolated = True
        return build_ports(install_global=self._install_global, fresh=isolated)

    def ports(self) -> RuntimePorts:
        if self._closed:
            raise RuntimeError("composition root is closed")
        if self._ports is None:
            ports = self._factory()
            missing = [n for n in _REQUIRED if getattr(ports, n, None) is None]
            if missing:
                raise ValueError(f"composition root missing ports: {missing}")
            self._ports = ports
        return self._ports

    def runtime(self):
        from agent_runtime.runtime import AgentRuntime
        return AgentRuntime(self.ports())

    def close(self, reset_runtime: bool = True) -> None:
        self._ports = None
        self._closed = True
        if reset_runtime:
            from agent_runtime import dependencies
            dependencies.reset()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
