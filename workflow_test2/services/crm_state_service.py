"""CRM 状态统一访问（Phase 6 · Batch 1）。

收敛 6003 中重复的 CRM 状态判断：
- AI 开关
- 人工接管
- Agent 模式
- 生成前/发送前闸门原因

两种数据来源：
- `db`（默认）：`dbmysql.caozuo`，保持现有行为；
- `crm`：`clients.crm_client` → 6001 `/internal/crm/*`。

业务语义保持不变：
- AI 状态读不到 → 视为关闭（fail-closed）；
- 接管状态读不到 → `takeover_unknown`（拒绝）；
- recipient 为空时不查接管（与既有 `api.ai_gate` 一致）。
"""
from __future__ import annotations

import os
from typing import Optional

MODE_DB = "db"
MODE_CRM = "crm"


def source_mode() -> str:
    from config.settings import load_settings
    return (load_settings().crm_state.source or MODE_DB).strip().lower()


class CrmStateService:
    def __init__(self, client=None, mode: str = ""):
        self._client = client
        self._mode = (mode or source_mode()).strip().lower()
        if self._mode not in (MODE_DB, MODE_CRM):
            self._mode = MODE_DB
        self.last_error_kind = ""

    @property
    def mode(self) -> str:
        return self._mode

    def _crm(self):
        if self._client is None:
            # Phase 15.7：全进程共享 CrmClient；显式注入的 client 仍然优先。
            from clients.crm_client import get_shared_crm_client
            self._client = get_shared_crm_client()
        return self._client

    async def ai_state(self, phone: str, recipient: Optional[str] = None) -> int:
        if not phone:
            return 0
        if self._mode == MODE_CRM:
            data = await self._crm().state(phone, recipient or "")
            if not isinstance(data, dict):
                raise RuntimeError("crm state invalid")
            return int(data.get("ai_state") or 0)
        from dbmysql import caozuo
        return await caozuo.get_ai_state(phone, recipient)

    async def is_taken_over(self, phone: str, recipient: str) -> Optional[bool]:
        if not phone or not recipient:
            return None
        if self._mode == MODE_CRM:
            data = await self._crm().takeover(phone, recipient)
            if not isinstance(data, dict) or not data.get("ok"):
                raise RuntimeError("crm takeover invalid")
            return bool(data.get("taken_over"))
        from dbmysql import caozuo
        return await caozuo.is_taken_over(phone, recipient)

    async def agent_mode(self, phone: str, recipient: Optional[str] = None) -> Optional[str]:
        if not phone:
            return None
        if self._mode == MODE_CRM:
            data = await self._crm().state(phone, recipient or "")
            mode = (data or {}).get("agent_mode")
            return mode or "turing"
        from dbmysql import caozuo
        return await caozuo.get_agent_mode(phone, recipient)

    async def takeover(self, phone: str, recipient: str) -> Optional[dict]:
        if not phone or not recipient:
            return None
        if self._mode == MODE_CRM:
            data = await self._crm().takeover(phone, recipient)
            return (data or {}).get("takeover")
        from dbmysql import caozuo
        return await caozuo.get_takeover(phone, recipient)

    def _fallback_allowed(self, kind: str) -> bool:
        if self._mode != MODE_CRM:
            return False
        from config.settings import load_settings
        cfg = load_settings().crm_state
        if (cfg.fallback or "").strip().lower() != "db":
            return False
        errors = {x.strip() for x in (cfg.fallback_errors or "").split(",")
                  if x.strip()}
        return kind in errors

    async def deny_reason(self, phone: str, recipient: str = "") -> str:
        """生成前 / 返回前统一闸门。空串表示允许。"""
        if not phone:
            return "no_phone"
        try:
            if int(await self.ai_state(phone, recipient or None) or 0) != 1:
                return "ai_state_off"
        except Exception as e:
            print(f"[crm-state] 读取 ai_state 失败（拒绝）: {type(e).__name__}: {e}")
            from services.crm_state_errors import classify
            self.last_error_kind = classify(e)
            if self._fallback_allowed(self.last_error_kind):
                fallback = CrmStateService(mode=MODE_DB)
                try:
                    return await fallback.deny_reason(phone, recipient)
                except Exception:
                    pass
            return "ai_state_off"

        if recipient:
            try:
                taken = await self.is_taken_over(phone, recipient)
                if taken is None:
                    return "takeover_unknown"
                if taken:
                    return "takeover"
            except Exception as e:
                print(f"[crm-state] 读取接管状态失败（拒绝）: {type(e).__name__}: {e}")
                from services.crm_state_errors import classify
                self.last_error_kind = classify(e)
                if self._fallback_allowed(self.last_error_kind):
                    fallback = CrmStateService(mode=MODE_DB)
                    try:
                        return await fallback.deny_reason(phone, recipient)
                    except Exception:
                        pass
                return "takeover_unknown"
        return ""
