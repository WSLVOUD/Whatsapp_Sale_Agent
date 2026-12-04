"""Phase 32 · 阶段 7：Webhook 时间戳 / 重放 / 限流防护。

默认 `enforce=False` 保持现有 N8N 契约；设置 WEBHOOK_GUARD_ENFORCE=1 后启用。
"""
from __future__ import annotations

import hashlib
import hmac
import threading
import time
from typing import Mapping

_lock = threading.Lock()
_replay: dict[str, float] = {}
_rate: dict[str, list[float]] = {}


def reset_state() -> None:
    with _lock:
        _replay.clear()
        _rate.clear()


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    if not secret or not signature:
        return False
    return hmac.compare_digest(sign(body, secret), signature.strip())


def _truthy_timestamp(value) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return 0


def verify_request(headers: Mapping, key: str, cfg) -> tuple[bool, str]:
    if not cfg.enforce:
        return True, "disabled"
    now = int(time.time())
    ts = _truthy_timestamp(headers.get("x-webhook-timestamp"))
    if not ts:
        return False, "timestamp_missing"
    if abs(now - ts) > int(cfg.timestamp_tolerance_seconds):
        return False, "timestamp_out_of_range"
    nonce = (headers.get("x-webhook-nonce") or "").strip()
    if not nonce:
        return False, "nonce_missing"
    with _lock:
        exp = _replay.get(nonce, 0)
        if exp > now:
            return False, "replay_detected"
        _replay[nonce] = now + int(cfg.replay_ttl_seconds)
        if cfg.rate_limit_per_minute > 0:
            window = _rate.setdefault(key or "unknown", [])
            cutoff = now - 60
            window[:] = [t for t in window if t > cutoff]
            if len(window) >= int(cfg.rate_limit_per_minute):
                return False, "rate_limited"
            window.append(now)
    return True, "ok"
