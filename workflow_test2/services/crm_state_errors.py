"""Phase 29：CRM 状态读取错误分类（不改变 fail-closed 行为）。"""
from __future__ import annotations


def classify(exc: BaseException) -> str:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if "timeout" in name or "timeout" in text:
        return "timeout"
    if "permission" in text or "401" in text or "403" in text:
        return "permission"
    if "json" in text or "invalid" in text or "format" in text:
        return "invalid"
    if "connect" in name or "connection" in text or "unavailable" in text:
        return "unavailable"
    return "unknown"
