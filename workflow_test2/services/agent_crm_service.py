"""Agent 层 CRM 数据访问（Phase 6 · Batch 2）。

目标：Agent 工具不再直接连接 CRM 数据库。

- **读**：优先 `CrmClient` → 6001 `/internal/crm/agent_read`；
  失败/未启用时回退到本地 `dbmysql.caozuo`（兼容模式）。
- **写**：暂时经本服务委托现有 `caozuo` 函数（行为不变），
  待 6001 提供对应内部写接口后再切换（Phase 7）。

环境变量 `AGENT_CRM_SOURCE`：
- `auto`（默认）：CRM 优先，失败回退 DB；
- `crm`：只用 CRM，失败抛错；
- `db`：只用本地 DB（等价于迁移前）。
"""
from __future__ import annotations

import pathlib
from typing import Any, Optional

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass


def crm_source() -> str:
    from config.settings import load_settings
    return (load_settings().agent_crm.source or "auto").strip().lower()


class AgentCrmService:
    def __init__(self, client=None, source: str = ""):
        self._client = client
        self._source = (source or crm_source()).strip().lower()
        if self._source not in ("auto", "crm", "db"):
            self._source = "auto"

    def _crm(self):
        if self._client is None:
            # Phase 15.7：全进程共享 CrmClient，避免每个 service 各建一个
            # httpx.AsyncClient；显式注入的 client 仍然优先。
            from clients.crm_client import get_shared_crm_client
            self._client = get_shared_crm_client()
        return self._client

    async def _read(self, phone: str, key: str) -> Optional[dict]:
        if not phone:
            return None
        if self._source in ("auto", "crm"):
            try:
                data = await self._crm().agent_read(phone)
                if isinstance(data, dict) and data.get("ok"):
                    return data.get(key)
                if self._source == "crm":
                    return None
            except Exception as e:
                if self._source == "crm":
                    raise
                print(f"[agent-crm] CRM 读取失败，回退 DB: {type(e).__name__}")
        from dbmysql import caozuo
        fn = {
            "client": caozuo.get_client_by_phone,
            "card": caozuo.get_card,
            "customer": caozuo.query_customers,
        }[key]
        return await fn(phone)

    async def client(self, phone: str) -> Optional[dict]:
        return await self._read(phone, "client")

    async def card(self, phone: str) -> Optional[dict]:
        return await self._read(phone, "card")

    async def customer(self, phone: str) -> Optional[dict]:
        return await self._read(phone, "customer")

    async def business_states(self, phones: list[str]) -> dict:
        """批量读取 customers.state_follow（只读）。"""
        if not phones:
            return {}
        if self._source in ("auto", "crm"):
            try:
                data = await self._crm().business_states(phones)
                if isinstance(data, dict) and data.get("ok"):
                    return data.get("states") or {}
                if self._source == "crm":
                    return {}
            except Exception as e:
                if self._source == "crm":
                    raise
                print(f"[agent-crm] CRM 批量状态失败，回退 DB: {type(e).__name__}")
        from dbmysql import caozuo
        return await caozuo.get_business_states(phones)

    # ---------------- 写（Phase 7：统一 CRM Client） ----------------

    def _write_source(self) -> str:
        from config.settings import load_settings
        return (load_settings().agent_crm.write_source or "crm").strip().lower()

    async def _post(self, method: str, *args, **kwargs) -> dict:
        """统一写入口：默认 CRM Client；仅显式 `db` 时回退旧路径。"""
        if self._write_source() == "db":
            return await self._legacy_write(method, *args, **kwargs)
        result = await getattr(self._crm(), method)(*args, **kwargs)
        if not isinstance(result, dict):
            raise RuntimeError("crm write invalid response")
        return result

    async def _legacy_write(self, method: str, *args, **kwargs) -> dict:
        from dbmysql import caozuo
        fn = {
            "set_ai_state": caozuo.set_ai_state,
            "update_client_info": caozuo.update_client_info,
            "set_business_card": caozuo.update_client_business_card,
            "set_images": caozuo.update_client_images_by_phone,
            "set_post_deal_stage": caozuo.set_post_deal_stage,
            "set_agent_mode": caozuo.set_agent_mode,
        }.get(method)
        if fn is None:
            raise RuntimeError(f"legacy write unsupported: {method}")
        out = await fn(*args, **kwargs)
        return {"ok": bool(out)}

    async def update_client_info(self, phone_number=None, user_info=None,
                                 project_info=None, country=None,
                                 tool_mode=True, **kwargs) -> tuple:
        phone = phone_number or kwargs.get("phone") or ""
        res = await self._post("update_client_info", phone, user_info,
                               project_info, country, tool_mode)
        return bool(res.get("ok")), res.get("reason") or "success"

    async def update_client_business_card(self, phone=None, **kwargs) -> bool:
        phone = phone or kwargs.get("phone_number") or ""
        return bool((await self._post("set_business_card", phone)).get("ok"))

    async def update_client_images_by_phone(self, phone=None, **kwargs) -> bool:
        phone = phone or kwargs.get("phone_number") or ""
        return bool((await self._post("set_images", phone, 0)).get("ok"))

    async def set_ai_state(self, phone=None, enabled=1, recipient=None,
                           **kwargs) -> bool:
        phone = phone or kwargs.get("phone_number") or ""
        return bool((await self._post("set_ai_state", phone, recipient or "",
                                      int(enabled))).get("ok"))

    async def set_post_deal_stage(self, phone: str, stage: int) -> bool:
        return bool((await self._post("set_post_deal_stage", phone,
                                      int(stage))).get("ok"))

    async def set_agent_mode(self, phone: str, mode: str,
                             recipient: str = "") -> bool:
        return bool((await self._post("set_agent_mode", phone, recipient,
                                      mode)).get("ok"))

    async def set_followup_state(self, phone: str, recipient: str = "",
                                 enabled: int = 1) -> bool:
        res = await self._crm().set_followup_state(phone, recipient, int(enabled))
        return bool(res.get("ok"))

    async def set_pinned(self, phone: str, recipient: str = "",
                         pinned: int = 1) -> bool:
        res = await self._crm().set_pinned(phone, recipient, int(pinned))
        return bool(res.get("ok"))

    async def set_profile_confirmed(self, phone: str, confirmed: int = 1) -> bool:
        res = await self._crm().set_profile_confirmed(phone, int(confirmed))
        return bool(res.get("ok"))

    async def transfer(self, phone: str, recipient: str, state: int = 0) -> dict:
        return await self._crm().transfer(phone, recipient, int(state))

    async def set_state(self, phone: str, state: int, recipient: str = "") -> bool:
        res = await self._crm().set_state(phone, int(state), recipient)
        return bool(res.get("ok"))

    async def set_takeover(self, phone: str, recipient: str, by: str = "",
                           reason: str = "manual") -> bool:
        res = await self._crm().set_takeover(phone, recipient, by, reason)
        return bool(res.get("ok"))

    async def clear_takeover(self, phone: str, recipient: str) -> bool:
        res = await self._crm().clear_takeover(phone, recipient)
        return bool(res.get("ok"))

    async def mark_thanks_sent(self, phone: str) -> bool:
        res = await self._crm().mark_thanks_sent(phone)
        return bool(res.get("ok"))

    async def update_customer_fields(self, phone: str, **fields) -> bool:
        res = await self._crm().update_customer_fields(phone, **fields)
        return bool(res.get("ok"))

    async def update_customer_profile(self, phone: str, profile_type: str = "",
                                      confidence: float = 0, stage: str = "",
                                      concern: str = "", risk: str = "",
                                      next_action: str = "", reason: str = "",
                                      msg_count=None) -> bool:
        res = await self._crm().upsert_customer_profile(
            phone, profile_type, confidence, stage, concern, risk,
            next_action, reason, msg_count)
        return bool(res.get("ok"))
