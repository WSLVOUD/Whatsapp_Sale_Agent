"""Phase 29：Agent Runtime 状态端口（可注入适配器）。"""
from __future__ import annotations

from typing import Optional

from agent_runtime.ports import StatePortProtocol


class StatePort(StatePortProtocol):
    def __init__(self, adapter, writer) -> None:
        # Phase 31：Port 不创建具体实现；缺失依赖必须显式失败，禁止静默回退。
        if adapter is None:
            raise ValueError("StatePort requires a state adapter")
        if writer is None:
            raise ValueError("StatePort requires a state writer")
        self._adapter = adapter
        self._writer = writer

    async def ensure_recipient_state(self, phone: str, recipient: str):
        return await self._adapter.ensure_recipient_state(phone, recipient)

    async def ai_state(self, phone: str, recipient: str = "") -> int:
        """Phase 34：补 ai_state 便捷方法（followup_plan 等调用方直接使用）。"""
        return await self._adapter.ai_state(phone, recipient)

    async def burst_user_chats(self, phone: str, limit: int):
        return await self._adapter.burst_user_chats(phone, int(limit))

    async def customer_product_project(self, phone: str):
        return await self._adapter.customer_product_project(phone)

    async def primary_recipient(self, phone: str) -> Optional[str]:
        return await self._adapter.primary_recipient(phone)

    async def last_user_message_time(self, phone: str):
        return await self._adapter.last_user_message_time(phone)

    async def get_customer_state(self, phone: str, recipient: str = "") -> dict:
        return {
            "ai_state": await self._adapter.ai_state(phone, recipient),
            "agent_mode": await self._adapter.agent_mode(phone, recipient),
            "takeover": await self._adapter.takeover(phone, recipient),
        }

    async def get_followup_state(self, phone: str, recipient=None):
        return await self._adapter.followup_state(phone, recipient)

    async def get_agent_context(self, phone: str, recipient: str = "") -> dict:
        return {
            "primary_recipient": await self.primary_recipient(phone),
            "customer_state": await self.get_customer_state(phone, recipient),
        }

    async def update_customer_state(self, phone: str, recipient: str,
                                    ai_state=None, agent_mode=None) -> None:
        if ai_state is not None:
            await self._writer.set_ai_state(phone, int(ai_state), recipient or None)
        if agent_mode is not None:
            await self._writer.set_agent_mode(phone, str(agent_mode), recipient or None)
