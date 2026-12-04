"""Phase 27 · 结构化可观测性基础（关联 ID / 脱敏 / 事件日志）。"""
from __future__ import annotations

import contextvars
import json
import sys
import time

_correlation = contextvars.ContextVar("phase27_correlation_id", default="")


def set_correlation_id(value: str) -> None:
    _correlation.set(str(value or ""))


def correlation_id() -> str:
    return _correlation.get()


def mask_phone(value) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not digits:
        return "***"
    if len(digits) <= 6:
        return "*" * len(digits)
    return digits[:4] + "*" * (len(digits) - 7) + digits[-3:]


def event(name: str, level: str = "info", **fields) -> dict:
    """输出一行 JSON 事件；敏感字段只允许传入脱敏后的值。"""
    payload = {
        "ts": round(time.time(), 3),
        "level": level,
        "event": name,
        "correlation_id": correlation_id(),
    }
    payload.update(fields)
    line = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    print(line, file=sys.stdout, flush=True)
    return payload
