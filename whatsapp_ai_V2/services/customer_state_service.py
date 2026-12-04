"""AI 状态 / 人工接管 / Agent 模式统一服务（Phase 2 · Task 2.10）。

读取顺序（Task 2.9 决策）：
1) customer_contact_states（按 客户+业务员）
2) new_client（历史兼容）
3) 默认 1（新客户）
异常：返回 0（fail-closed），不允许放行 AI。
"""
from typing import Any, Optional


class _DefaultBackend:
    async def state(self, phone: str, recipient: str):
        from repositories import customer_state_repository as r
        return await r.get_state_ai(phone, recipient)

    async def legacy(self, phone: str):
        from repositories import customer_state_repository as r
        return await r.get_legacy_ai(phone)

    async def set_state(self, phone: str, recipient: str, enabled: int) -> bool:
        from repositories import customer_state_repository as r
        return await r.set_state_ai(phone, recipient, enabled)

    async def sync(self, phone: str) -> None:
        from repositories import customer_state_repository as r
        await r.sync_legacy_ai(phone)

    async def takeover(self, phone: str, recipient: str):
        from repositories import customer_state_repository as r
        return await r.get_takeover(phone, recipient)

    async def set_takeover(self, phone: str, recipient: str, by: str, reason: str) -> bool:
        from repositories import customer_state_repository as r
        return await r.set_takeover(phone, recipient, by, reason)

    async def clear_takeover(self, phone: str, recipient: str) -> bool:
        from repositories import customer_state_repository as r
        return await r.clear_takeover(phone, recipient)

    async def mode(self, phone: str, recipient: str) -> str:
        from repositories import customer_state_repository as r
        return await r.get_agent_mode(phone, recipient)


class CustomerStateService:
    def __init__(self, backend: Any = None):
        self._backend = backend or _DefaultBackend()
        self.last_sync_ok = True
        self.sync_failures = 0

    @staticmethod
    async def _audit(phone: str, recipient: str, action: str, ok: bool,
                     reason: str = "") -> None:
        """审计写入（Task 3.17）：失败绝不影响业务。"""
        try:
            from repositories import state_sync_audit_repository as audit
            await audit.record(phone, recipient, action, ok, reason)
        except Exception as e:
            print(f"[state-audit] 跳过: {type(e).__name__}")

    async def get_customer_ai_state(self, phone: str, recipient: Optional[str] = None) -> int:
        if not phone:
            return 0
        try:
            if recipient:
                v = await self._backend.state(phone, recipient)
                if v is not None:
                    return int(v)
            v = await self._backend.legacy(phone)
            return 1 if v is None else int(v)
        except Exception:
            return 0

    async def enable_customer_ai(self, phone: str, recipient: str) -> bool:
        return await self._set(phone, recipient, 1)

    async def disable_customer_ai(self, phone: str, recipient: str) -> bool:
        return await self._set(phone, recipient, 0)

    async def _set(self, phone: str, recipient: str, enabled: int) -> bool:
        if not phone or not recipient:
            return False
        try:
            ok = await self._backend.set_state(phone, recipient, enabled)
            if not ok:
                await self._audit(phone, recipient, "set_state", False, "write_rejected")
                return False
            await self._audit(phone, recipient, "set_state", True, "")
            try:
                await self._backend.sync(phone)
                self.last_sync_ok = True
                await self._audit(phone, recipient, "sync_legacy", True, "")
            except Exception as e:
                # 同步失败不回滚主写入，但必须可观测（Task 2.19 / 3.17）
                self.last_sync_ok = False
                self.sync_failures += 1
                print(f"[state-sync] legacy 同步失败 phone={phone} err={type(e).__name__}: {e}")
                await self._audit(phone, recipient, "sync_legacy", False,
                                  f"{type(e).__name__}: {e}")
            return True
        except Exception as e:
            await self._audit(phone, recipient, "set_state", False,
                              f"{type(e).__name__}: {e}")
            return False

    async def get_takeover_state(self, phone: str, recipient: str) -> Optional[dict]:
        try:
            return await self._backend.takeover(phone, recipient)
        except Exception:
            return None

    async def set_takeover_state(self, phone: str, recipient: str, by: str,
                                 reason: str = "manual") -> bool:
        if not phone or not recipient or not by:
            return False
        try:
            return bool(await self._backend.set_takeover(phone, recipient, by, reason))
        except Exception:
            return False

    async def clear_takeover_state(self, phone: str, recipient: str) -> bool:
        try:
            return bool(await self._backend.clear_takeover(phone, recipient))
        except Exception:
            return False

    async def get_agent_mode(self, phone: str, recipient: str) -> str:
        try:
            return await self._backend.mode(phone, recipient)
        except Exception:
            return "turing"
