"""AI 闸门可观测性指标（Phase 7：从 api/ai_gate.py 迁出）。"""

import threading
from collections import Counter
from datetime import datetime

_lock = threading.Lock()
_counts: Counter = Counter()
_last: dict = {}

# 允许的原因值（新增原因时同步这里，便于阅读统计）
REASONS = (
    "ai_state_off",
    "takeover",
    "takeover_unknown",
    "no_phone",
    "burst_superseded",     # 连发合并，不是最新一条
    "not_allowlisted",      # AI_ALLOWED_*
    "global_disabled",      # AI_GLOBAL_DISABLED
    "recipient_disabled",   # AI_DISABLED_RECIPIENTS
    "duplicate_trigger",    # ai_runs 幂等
    "video_echo",           # 视频说明复读
    "cross_path_duplicate", # 12 秒跨接口去重
)


def record(reason: str, phone: str = "", recipient: str = "", extra: str = "") -> None:
    """记录一次 AI 拒绝。失败绝不影响主流程。"""
    try:
        key = reason if reason in REASONS else "other"
        with _lock:
            _counts[key] += 1
            _last[key] = {
                "phone": phone,
                "recipient": recipient,
                "at": datetime.now().isoformat(timespec="seconds"),
                "extra": extra,
            }
        print(f"[AI闸门] skip reason={key} phone={phone} recipient={recipient} {extra}".rstrip())
    except Exception:
        pass


def snapshot() -> dict:
    """只读快照：各原因计数 + 最近一次样本。"""
    with _lock:
        return {
            "total": sum(_counts.values()),
            "counts": dict(_counts),
            "last": {k: dict(v) for k, v in _last.items()},
        }


def reset() -> None:
    """清空计数（仅测试/运维用）。"""
    with _lock:
        _counts.clear()
        _last.clear()
