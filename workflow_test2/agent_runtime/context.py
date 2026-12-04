"""Agent 运行上下文。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

# 内部通知号：不走客户 AI 闸门（接管/AI 不应阻断内部提醒）。
INTERNAL_NOTIFY_NUMBERS = {"8615818612762@c.us"}


@dataclass
class AgentContext:
    phone: str = ""
    recipient: str = ""
    instance: str = ""
    source: str = ""
    force_stage: Optional[int] = None
    extra: dict = field(default_factory=dict)

    def key(self) -> str:
        return f"{self.phone}|{self.recipient}"


def context_from(phone: str = "", recipient: str = "",
                 instance: str = "", source: str = "") -> AgentContext:
    return AgentContext(phone=phone, recipient=recipient,
                        instance=instance, source=source)
