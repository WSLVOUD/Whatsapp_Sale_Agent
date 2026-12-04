"""AI Gate 统一状态查询（Phase 2 创建，Phase 3 · Task 3.12 迁移）。

三种模式（环境变量 `CRM_GATE_MODE`）：

| 模式 | 行为 | 用途 |
|---|---|---|
| `db`（默认） | 仍走 `api.ai_gate.deny_reason` → 直连数据库 | 保持现有业务行为不变 |
| `shadow` | 先算 DB 结果并**以 DB 为准**，再异步对照 CRM 结果，差异只记录 | 隔离环境灰度 |
| `crm` | 通过 `clients.crm_client` 调 6001，CRM 不可用 → 拒绝 | 完成切换后 |

原则：
- 旧路径（`can_ai` / `ai_gate` / `outbox_worker`）在本阶段**不删除**。
- 任何异常都不能被解释为“允许”；`crm` 模式失败即 `allow=False`。
"""
import asyncio
import os
from dataclasses import asdict, dataclass

VALID_MODES = ("db", "shadow", "crm")


@dataclass(frozen=True)
class GateDecision:
    allow: bool
    reason: str
    phone: str = ""
    recipient: str = ""
    source: str = "db"

    def to_dict(self) -> dict:
        return asdict(self)


class AiGateService:
    def __init__(self, backend=None, client=None, mode: str = None,
                 shadow_timeout: float = 2.0):
        self._backend = backend or _DefaultBackend()
        self._client = client
        from config.settings import load_settings
        self._mode = (mode or load_settings().crm_state.gate_mode or "db").strip().lower()
        if self._mode not in VALID_MODES:
            print(f"[ai-gate] 未知 CRM_GATE_MODE={self._mode!r}，回落 db")
            self._mode = "db"
        self.shadow_timeout = shadow_timeout

    @property
    def mode(self) -> str:
        return self._mode

    def _get_client(self):
        if self._client is None:
            # Phase 15.7：全进程共享 CrmClient；显式注入的 client 仍然优先。
            from clients.crm_client import get_shared_crm_client
            self._client = get_shared_crm_client()
        return self._client

    async def evaluate(self, phone: str, recipient: str = "") -> GateDecision:
        if not phone:
            return GateDecision(False, "no_phone", phone, recipient, self._mode)

        if self._mode == "crm":
            return await self._evaluate_crm(phone, recipient)

        # db / shadow 都以旧路径为准
        try:
            reason = await self._backend.deny_reason(phone, recipient or None)
        except Exception:
            return GateDecision(False, "gate_error", phone, recipient, "db")

        decision = GateDecision(not reason, reason or "ok", phone, recipient, "db")
        if self._mode == "shadow":
            await self._shadow_compare(phone, recipient, decision)
        return decision

    async def _evaluate_crm(self, phone: str, recipient: str) -> GateDecision:
        try:
            data = await self._get_client().can_ai(phone, recipient)
        except Exception as e:
            print(f"[ai-gate] CRM 不可用，拒绝: {type(e).__name__}")
            return GateDecision(False, "crm_unavailable", phone, recipient, "crm")

        if not isinstance(data, dict) or "allow" not in data:
            print("[ai-gate] CRM 返回结构异常，拒绝")
            return GateDecision(False, "crm_invalid_response", phone, recipient, "crm")

        allow = bool(data.get("allow"))
        return GateDecision(allow, str(data.get("reason") or ("ok" if allow else "denied")),
                            phone, recipient, "crm")

    async def _shadow_compare(self, phone: str, recipient: str,
                              db_decision: GateDecision) -> None:
        """只记录差异，不改变返回值，不影响主流程。"""
        try:
            data = await asyncio.wait_for(
                self._get_client().can_ai(phone, recipient),
                timeout=self.shadow_timeout)
        except asyncio.TimeoutError:
            print(f"[gate-shadow] crm timeout phone={_mask_phone(phone)}")
            return
        except Exception as e:
            print(f"[gate-shadow] crm error {type(e).__name__}")
            return

        if not isinstance(data, dict):
            print("[gate-shadow] crm invalid structure")
            return

        crm_allow = bool(data.get("allow"))
        crm_reason = str(data.get("reason") or "")
        if crm_allow != db_decision.allow or crm_reason != db_decision.reason:
            print(f"[gate-shadow] MISMATCH phone={_mask_phone(phone)} "
                  f"recipient={recipient} db=({db_decision.allow},{db_decision.reason}) "
                  f"crm=({crm_allow},{crm_reason})")
        else:
            print(f"[gate-shadow] match phone={_mask_phone(phone)} "
                  f"allow={db_decision.allow} reason={db_decision.reason}")

    async def states(self, phone: str, recipient: str = "") -> dict:
        """只读状态快照（Phase 2 兼容方法）。异常按未知处理。"""
        try:
            fn = getattr(self._backend, "states", None)
            if fn is not None:
                return await fn(phone, recipient or "")
            # 兼容只实现 ai_state / takeover 的旧后端
            return {
                "ai_state": await self._backend.ai_state(phone, recipient or None),
                "takeover": await self._backend.takeover(phone, recipient),
            }
        except Exception:
            return {"ai_state": None, "takeover": None, "error": "unavailable"}

    async def snapshot(self, phone: str, recipient: str = "") -> dict:
        """统一状态快照（只读），供排查与后续灰度对照。

        结构对应 rebuild_phase3.md Task 3.12 建议：
        allowed / reason / customer_id / recipient / source / owner /
        ai_state / takeover / service_code
        """
        out = {
            "allowed": False, "reason": "", "customer_id": None,
            "recipient": recipient, "source": self._mode, "owner": "",
            "ai_state": None, "takeover": None, "service_code": None,
        }
        if not phone:
            out["reason"] = "no_phone"
            return out

        decision = await self.evaluate(phone, recipient)
        out["allowed"] = decision.allow
        out["reason"] = decision.reason

        try:
            data = await self._backend.states(phone, recipient)
            out["ai_state"] = data.get("ai_state")
            out["takeover"] = data.get("takeover")
        except Exception:
            pass

        try:
            data = await self._backend.owner(phone)
            out["owner"] = data or ""
        except Exception:
            pass

        try:
            ident = await self._backend.identity(phone, recipient)
            out["customer_id"] = ident.get("customer_id")
        except Exception:
            pass
        return out


def _mask_phone(phone: str) -> str:
    p = str(phone or "")
    return "***" + p[-4:] if len(p) > 4 else "***"


class _DefaultBackend:
    async def deny_reason(self, phone: str, recipient):
        from services.crm_state_service import CrmStateService
        return await CrmStateService().deny_reason(phone, recipient or "")

    async def ai_state(self, phone: str, recipient):
        from services.crm_state_service import CrmStateService
        return await CrmStateService().ai_state(phone, recipient)

    async def takeover(self, phone: str, recipient):
        from services.crm_state_service import CrmStateService
        if not recipient:
            return None
        return await CrmStateService().is_taken_over(phone, recipient)

    async def states(self, phone: str, recipient: str = "") -> dict:
        try:
            return {"ai_state": await self.ai_state(phone, recipient or None),
                    "takeover": await self.takeover(phone, recipient)}
        except Exception:
            return {"ai_state": None, "takeover": None, "error": "unavailable"}

    async def owner(self, phone: str) -> str:
        return ""

    async def identity(self, phone: str, recipient: str = "") -> dict:
        return {}
