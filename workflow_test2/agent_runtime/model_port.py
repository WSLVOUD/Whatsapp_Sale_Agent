"""Phase 29：Agent Runtime 模型端口。

统一超时和错误结构；具体 Runner/模型实现由端口内部适配。
"""
from __future__ import annotations

import asyncio
import os
from typing import Any

from agent_runtime.ports import ModelPortProtocol


class ModelPort(ModelPortProtocol):
    def __init__(self, runner, settings=None) -> None:
        # Phase 31：Runner 由容器注入；缺失时显式失败，不再自行构造。
        if runner is None:
            raise ValueError("ModelPort requires a runner adapter")
        self.last_usage = None
        self.last_attempts = 0
        self._runner = runner
        self._settings = settings

    def _cfg(self):
        if self._settings is not None:
            return self._settings.model
        from config.settings import load_settings
        return load_settings().model

    def selected_model(self) -> str:
        return self._cfg().model

    async def run(self, starting_agent: Any, input: Any, **kwargs: Any) -> Any:
        cfg = self._cfg()
        if cfg.model:
            try:
                starting_agent = starting_agent.clone(model=cfg.model)
            except Exception:
                pass
        attempts = max(0, int(cfg.retries)) + 1
        last_error = None
        for attempt in range(1, attempts + 1):
            self.last_attempts = attempt
            call = self._runner.run(starting_agent=starting_agent, input=input, **kwargs)
            try:
                if cfg.timeout_seconds > 0:
                    result = await asyncio.wait_for(call, timeout=cfg.timeout_seconds)
                else:
                    result = await call
                self.last_usage = getattr(result, "usage", None)
                return result
            except asyncio.TimeoutError as e:
                last_error = e
                if attempt >= attempts:
                    raise
        raise last_error
