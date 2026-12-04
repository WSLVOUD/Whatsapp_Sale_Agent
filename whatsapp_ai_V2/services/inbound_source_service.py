"""Phase 8 Batch 3：会话来源标识与消息状态映射。

设计原则：
- 不修改 `msg_seen` 表结构，先建立兼容映射（旧状态值不变）。
- 来源判断只使用可验证信号；数据不足返回 UNKNOWN，不猜测。
"""
from typing import Optional

CUSTOMER_INITIATED = "CUSTOMER_INITIATED"
SALES_INITIATED = "SALES_INITIATED"
SYSTEM_INITIATED = "SYSTEM_INITIATED"
UNKNOWN = "UNKNOWN"

# 现有 msg_seen 状态 → Phase 8 计划状态
STATUS_MAP = {
    "received": "RECEIVED",
    "processing": "CLAIMED",
    "processed": "SUCCEEDED",
    "retry_wait": "RETRY_PENDING",
    "failed": "DEAD_LETTER",
    "ignored": "IGNORED",
}


def map_status(state: str, persisted: bool = True) -> str:
    """现有状态映射；持久化行存在时 received 也视为 PERSISTED。"""
    key = (state or "").strip().lower()
    mapped = STATUS_MAP.get(key, "")
    if not mapped:
        return "UNKNOWN"
    if mapped == "RECEIVED" and persisted:
        return "PERSISTED"
    return mapped


def classify_source(from_me: bool, author: str = "",
                    takeover_reason: str = "",
                    event_type: str = "") -> str:
    """规则：
    - 己方消息（from_me）有设备 author → SALES_INITIATED；无 author → SYSTEM_INITIATED。
    - 客户消息：历史上被标记 human_initiated → SALES_INITIATED（该会话由销售发起）。
    - 客户消息且无该标记 → CUSTOMER_INITIATED。
    - ack/reaction 等非消息事件 → SYSTEM_INITIATED。
    """
    et = (event_type or "").lower()
    if et in ("message_ack", "ack", "message_reaction"):
        return SYSTEM_INITIATED
    if from_me:
        return SALES_INITIATED if (author or "").strip() else SYSTEM_INITIATED
    if (takeover_reason or "").strip() == "human_initiated":
        return SALES_INITIATED
    return CUSTOMER_INITIATED


async def classify(phone: str, recipient: str, from_me: bool = False,
                   author: str = "", event_type: str = "") -> dict:
    """读取 CRM 接管原因后分类；读取失败返回 UNKNOWN（不推断）。"""
    reason = ""
    try:
        from services.customer_state_service import CustomerStateService
        state = await CustomerStateService().get_takeover_state(phone, recipient)
        if state:
            reason = str(state.get("takeover_reason") or "")
    except Exception as e:
        return {"source": UNKNOWN, "reason": f"state_unavailable:{type(e).__name__}"}
    src = classify_source(from_me, author, reason, event_type)
    return {"source": src, "reason": reason or "", "from_me": bool(from_me)}
