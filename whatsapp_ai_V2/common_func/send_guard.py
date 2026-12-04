"""Phase 26/27 · 6001 最终发送出口安全守卫。"""
from __future__ import annotations

import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from config.phase27_approval import consume, normalize_phone  # noqa: E402
from config.phase27_guard import provider_content  # noqa: E402

WHITELIST_PHONE = "8619926823167"
MODE_ENV = "MESSAGE_MODE"
MODE_LIVE = "LIVE"
MODE_DRY_RUN = "DRY_RUN"


def message_mode(env=None) -> str:
    environ = os.environ if env is None else env
    value = str(environ.get(MODE_ENV, MODE_DRY_RUN) or MODE_DRY_RUN).strip().upper()
    return value if value in (MODE_LIVE, MODE_DRY_RUN) else MODE_DRY_RUN


def check_real_send(phone, payload=None, message_type: str = "text", env=None,
                    action_id: str = ""):
    environ = os.environ if env is None else env
    if message_mode(environ) != MODE_LIVE:
        return False, "dry_run"
    if normalize_phone(phone) != WHITELIST_PHONE:
        return False, "recipient_not_whitelisted"
    if payload is None:
        return False, "approval_context_missing"
    content = provider_content(payload, message_type)
    ok, reason = consume(phone, message_type, content,
                         action_id=action_id, require_action=True)
    return ok, reason


# ===== PHASE34: env whitelist override (PHASE27_WHITELIST_PHONES) =====
_orig_check_real_send_env = check_real_send


def _env_digits(value):
    text = str(value or "").strip().lower()
    if "@" in text:
        text = text.split("@")[0]
    return "".join(ch for ch in text if ch.isdigit())


def check_real_send(phone, payload=None, message_type="text", env=None, action_id=""):
    ok, reason = _orig_check_real_send_env(phone, payload, message_type, env, action_id)
    if ok:
        return ok, reason
    raw = __import__("os").getenv("PHASE27_WHITELIST_PHONES", "").strip()
    if not raw or reason != "recipient_not_whitelisted":
        return ok, reason
    tokens = {x.strip() for x in raw.split(",") if x.strip()}
    target = _env_digits(phone)
    allowed = "*" in tokens or any(_env_digits(t) == target for t in tokens)
    return (True, "env_whitelist") if allowed else (ok, reason)
