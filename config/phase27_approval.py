"""Phase 27 · 一次性真实发送批准（文件令牌，消费即失效）。

绑定：唯一测试号码 + 消息类型 + 内容摘要 + 有效期。
默认路径 /tmp/phase27_real_send_approval.json，可用
PHASE27_APPROVAL_FILE 覆盖。令牌只能被消费一次。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid

DEFAULT_PATH = "/tmp/phase27_real_send_approval.json"
WHITELIST_PHONE = "8619926823167"
# Phase 34：白名单/审批要求改为环境变量可配置（默认保持严格）
_WHITELIST_ENV = os.getenv("PHASE27_WHITELIST_PHONES", "").strip()
WHITELIST_PHONES = {
    x.strip() for x in (_WHITELIST_ENV.split(",") if _WHITELIST_ENV else [WHITELIST_PHONE])
    if x.strip()
} or {WHITELIST_PHONE}


def _is_whitelisted(phone) -> bool:
    if "*" in WHITELIST_PHONES:
        return True
    return normalize_phone(phone) in {normalize_phone(x) for x in WHITELIST_PHONES}


def approval_required() -> bool:
    return os.getenv("PHASE27_APPROVAL_REQUIRED", "1").strip() == "1"


def normalize_phone(value) -> str:
    text = str(value or "").strip().lower()
    if "@" in text:
        local, _, domain = text.partition("@")
        if domain not in ("c.us", "s.whatsapp.net"):
            return ""
        text = local
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def content_digest(phone, message_type: str, content) -> str:
    raw = json.dumps(
        {"phone": normalize_phone(phone), "type": str(message_type or ""),
         "content": str(content or "")},
        ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _path(path: str = "") -> str:
    return path or os.getenv("PHASE27_APPROVAL_FILE", DEFAULT_PATH)


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save(path: str, data: dict) -> None:
    tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def issue(phone, message_type: str, content, ttl_seconds: int = 120,
          path: str = "", action_id: str = "") -> dict:
    """签发一个一次性批准。仅供测试/人工授权脚本调用。"""
    p = _path(path)
    if not _is_whitelisted(phone):
        raise ValueError("phone_not_whitelisted")
    rec = {
        "id": uuid.uuid4().hex,
        "phone": normalize_phone(phone),
        "message_type": str(message_type or ""),
        "action_id": str(action_id or ""),
        "content_sha256": content_digest(phone, message_type, content),
        "issued_at": int(time.time()),
        "expires_at": int(time.time()) + max(1, int(ttl_seconds)),
        "status": "issued",
    }
    _save(p, rec)
    return rec


def revoke(path: str = "") -> bool:
    """撤销尚未消费的批准；已消费的不可撤销。"""
    p = _path(path)
    rec = _load(p)
    if not rec or rec.get("status") != "issued":
        return False
    rec["status"] = "revoked"
    _save(p, rec)
    return True


def _check(rec: dict, phone, message_type: str, content) -> str:
    if not _is_whitelisted(phone):
        return "phone_not_whitelisted"
    if not rec:
        return "approval_missing"
    if int(rec.get("expires_at") or 0) < int(time.time()):
        return "approval_expired"
    if rec.get("phone") != normalize_phone(phone):
        return "approval_phone_mismatch"
    if rec.get("message_type") != str(message_type or ""):
        return "approval_type_mismatch"
    if rec.get("content_sha256") != content_digest(phone, message_type, content):
        return "approval_content_mismatch"
    return ""


def authorize(phone, message_type: str, content, action_id: str,
              path: str = ""):
    """发送服务在调用 Provider 前授权，把令牌绑定到本次 action_id。"""
    p = _path(path)
    try:
        lockf = open(p + ".lock", "a+")
    except Exception:
        return False, "approval_store_unavailable"
    try:
        try:
            import fcntl
            fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass
        rec = _load(p)
        if not approval_required() and _is_whitelisted(phone):
            return True, "whitelisted_no_approval"
        err = _check(rec, phone, message_type, content)
        if err:
            return False, err
        if rec.get("status") == "revoked":
            return False, "approval_revoked"
        if rec.get("status") != "issued":
            return False, "approval_consumed"
        expected = str(rec.get("action_id") or "")
        if expected and expected != str(action_id or ""):
            return False, "approval_action_mismatch"
        rec["action_id"] = str(action_id or "")
        rec["status"] = "authorized"
        _save(p, rec)
        return True, "allowed"
    finally:
        try:
            lockf.close()
        except Exception:
            pass


def consume(phone, message_type: str, content, path: str = "",
            action_id: str = "", require_action: bool = False):
    """原子消费令牌，返回 (ok, reason)。

    Phase 28：可选强制校验 action_id；开启后最终消费必须与授权时绑定值一致。
    """
    p = _path(path)
    try:
        lockf = open(p + ".lock", "a+")
    except Exception:
        return False, "approval_store_unavailable"
    try:
        try:
            import fcntl
            fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass
        rec = _load(p)
        if not approval_required() and _is_whitelisted(phone):
            return True, "whitelisted_no_approval"
        err = _check(rec, phone, message_type, content)
        if err:
            return False, err
        if rec.get("status") == "revoked":
            return False, "approval_revoked"
        if rec.get("status") not in ("issued", "authorized"):
            return False, "approval_consumed"
        if require_action and not str(action_id or "").strip():
            return False, "approval_action_required"
        expected = str(rec.get("action_id") or "")
        if require_action and (not expected or expected != str(action_id or "")):
            return False, "approval_action_mismatch"
        if expected and action_id and expected != str(action_id or ""):
            return False, "approval_action_mismatch"
        rec["status"] = "consumed"
        rec["consumed_at"] = int(time.time())
        _save(p, rec)
        return True, "allowed"
    finally:
        try:
            lockf.close()
        except Exception:
            pass
