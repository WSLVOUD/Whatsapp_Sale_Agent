"""Phase 26 · Agent 注册契约与运行时注册表。

不改变 Agent 名称、Prompt、Tool、选择规则；只把“具体实例”依赖
改成可注册的 provider，默认 provider 仍然返回原 Agent。
"""
from __future__ import annotations

from typing import Callable, Dict, Optional, Protocol, runtime_checkable

MODE_TURING = "turing"
MODE_FOLLOWUP = "followup"
MODE_POST_DEAL = "post_deal"
VALID_MODES = (MODE_TURING, MODE_FOLLOWUP, MODE_POST_DEAL)


@runtime_checkable
class AgentProtocol(Protocol):
    name: str


AgentProvider = Callable[[], AgentProtocol]

_registry: Dict[str, AgentProvider] = {}
_chain_defaults: Dict[str, AgentProvider] = {}
_builtin_provider: Optional[Callable[[str, str], AgentProtocol]] = None


def set_builtin_provider(provider: Callable[[str, str], AgentProtocol]) -> None:
    """组合根注册内置 Agent provider；Registry 本身不导入具体 Agent。"""
    global _builtin_provider
    if not callable(provider):
        raise TypeError("provider must be callable")
    _builtin_provider = provider


def register_agent(mode: str, provider: AgentProvider) -> None:
    if mode not in VALID_MODES:
        raise ValueError(f"unknown agent mode: {mode}")
    if not callable(provider):
        raise TypeError("provider must be callable")
    _registry[mode] = provider


def register_chain_default(chain: str, provider: AgentProvider) -> None:
    if not callable(provider):
        raise TypeError("provider must be callable")
    _chain_defaults[chain] = provider


def _builtin(mode: str, chain: str) -> AgentProtocol:
    if _builtin_provider is None:
        raise RuntimeError("builtin agent provider is not configured")
    return _builtin_provider(mode, chain)


def _resolve(mode: str, chain: str) -> AgentProtocol:
    provider = _registry.get(mode)
    if provider is not None:
        return provider()
    provider = _chain_defaults.get(chain)
    if provider is not None:
        return provider()
    return _builtin(mode, chain)


def default_agent(chain: str = "main"):
    return _resolve(MODE_TURING, chain)


def agent_for_mode(mode: str, chain: str = "main"):
    target = mode if mode in VALID_MODES else MODE_TURING
    return _resolve(target, chain)


def agent_names() -> dict:
    return {
        MODE_TURING: _resolve(MODE_TURING, "main").name,
        MODE_FOLLOWUP: _resolve(MODE_FOLLOWUP, "main").name,
        MODE_POST_DEAL: _resolve(MODE_POST_DEAL, "main").name,
    }


def reset_registry() -> None:
    _registry.clear()
    _chain_defaults.clear()
