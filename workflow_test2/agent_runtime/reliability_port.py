"""Phase 30：AI 运行幂等端口（隔离 dbmysql 依赖）。"""
from __future__ import annotations

from agent_runtime.ports import ReliabilityPortProtocol


class ReliabilityPort(ReliabilityPortProtocol):
    async def begin_run(self, phone, recipient, trigger_hint=""):
        from dbmysql.ai_reliability import begin_run
        return await begin_run(phone, recipient, trigger_hint=trigger_hint)

    async def finish_run(self, key, success, reason="", token=None):
        from dbmysql.ai_reliability import finish_run
        return await finish_run(key, success, reason, token=token)
