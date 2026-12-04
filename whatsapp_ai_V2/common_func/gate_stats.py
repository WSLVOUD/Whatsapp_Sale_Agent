"""6001 侧 AI 闸门判定统计（P3 可观测性）。

背景：6003 的 `gate_stats` 只统计它自己的拒绝；`/client/can_ai` 是 n8n 真正
调用的闸门，它的放行/拒绝此前**完全没有记录**，导致误放行只能靠投诉发现。

这里只做进程内计数 + 最近样本，不落库、不影响判定。
"""

from __future__ import annotations

import threading
from collections import Counter
from datetime import datetime

_lock = threading.Lock()
_counts: Counter = Counter()
_last: dict = {}

REASONS = ("ok", "no_identity", "no_recipient", "ai_state_off", "takeover",
           "takeover_unknown")


def record(reason: str, phone: str = "", recipient: str = "") -> None:
    try:
        key = reason if reason in REASONS else "other"
        with _lock:
            _counts[key] += 1
            _last[key] = {
                "phone": phone,
                "recipient": recipient,
                "at": datetime.now().isoformat(timespec="seconds"),
            }
        print(f"[can_ai] reason={key} phone={phone} recipient={recipient}")
    except Exception:
        pass


def snapshot() -> dict:
    with _lock:
        total = sum(_counts.values())
        allowed = _counts.get("ok", 0)
        return {
            "total": total,
            "allowed": allowed,
            "denied": total - allowed,
            "counts": dict(_counts),
            "last": {k: dict(v) for k, v in _last.items()},
        }


def reset() -> None:
    with _lock:
        _counts.clear()
        _last.clear()
