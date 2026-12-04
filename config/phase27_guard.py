"""Phase 27 · 增量消息发送：final guard 之前先看一次性批准。

本模块只提供 payload/type 解析，不改变发送业务。
"""
from __future__ import annotations


def provider_content(data: dict, message_type: str) -> str:
    """从 Provider payload 提取与批准令牌绑定的人类可读内容。"""
    if message_type == "text":
        return str(data.get("body") or data.get("text") or "")
    parts = [str(data.get(key) or "") for key in
             ("image", "video", "document", "filename", "caption")]
    return "\n".join(parts).strip()
