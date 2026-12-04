"""Phase 15.4 · 消息纯工具函数（无数据库、无网络、无全局副作用）。

从 `api/dbchat.py` 抽出：
  * `_corr_id`                 —— correlation id（sha256 前 16 位）
  * `_group_sender_from_msgid` —— 从群消息 msgid 末尾取发送者
  * `_group_sender_name`       —— 群聊发送者显示名（必要时懒加载群成员解析）
  * `_offline_batch_key`       —— 离线消息领取批次 key
  * `map_provider_ack`         —— Provider 回执状态归一化

`api/dbchat.py` 保留同名兼容包装并委托到这里，历史调用方无需改动。
注意：这里只放纯函数；消息入库、离线队列、回执写库等有 DB/事务语义的逻辑
仍留在原处，不要往本文件搬。
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional


# ==================== correlation id ====================

def corr_id(instance: str, msgid: str) -> str:
    return hashlib.sha256(f"{instance or ''}:{msgid or ''}".encode("utf-8")).hexdigest()[:16]


# ==================== 群聊发送者 ====================

_GROUP_PARTICIPANT_RE = re.compile(r"_([0-9]+@(?:lid|c\.us))$")


def group_sender_from_msgid(msg_id: str) -> str:
    """群消息 msgid 末尾通常带发送者：false_<群>_<消息>_<号码>@lid"""
    m = _GROUP_PARTICIPANT_RE.search(str(msg_id or ""))
    return m.group(1) if m else ""


async def group_sender_name(user_id: str, sender_name: Optional[str],
                            msg_id: Optional[str], recipient: str) -> Optional[str]:
    """群聊发送者名字：n8n 没传 author 时，用 msgid 里的 @lid 反查。"""
    if not str(user_id or "").endswith("@g.us"):
        return sender_name
    name = (sender_name or "").strip()
    if not name:
        name = group_sender_from_msgid(msg_id or "")
    if not name:
        return sender_name
    if "@" in name:
        try:
            from common_func.group_member import resolve_group_member
            name = await resolve_group_member(name, recipient or "")
        except Exception as e:
            print(f"[群成员] 解析失败（忽略）: {e}")
            name = str(name).split("@")[0]
    return name


# ==================== 离线消息批次 ====================

def offline_batch_key(recipient: str, batch_id: str) -> str:
    return f"offline_batch:{recipient}:{batch_id}"


# ==================== Provider 回执状态 ====================

# Provider 状态回执 -> Outbox 状态
# UltraMsg ack: 1=server ack, 2=delivered, 3=read, -1=failed
ACK_MAP = {
    "1": "accepted", "sent": "accepted", "server_ack": "accepted",
    "2": "delivered", "delivered": "delivered", "delivery_ack": "delivered",
    "3": "read", "read": "read", "viewed": "read",
    "-1": "failed", "failed": "failed", "error": "failed",
}


def map_provider_ack(status) -> str:
    return ACK_MAP.get(str(status or "").strip().lower(), "")
