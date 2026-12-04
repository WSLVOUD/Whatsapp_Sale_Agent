"""Phase 32 · Domain 纯业务规则：真实发送前的策略判定。

不导入 config / DB / Provider / Web 框架；仅接收已归一化输入。
"""
from __future__ import annotations

WHITELIST_PHONE = "8619926823167"
MODE_LIVE = "LIVE"
MODE_DRY_RUN = "DRY_RUN"


def evaluate(mode: str, normalized_phone: str, has_payload: bool) -> tuple[bool, str]:
    if mode != MODE_LIVE:
        return False, "dry_run"
    if normalized_phone != WHITELIST_PHONE:
        return False, "recipient_not_whitelisted"
    if not has_payload:
        return False, "approval_context_missing"
    return True, "allowed"
