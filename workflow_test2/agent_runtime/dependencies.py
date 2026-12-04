"""Runtime 依赖注入。

Phase 31：模块级缓存 + override + runtime_context 注入。
Phase 34.7：新增 `create_*_port()`（每次返回新实例），供隔离的 Runtime 实例使用；
`get_*_port()` 仍返回进程级单例，保持既有生产行为。
"""

_state_port = None
_model_port = None
_agent_port = None
_post_deal_port = None
_reliability_port = None
_flow_port = None
_metrics_port = None
# Phase 31：显式的测试/替换注入点（不修改模块内部全局变量）
_overrides = {}


def override(name: str, instance) -> None:
    """替换任一 Port 实现（测试 Fake 注入）。name 见 get_* 函数。"""
    if not name:
        raise ValueError("override name required")
    _overrides[name] = instance


def clear_overrides() -> None:
    _overrides.clear()


def _resolve(name: str, factory):
    if name in _overrides:
        return _overrides[name]
    return factory()


def get_tool_port():
    # Tool 注册表放在独立容器模块，避免与 agent_port/bootstrap 形成导入环。
    from agent_runtime.container import get_tool_port as _get
    return _get()


# ---------------- 每次新建（多 Runtime 隔离） ----------------

def create_flow_port():
    from agent_runtime.flow_port import FlowPort
    return FlowPort()


def create_metrics_port():
    from agent_runtime.metrics_port import MetricsPort
    return MetricsPort()


def create_reliability_port():
    from agent_runtime.reliability_port import ReliabilityPort
    return ReliabilityPort()


def create_post_deal_port():
    from agent_runtime.post_deal_port import PostDealPort
    return PostDealPort()


def create_agent_port():
    from agent_runtime.agent_port import AgentPort
    return AgentPort()


def create_state_port():
    from agent_runtime.state_port import StatePort
    from agent_runtime.state_adapter import StateAdapter
    from agent_runtime.state_writer_adapter import StateWriterAdapter
    from services.agent_data_service import AgentDataService
    from services.customer_owner_service import CustomerOwnerService
    from services.crm_state_port import CrmStatePort
    from services.followup_service import FollowupService
    adapter = StateAdapter(
        data_service=AgentDataService(),
        owner_service=CustomerOwnerService(),
        crm_port=CrmStatePort(),
        followup_service=FollowupService(),
    )
    return StatePort(adapter=adapter, writer=StateWriterAdapter())


def create_model_port():
    from agent_runtime.model_port import ModelPort
    from agent_runtime.runner_adapter import RunnerAdapter
    return ModelPort(runner=RunnerAdapter())


# ---------------- 进程级单例（既有行为） ----------------

def get_flow_port():
    global _flow_port
    if _flow_port is None:
        _flow_port = create_flow_port()
    return _flow_port


def get_metrics_port():
    global _metrics_port
    if _metrics_port is None:
        _metrics_port = create_metrics_port()
    return _metrics_port


def get_reliability_port():
    global _reliability_port
    if _reliability_port is None:
        _reliability_port = create_reliability_port()
    return _reliability_port


def get_post_deal_port():
    global _post_deal_port
    if _post_deal_port is None:
        _post_deal_port = create_post_deal_port()
    return _post_deal_port


def get_agent_port():
    global _agent_port
    if _agent_port is None:
        _agent_port = create_agent_port()
    return _agent_port


def get_state_port():
    global _state_port
    if _state_port is None:
        _state_port = create_state_port()
    return _state_port


def get_model_port():
    global _model_port
    if _model_port is None:
        _model_port = create_model_port()
    return _model_port


def reset() -> None:
    global _state_port, _model_port, _agent_port, _post_deal_port, _reliability_port, _flow_port, _metrics_port
    _state_port = None
    _model_port = None
    _agent_port = None
    _post_deal_port = None
    _reliability_port = None
    _flow_port = None
    _metrics_port = None
    from agent_runtime.container import reset as _reset_tools
    _reset_tools()
    _overrides.clear()


# Phase 31：统一把 getter 包装为「优先返回 override」。
def _wrap(name: str, factory):
    def _get():
        if name in _overrides:
            return _overrides[name]
        # Phase 31：入口显式注入的 Port 优先于模块内单例。
        try:
            from agent_runtime import runtime_context
            ports = runtime_context.current()
            if ports is not None:
                injected = ports.get(name)
                if injected is not None:
                    return injected
        except Exception:
            pass
        return factory()
    return _get


get_tool_port = _wrap("tool_port", get_tool_port)
get_flow_port = _wrap("flow_port", get_flow_port)
get_metrics_port = _wrap("metrics_port", get_metrics_port)
get_reliability_port = _wrap("reliability_port", get_reliability_port)
get_post_deal_port = _wrap("post_deal_port", get_post_deal_port)
get_agent_port = _wrap("agent_port", get_agent_port)
get_state_port = _wrap("state_port", get_state_port)
get_model_port = _wrap("model_port", get_model_port)
