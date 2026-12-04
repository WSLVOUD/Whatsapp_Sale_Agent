"""Phase 32 · Application UseCase：统一发送编排入口。"""
from __future__ import annotations


class SendMessageUseCase:
    """Application 层：只编排发送用例，不直接操作 DB/Provider。"""

    def __init__(self, send_service):
        if send_service is None:
            raise ValueError("SendMessageUseCase requires send_service")
        self._send_service = send_service

    async def execute(self, request):
        return await self._send_service.send(request)
