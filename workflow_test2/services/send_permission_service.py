"""发送权限检查（Phase 4 · Task 4.13 / 4.19）。

三类发送者必须分开判：

| sender_type | 依据 | 失败时 |
|---|---|---|
| `human`  | 业务员人工发送，**不套用 AI Gate** | 缺号码/负责人 → 拒绝 |
| `ai` / `n8n` | AI 状态 + 人工接管 | 读不到 → **fail-closed** |
| `system` | 明确来源的系统任务（内部通知等） | 缺负责人 → 拒绝 |

原则：
- 人工发送不能因为 AI 被关闭/接管而被阻断（计划 §Task 4.12）。
- AI 消息在任何异常下都不能被当成"允许"。
- 本模块只回答"是否允许发送"，不负责决定客户是否该进入 AI。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

GateFn = Callable[[str, str], Awaitable[str]]

SENDER_AI = "ai"
SENDER_HUMAN = "human"
SENDER_N8N = "n8n"
SENDER_SYSTEM = "system"
VALID_SENDER_TYPES = (SENDER_AI, SENDER_HUMAN, SENDER_N8N, SENDER_SYSTEM)

# 明确属于人工发送的来源（即使 sender_type 未显式传）
HUMAN_SOURCES = {
    "crm_manual", "manual_send", "media_file", "media_file_url",
    "media_file_b64", "human",
}


@dataclass(frozen=True)
class Permission:
    allow: bool
    reason: str
    sender_type: str = ""
    checked: bool = True

    def to_dict(self) -> dict:
        return {"allow": self.allow, "reason": self.reason,
                "sender_type": self.sender_type, "checked": self.checked}


class SendPermissionService:
    def __init__(self, gate: Optional[GateFn] = None,
                 strict: Optional[bool] = None):
        self._gate = gate
        self._strict = strict

    def _gate_fn(self) -> GateFn:
        if self._gate is not None:
            return self._gate
        from services.crm_state_service import CrmStateService
        return CrmStateService().deny_reason

    def _is_strict(self) -> bool:
        if self._strict is not None:
            return self._strict
        import os
        from config.settings import load_settings
        return load_settings().message.send_permission_strict

    async def check(self, req) -> Permission:
        # 权限/Gate 用 Provider 可达地址；@lid 仍是隐私 ID，不能直接当手机号校验。
        phone = (getattr(req, "provider_phone", "")
                 or getattr(req, "phone", "") or "").strip()
        recipient = (getattr(req, "recipient", "") or "").strip()
        sender_type = (getattr(req, "sender_type", "") or SENDER_SYSTEM).strip().lower()
        source = (getattr(req, "source", "") or "").strip().lower()
        if sender_type not in VALID_SENDER_TYPES:
            sender_type = SENDER_SYSTEM
        if source in HUMAN_SOURCES:
            sender_type = SENDER_HUMAN

        if not phone:
            return Permission(False, "no_identity", sender_type)
        if not recipient:
            return Permission(False, "no_recipient", sender_type)

        # 人工发送：按人工规则放行，绝不套 AI Gate
        if sender_type == SENDER_HUMAN:
            return Permission(True, "ok", sender_type)

        # 系统任务：来源明确即可（内部通知号等）
        if sender_type == SENDER_SYSTEM:
            return Permission(True, "ok", sender_type)

        # AI / n8n：必须过 Gate，异常 fail-closed
        try:
            reason = await self._gate_fn()(phone, recipient)
        except Exception as e:
            print(f"[send-permission] 闸门异常（fail-closed）: {type(e).__name__}: {e}")
            return Permission(False, "gate_error", sender_type)
        reason = (reason or "").strip()
        if reason:
            return Permission(False, reason, sender_type)
        return Permission(True, "ok", sender_type)

    async def recheck_before_send(self, req) -> Permission:
        """实际发送前的最终复核（与入队前使用同一规则）。"""
        return await self.check(req)
