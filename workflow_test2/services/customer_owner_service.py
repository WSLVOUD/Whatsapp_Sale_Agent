"""客户归属与交接服务（Phase 6 · Batch 4）。

把 `api/follow_system.py` 中的归属查询与转移从 API 层抽离：
- 只读负责人列表 + 接管状态；
- 负责人转移委托现有 `caozuo.transfer_customer`，语义不变。

Phase 31：本模块是**基础设施 Adapter**（只做参数转发、无 SQL、无业务判断），
在架构规则中登记为允许直接依赖 `dbmysql.caozuo` 的适配层。
"""
from __future__ import annotations


class CustomerOwnerService:
    async def list_owners(self, phone: str) -> list[str]:
        from dbmysql.repositories import customer_owner_repository as repo
        return await repo.list_primary_owners(phone)

    async def takeover_map(self, phone: str) -> dict:
        owners = await self.list_owners(phone)
        takeovers = {}
        from dbmysql import caozuo
        for o in owners:
            try:
                t = await caozuo.get_takeover(phone, o)
            except Exception:
                t = None
            if t:
                takeovers[o] = t
        return takeovers

    async def transfer(self, phone: str, new_recipient: str, state: int = 0) -> dict:
        from dbmysql import caozuo
        return await caozuo.transfer_customer(
            phone=phone, new_recipient=new_recipient, state=state)

    # ---------------- 新建/协同客户相关（Batch 4） ----------------

    async def primary_recipient(self, phone: str) -> str:
        from dbmysql.repositories import customer_owner_repository as repo
        return await repo.get_primary_recipient(phone)

    async def state_follow(self, phone: str):
        from dbmysql.repositories import customer_owner_repository as repo
        return await repo.get_state_follow(phone)

    async def disable_ai(self, phone: str, recipient: str) -> None:
        from dbmysql.repositories import customer_owner_repository as repo
        await repo.disable_ai_state(phone, recipient)

    async def force_ai_on(self, phone: str, recipient: str) -> bool:
        from dbmysql.repositories import customer_owner_repository as repo
        await repo.force_ai_state(phone, recipient)
        from dbmysql import caozuo
        await caozuo._sync_legacy_state(phone)
        await caozuo.clear_takeover(phone, recipient)
        return True

    async def link_contact(self, phone: str, recipient: str) -> None:
        from dbmysql.repositories import customer_owner_repository as repo
        await repo.link_contact(phone, recipient)

    async def ensure_recipient_state(self, phone: str, recipient: str) -> bool:
        from dbmysql import caozuo
        return await caozuo.ensure_recipient_state(phone, recipient)
