"""发送节奏：长消息先停 20 秒再发。

业务要求（2026-11-27）：
    AI 发出的单条文本超过 20 个单词 → 先停 20 秒，再调 Provider 发出去。
    人工消息/系统消息不受影响。

单词按拉丁字母/数字 token 计数（WhatsApp 客户主要是英文）；
中文没有空格，不会因为长度触发这个英文单词阈值。
"""
from __future__ import annotations

import asyncio
import re

LONG_MESSAGE_WORD_LIMIT = 20
LONG_MESSAGE_DELAY_SEC = 20.0

_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*")


def count_words(text: str) -> int:
    return len(_WORD_RE.findall(text or ""))


def is_long_message(text: str) -> bool:
    return count_words(text) > LONG_MESSAGE_WORD_LIMIT


async def wait_before_send(text: str, sender_type: str = "ai") -> bool:
    """AI 长消息发送前等待；返回是否真的等待过。"""
    if sender_type != "ai" or not is_long_message(text):
        return False
    print(f"[发送节奏] 长消息 {count_words(text)} 词 > "
          f"{LONG_MESSAGE_WORD_LIMIT}，延迟 {LONG_MESSAGE_DELAY_SEC:.0f}s 再发")
    await asyncio.sleep(LONG_MESSAGE_DELAY_SEC)
    return True
