"""Phase 32 · StatePort Infrastructure Adapter（依赖构造注入）。"""
from __future__ import annotations


class StateAdapter:
    def __init__(self, data_service, owner_service, crm_port, followup_service):
        missing = [n for n, v in (
            ("data_service", data_service), ("owner_service", owner_service),
            ("crm_port", crm_port), ("followup_service", followup_service))
            if v is None]
        if missing:
            raise ValueError(f"StateAdapter missing dependencies: {missing}")
        self._data = data_service
        self._owner = owner_service
        self._crm = crm_port
        self._followup = followup_service

    async def ensure_recipient_state(self, phone, recipient):
        return await self._owner.ensure_recipient_state(phone, recipient)

    async def burst_user_chats(self, phone, limit):
        return await self._data.burst_user_chats(phone, int(limit))

    async def customer_product_project(self, phone):
        return await self._data.customer_product_project(phone)

    async def primary_recipient(self, phone):
        return await self._owner.primary_recipient(phone)

    async def last_user_message_time(self, phone):
        return await self._data.last_user_message_time(phone)

    async def ai_state(self, phone, recipient):
        return await self._crm.ai_state(phone, recipient)

    async def agent_mode(self, phone, recipient):
        return await self._crm.agent_mode(phone, recipient)

    async def takeover(self, phone, recipient):
        return await self._crm.takeover(phone, recipient)

    async def followup_state(self, phone, recipient=None):
        return await self._followup.customer_state(phone, recipient)
