"""Phase 27 · 统一错误码。

所有发送/账本/任务错误都映射到稳定 code，日志与 API 可共用。
"""
from __future__ import annotations

OK = "OK"
DRY_RUN = "DRY_RUN"
RECIPIENT_NOT_WHITELISTED = "RECIPIENT_NOT_WHITELISTED"
APPROVAL_MISSING = "APPROVAL_MISSING"
APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
APPROVAL_PHONE_MISMATCH = "APPROVAL_PHONE_MISMATCH"
APPROVAL_TYPE_MISMATCH = "APPROVAL_TYPE_MISMATCH"
APPROVAL_CONTENT_MISMATCH = "APPROVAL_CONTENT_MISMATCH"
APPROVAL_CONSUMED = "APPROVAL_CONSUMED"
APPROVAL_ACTION_MISMATCH = "APPROVAL_ACTION_MISMATCH"
MEDIA_UPLOAD_DISABLED = "MEDIA_UPLOAD_DISABLED"
OUTBOX_BLOCKED = "OUTBOX_BLOCKED"
PROVIDER_UNKNOWN = "PROVIDER_UNKNOWN"
PROVIDER_FAILED = "PROVIDER_FAILED"
TASK_LEASE_LOST = "TASK_LEASE_LOST"
TASK_LOCK_HELD = "TASK_LOCK_HELD"
PERMISSION_DENIED = "PERMISSION_DENIED"
UNKNOWN = "UNKNOWN"

_MAP = {
    "dry_run": DRY_RUN,
    "recipient_not_whitelisted": RECIPIENT_NOT_WHITELISTED,
    "approval_missing": APPROVAL_MISSING,
    "approval_expired": APPROVAL_EXPIRED,
    "approval_phone_mismatch": APPROVAL_PHONE_MISMATCH,
    "approval_type_mismatch": APPROVAL_TYPE_MISMATCH,
    "approval_content_mismatch": APPROVAL_CONTENT_MISMATCH,
    "approval_consumed": APPROVAL_CONSUMED,
    "approval_action_mismatch": APPROVAL_ACTION_MISMATCH,
    "media_upload_disabled": MEDIA_UPLOAD_DISABLED,
    "provider_unknown": PROVIDER_UNKNOWN,
    "provider_failed": PROVIDER_FAILED,
}


def classify(reason: str, default: str = UNKNOWN) -> str:
    text = str(reason or "").strip()
    if not text:
        return default
    if text.upper() in _MAP.values():
        return text.upper()
    if text.startswith("outbox_blocked"):
        return OUTBOX_BLOCKED
    if text.startswith("approval:"):
        return classify(text.split(":", 1)[1], APPROVAL_MISSING)
    if text.startswith("permission:"):
        return PERMISSION_DENIED
    return _MAP.get(text, default)
