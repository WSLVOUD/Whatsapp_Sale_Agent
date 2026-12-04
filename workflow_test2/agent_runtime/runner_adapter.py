"""Phase 30：Runner Infrastructure Adapter。"""
from __future__ import annotations

from typing import Any


class RunnerAdapter:
    async def run(self, starting_agent: Any, input: Any, **kwargs: Any) -> Any:
        from agents import Runner
        return await Runner.run(
            starting_agent=starting_agent, input=input, **kwargs)
