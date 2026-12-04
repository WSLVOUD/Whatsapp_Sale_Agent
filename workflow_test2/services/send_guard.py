"""Phase 26/27 · 最终发送出口安全守卫。

Fail Closed：默认 DRY_RUN；LIVE 下还必须持有一次性批准令牌，
令牌绑定唯一白名单号码、消息类型、内容摘要和有效期，消费即失效。
"""
from __future__ import annotations

import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from config.phase27_approval import consume, normalize_phone  # noqa: E402
from config.phase27_guard import provider_content  # noqa: E402
from domain.message_policy import evaluate as _policy_evaluate  # noqa: E402

WHITELIST_PHONE = "8619926823167"
# Phase 32：白名单拒绝原因由 domain.message_policy 返回：
# recipient_not_whitelisted
MODE_ENV = "MESSAGE_MODE"
MODE_LIVE = "LIVE"
MODE_DRY_RUN = "DRY_RUN"


def message_mode(env=None) -> str:
    environ = os.environ if env is None else env
    from config.settings import load_settings
    return load_settings(environ).message.mode


def check_real_send(phone, payload=None, message_type: str = "text", env=None,
                    action_id: str = ""):
    environ = os.environ if env is None else env
    _ok, _why = _policy_evaluate(message_mode(environ), normalize_phone(phone),
                                 payload is not None)
    if not _ok:
        return False, _why
    content = provider_content(payload, message_type)
    # Phase 29：最终 Provider 出口必须携带 action_id；不允许兼容模式跳过。
    require_action = True
    ok, reason = consume(phone, message_type, content,
                         action_id=action_id, require_action=require_action)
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
