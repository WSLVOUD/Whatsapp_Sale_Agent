"""Phase 28 · CRM 状态读取端口。

Router/Runtime 通过端口读取状态，不直接绑定具体 CRM State Service；
端口内部仍委托现有 CrmStateService，行为不变。
"""
from __future__ import annotations

from typing import Optional


class CrmStatePort:
    def __init__(self, service=None, *, client=None, mode=""):
        self._service = service
        self._client = client
        self._mode = mode

    def _get(self):
        if self._service is None:
            from services.crm_state_service import CrmStateService
            self._service = CrmStateService(client=self._client, mode=self._mode)
        return self._service

    async def agent_mode(self, phone: str, recipient: str = "") -> Optional[str]:
        return await self._get().agent_mode(phone, recipient)

    async def ai_state(self, phone: str, recipient: str = ""):
        return await self._get().ai_state(phone, recipient)

    async def takeover(self, phone: str, recipient: str = ""):
        return await self._get().takeover(phone, recipient)
