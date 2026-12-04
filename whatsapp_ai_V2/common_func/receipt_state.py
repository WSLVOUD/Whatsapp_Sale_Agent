"""回执状态单调规则（Phase 5 · Task 5.20 / 5.21）。

Provider 回执只能向前推进：
    accepted(1) -> delivered(2) -> read(3)
`failed` 只记录 provider_status，不改投递状态机。
较旧/重复的回执不得让状态回退。
"""
from __future__ import annotations

RANK = {
    "": 0,
    "pending": 0,
    "sending": 0,
    "inline_sending": 0,
    "accepted": 1,
    "delivered": 2,
    "read": 3,
}

# 每种目标状态允许从哪些当前状态推进
ALLOWED_FROM = {
    # unknown 表示"结果未知"，收到可靠回执后可以前进（5.21 场景 9）
    "delivered": ("accepted", "delivered", "unknown"),
    "read": ("accepted", "delivered", "read", "unknown"),
}


def should_advance(current: str, target: str) -> bool:
    """target 是否允许从 current 推进（不降级、不跳级）。"""
    cur = (current or "").strip().lower()
    tgt = (target or "").strip().lower()
    if tgt not in ALLOWED_FROM:
        return False
    return cur in ALLOWED_FROM[tgt]


def is_downgrade(current: str, target: str) -> bool:
    cur = RANK.get((current or "").strip().lower())
    tgt = RANK.get((target or "").strip().lower())
    if cur is None or tgt is None or tgt == 0:
        return False
    return tgt < cur
