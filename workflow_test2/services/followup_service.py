"""跟进业务服务（Phase 6 · Batch 4）。

API 层不再直接调用 `dbmysql.caozuo` 的跟进/开关函数；
统一经本服务访问 Repository。业务语义与迁移前完全一致。

Phase 31：内部依赖从 `dbmysql.caozuo` 改为具体 Repository。
"""
from __future__ import annotations

from typing import Optional


class FollowupService:
    async def flags(self, phone: str, recipient: Optional[str] = None):
        from dbmysql.repositories import followup_repository as _repo
        return await _repo.get_followup_flags(phone, recipient)

    async def set_state(self, phone: str, enabled: int = 1,
                        recipient: Optional[str] = None):
        from dbmysql.repositories import followup_repository as _repo
        return await _repo.set_followup_state(phone, enabled, recipient)

    async def is_enabled(self, phone: str, recipient: Optional[str] = None) -> bool:
        from dbmysql.repositories import followup_repository as _repo
        return await _repo.is_followup_enabled(phone, recipient)

    async def confirm_profile(self, phone: str, confirmed: int = 1):
        from dbmysql.repositories import followup_repository as _repo
        return await _repo.set_profile_confirmed(phone, confirmed)

    async def get_agent_mode(self, phone: str, recipient: Optional[str] = None) -> str:
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_agent_mode(phone, recipient)

    async def set_agent_mode(self, phone: str, mode: str,
                             recipient: Optional[str] = None):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.set_agent_mode(phone, mode, recipient)

    async def get_pinned(self, phone: str, recipient: Optional[str] = None) -> int:
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_pinned(phone, recipient)

    async def set_pinned(self, phone: str, pinned: int = 1,
                         recipient: Optional[str] = None) -> bool:
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.set_pinned(phone, pinned, recipient)

    async def customer_state(self, phone: str, recipient=None):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_customer_state(phone, recipient)
