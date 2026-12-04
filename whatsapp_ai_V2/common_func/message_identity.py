"""Phase 17.4 · 入站消息稳定身份。

设计原则（对应计划 §17.4）：
  1. Provider 原始事件 ID（如果上游确实提供）优先；
  2. 其次使用 Provider 消息 ID + instance（与 Phase 12 以来的语义一致）；
  3. 两者都没有时**明确降级**：返回 usable=False，由调用方保持原有
     `fresh=True` 放行行为，绝不使用内容+时间的猜测性哈希制造假幂等；
  4. 所有身份字段长度、字符集、空值都在这里统一校验，避免把普通文本
     误当成事件 ID。
"""
from __future__ import annotations

import re
from typing import Optional

# Provider 事件 ID：只接受受限字符集与长度，避免把消息正文当 ID
_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")
# msgid 保持历史行为：任意非空白、<=191（msg_seen.msgid 列长度）
_MSGID_MAX = 191

IDENTITY_SOURCE_EVENT = "provider_event_id"
IDENTITY_SOURCE_MSGID = "msgid"
IDENTITY_SOURCE_NONE = "none"


def normalize_event_id(value) -> str:
    """校验并返回可用的事件 ID；不合法返回空串（调用方降级到 msgid）。"""
    text = str(value or "").strip()
    if not text or len(text) > 128:
        return ""
    return text if _EVENT_ID_RE.match(text) else ""


def normalize_msgid(value) -> str:
    text = str(value or "").strip()
    if not text or len(text) > _MSGID_MAX or any(ch.isspace() for ch in text):
        return ""
    return text


def resolve_identity(*, instance: Optional[str] = None,
                     msgid: Optional[str] = None,
                     provider_event_id: Optional[str] = None) -> dict:
    """返回统一身份对象。

    key 是 msg_seen 的主键；usable=False 表示没有可靠身份，调用方必须保持
    原有放行行为并记录告警。
    """
    inst = str(instance or "").strip()[:32]
    event_id = normalize_event_id(provider_event_id)
    message_id = normalize_msgid(msgid)

    if event_id:
        return {
            "key": f"evt:{inst}:{event_id}",
            "source": IDENTITY_SOURCE_EVENT,
            "usable": True,
            "provider_event_id": event_id,
            "provider_message_id": message_id,
            "instance": inst,
        }
    if message_id:
        # 保持 Phase 12 以来的主键格式：instance:msgid（旧数据/旧调用完全兼容）
        return {
            "key": f"{inst}:{message_id}",
            "source": IDENTITY_SOURCE_MSGID,
            "usable": True,
            "provider_event_id": "",
            "provider_message_id": message_id,
            "instance": inst,
        }
    return {
        "key": None,
        "source": IDENTITY_SOURCE_NONE,
        "usable": False,
        "provider_event_id": "",
        "provider_message_id": "",
        "instance": inst,
    }


def is_event_id_configured(provider_event_id) -> bool:
    """上游传了非空但格式非法的事件 ID 时用于告警（不能静默当没传）。"""
    return bool(str(provider_event_id or "").strip()) and not normalize_event_id(provider_event_id)
