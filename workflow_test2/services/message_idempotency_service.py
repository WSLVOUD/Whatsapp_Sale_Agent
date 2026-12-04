"""消息幂等规则（Phase 4 · Task 4.14–4.17）。

与现有实现的关系：
- 复用 `dbmysql.outbox.stable_key`（同一业务动作 → 同一 key），不另造一套；
- 入站幂等仍由 6001 `claim_msg` + `msg_seen` 负责，本模块只提供稳定 key 生成；
- 回执幂等按 `provider_id + status` 生成，避免重复回执推进状态。
"""
from __future__ import annotations

import hashlib
import time
import uuid
from typing import Optional

KEY_VERSION = "p4v1"

# 入站消息没有外部 msgid 时的内部前缀
SYNTHETIC_PREFIX = "synth:"


def outbound_key(action_id: str, instance: str = "", recipient: str = "",
                 chat_id: str = "", message_type: str = "text",
                 part_index: int = 0) -> str:
    """出站幂等键：由稳定业务动作 ID 派生（复用 outbox.stable_key）。

    调用方必须传**业务动作 ID**（例如 ai_run key、前端 action id、
    问候任务 ID），不得用正文哈希代替——否则同一客户的两条相同正文
    会被错误合并。
    """
    from dbmysql import outbox
    return outbox.stable_key(action_id, instance, recipient, chat_id,
                             message_type, part_index)


def inbound_key(instance: str, provider_msg_id: str) -> str:
    """入站幂等键：与 6001 `msg_seen.msgid` 的 `instance:msgid` 完全一致。"""
    return f"{(instance or '').strip()}:{(provider_msg_id or '').strip()}"


def synthetic_msgid(instance: str, chat_id: str, message_type: str,
                    content: str, ts: Optional[float] = None,
                    bucket_seconds: int = 60) -> str:
    """没有外部 msgid 时的稳定内部标识。

    使用 `instance|chat|type|内容|时间桶` 生成，同一秒级窗口内的重复回调
    得到同一个 key；不同内容/不同客户不会碰撞。
    """
    t = int((ts if ts is not None else time.time()) // max(1, bucket_seconds))
    raw = "|".join([KEY_VERSION, str(instance or ""), str(chat_id or ""),
                    str(message_type or ""), str(content or ""), str(t)])
    return SYNTHETIC_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def receipt_key(provider_msg_id: str, status: str) -> str:
    """回执幂等键：同一消息的同一状态只应推进一次。"""
    return f"ack:{(provider_msg_id or '').strip()}:{(status or '').strip().lower()}"


def new_message_id() -> str:
    """消息实例 ID（不是幂等键）；仅用于追踪一次发送尝试。"""
    return f"msg:{uuid.uuid4().hex}"


def new_action_id(prefix: str, *parts) -> str:
    raw = "|".join([prefix, *[str(p or "") for p in parts]])
    return f"{prefix}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


def fallback_action_id(source: str, instance: str, recipient: str, phone: str,
                       message_type: str, content: str,
                       ts: Optional[float] = None,
                       bucket_seconds: int = 300) -> str:
    """没有业务 action_id 时的兜底动作 ID（Phase 5 · Task 5.9）。

    不能只用 `sha256(text)`：同一位客户连续收到两条相同的合法回复
    （例如两次 "Sure"）会被误判为重复。这里加入**时间桶**：
      * 同一次发送的重试（同一时间桶）→ 同一个 action ID → 可去重；
      * 隔一段时间再次发送相同内容 → 新时间桶 → 正常发送。

    这只是兼容旧调用方的兜底；新调用方必须传业务 `action_id`。
    """
    t = int((ts if ts is not None else time.time()) // max(1, bucket_seconds))
    raw = "|".join([KEY_VERSION, str(source or ""), str(instance or ""),
                    str(recipient or ""), str(phone or ""),
                    str(message_type or "text"), str(content or ""), str(t)])
    return f"fallback:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:40]}"
