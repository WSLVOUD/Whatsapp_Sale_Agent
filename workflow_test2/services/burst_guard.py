"""生成期间「客户又发消息」的兜底闸门（跨进程、基于数据库）。

背景
----
`services/reply_debounce.py` 只能合并「同一时刻在等」的请求：
客户 21:22:02 发「Yes」，21:22:14 又发「All in one package」，
中间隔了 12 秒，第一轮早就过闸开始生成，于是两轮各回一条，
内容还高度相似（都在问同一个报价的细节）。

做法
----
请求开始时记下「当前最后一条客户消息」的归一化文本；
生成结束、真正要交付前再查一次：
    · 文本没变  → 正常发送
    · 文本变了  → 说明客户在生成期间又说了话，这条回复已经过期，丢弃
                  由触发最新消息的那一轮统一回答（它读的是完整历史）

这样即使客户隔十几秒补一句，也只会有一条回复。
"""
from __future__ import annotations

import re

_ROLE_PREFIX = re.compile(r"^\s*(user|ai|assistant|customer)\s*:\s*", re.I)

# 只取最近几条，够判断「最新一条客户消息」即可
_LOOKBACK = 8


def normalize_text(text: str) -> str:
    """去掉角色前缀、压缩空白、统一大小写；纯空白返回空串。"""
    s = _ROLE_PREFIX.sub("", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower()


def _pick_latest(rows) -> str:
    for row in rows:
        chat = row.get("chat") if isinstance(row, dict) else row[0]
        text = normalize_text(chat)
        if text:
            return text
    return ""


async def latest_user_text(phone: str) -> str:
    """返回该客户最近一条「非空」入站消息的归一化文本。

    查询失败返回空串（调用方按「无法判断」处理，不拦截发送）。
    """
    if not phone:
        return ""
    try:
        from dbmysql.repositories.connection_helpers import get_db_connection
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT chat FROM conversations "
                    "WHERE phone_number=%s AND role='user' "
                    "ORDER BY id DESC LIMIT %s",
                    (phone, _LOOKBACK),
                )
                rows = await cur.fetchall()
        return _pick_latest(rows or [])
    except Exception as e:  # noqa: BLE001
        print(f"[合并] 读取最新客户消息失败（不拦截）: {type(e).__name__}: {e}")
        return ""


async def superseded(phone: str, mark: str) -> bool:
    """生成期间客户是否又发了新消息（mark 为空时不做判断）。"""
    if not phone or not mark:
        return False
    current = await latest_user_text(phone)
    if not current:
        return False
    return current != mark
