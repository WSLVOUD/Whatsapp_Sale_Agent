"""Agent Runtime 异常。"""


class AgentRuntimeError(RuntimeError):
    """Runtime 基类异常。"""


class AgentExecutionError(AgentRuntimeError):
    """Agent 执行失败。"""


class AgentDependencyError(AgentRuntimeError):
    """依赖不可用（CRM/发送服务等）。"""
