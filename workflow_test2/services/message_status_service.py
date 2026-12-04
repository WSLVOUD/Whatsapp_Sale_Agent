"""统一消息发送状态模型（Phase 4 · Task 4.10 / 4.16）。

两套状态不能混用：
- **Outbox 状态**（数据库既有语义，保持不变）：
  `pending / inline_sending / sending / accepted / delivered / read /
   retry_wait / unknown / failed`
- **逻辑发送状态**（本阶段新增的对外结果）：
  `accepted / queued / sending / sent / delivered / read / failed / unknown /
   duplicate / rejected`

映射关系（不得反向覆盖 Outbox 既有语义）：
  logical `sent`        -> outbox `accepted`（Provider 明确接受）
  logical `queued`      -> outbox `pending`
  logical `sending`     -> outbox `sending` / `inline_sending`
  logical `delivered`   -> outbox `delivered`（仅来自回执）
  logical `read`        -> outbox `read`（仅来自回执）
  logical `failed`      -> outbox `failed`
  logical `unknown`     -> outbox `unknown`

原则：HTTP 200 不等于客户已收到；Outbox 入队不等于发送成功；
Provider 接受不等于实际送达。
"""
from __future__ import annotations

LOGICAL_ACCEPTED = "accepted"
LOGICAL_QUEUED = "queued"
LOGICAL_SENDING = "sending"
LOGICAL_SENT = "sent"
LOGICAL_DELIVERED = "delivered"
LOGICAL_READ = "read"
LOGICAL_FAILED = "failed"
LOGICAL_UNKNOWN = "unknown"
LOGICAL_DUPLICATE = "duplicate"
LOGICAL_REJECTED = "rejected"

ALL_LOGICAL = (
    LOGICAL_ACCEPTED, LOGICAL_QUEUED, LOGICAL_SENDING, LOGICAL_SENT,
    LOGICAL_DELIVERED, LOGICAL_READ, LOGICAL_FAILED, LOGICAL_UNKNOWN,
    LOGICAL_DUPLICATE, LOGICAL_REJECTED,
)

# Provider 结果分类 -> 逻辑状态
PROVIDER_OUTCOME_TO_LOGICAL = {
    "accepted": LOGICAL_SENT,
    "unknown": LOGICAL_UNKNOWN,
    "retryable": LOGICAL_FAILED,
    "failed": LOGICAL_FAILED,
}

# 逻辑状态 -> Outbox 状态
LOGICAL_TO_OUTBOX = {
    LOGICAL_QUEUED: "pending",
    LOGICAL_SENDING: "sending",
    LOGICAL_SENT: "accepted",
    LOGICAL_DELIVERED: "delivered",
    LOGICAL_READ: "read",
    LOGICAL_FAILED: "failed",
    LOGICAL_UNKNOWN: "unknown",
}

# 终态（不会再有实际发送动作）
TERMINAL_OUTBOX = frozenset({"accepted", "delivered", "read", "failed"})
# unknown 是"停在原地等人工核查"，不是可自动重试状态
NON_RETRYABLE_OUTBOX = TERMINAL_OUTBOX | {"unknown"}
# 人工/系统可以安全重试的输入错误
RETRYABLE_OUTBOX = frozenset({"retry_wait"})


def from_provider_outcome(outcome: str, provider_id: str = "") -> str:
    """把 wa_send.classify_http / outbox_worker 的分类转成逻辑状态。

    注意：`accepted` 但没有 provider_id 时不能算 sent —— 降级为 unknown。
    """
    o = (outcome or "").strip().lower()
    if o == "accepted" and not (provider_id or "").strip():
        return LOGICAL_UNKNOWN
    return PROVIDER_OUTCOME_TO_LOGICAL.get(o, LOGICAL_UNKNOWN)


def to_outbox_status(logical: str) -> str:
    return LOGICAL_TO_OUTBOX.get(logical, "unknown")


def is_terminal(logical: str) -> bool:
    return logical in (LOGICAL_SENT, LOGICAL_DELIVERED, LOGICAL_READ,
                       LOGICAL_FAILED, LOGICAL_DUPLICATE, LOGICAL_REJECTED)


def can_auto_retry(outbox_status: str, attempts: int = 0, max_attempts: int = 5) -> bool:
    """只有明确"未被接受"的状态才允许自动重试。

    unknown 永不自动重试（必须人工核对）；accepted/delivered/read 终态。
    """
    st = (outbox_status or "").strip().lower()
    if st in NON_RETRYABLE_OUTBOX:
        return False
    if st in RETRYABLE_OUTBOX:
        return int(attempts or 0) < int(max_attempts or 0)
    return False


ACK_MAP = {
    "1": "accepted", "sent": "accepted", "server_ack": "accepted",
    "2": "delivered", "delivered": "delivered", "delivery_ack": "delivered",
    "3": "read", "read": "read", "viewed": "read",
    "-1": "failed", "failed": "failed", "error": "failed",
}


def map_receipt(status) -> str:
    """Provider 回执 -> Outbox 状态；未知回执返回空串（忽略，不推进状态）。"""
    return ACK_MAP.get(str(status or "").strip().lower(), "")
