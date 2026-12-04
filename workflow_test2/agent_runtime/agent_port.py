"""Phase 29：Agent Runtime 的 Agent 抽象端口。

Executor 只通过此端口获取 Agent，不直接 import 具体 Agent 模块。
具体 Agent 由 `agents_team.bootstrap` 在组合根注册。
"""
from __future__ import annotations

from typing import Any


class AgentPort:
    def _ensure_bootstrap(self) -> None:
        import agents_team.bootstrap  # noqa: F401

    def manager(self) -> Any:
        self._ensure_bootstrap()
        from agents_team.agent_registry import default_agent
        return default_agent()

    def post_deal(self) -> Any:
        self._ensure_bootstrap()
        from agents_team.agent_registry import agent_for_mode
        return agent_for_mode("post_deal")

    def followup(self) -> Any:
        self._ensure_bootstrap()
        from agents_team.agent_registry import agent_for_mode
        return agent_for_mode("followup")

    def malice(self) -> Any:
        self._ensure_bootstrap()
        from agents_team.bootstrap import malice_agent
        return malice_agent()

    async def by_state(self, input_text: str, recipient: str = "") -> Any:
        from agent_runtime.routing import pick_agent_by_state
        return await pick_agent_by_state(input_text, recipient=recipient)
