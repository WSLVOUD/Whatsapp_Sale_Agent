"""客户对业务员消息发表情（WhatsApp reaction）的落库与实时推送。

UltraMsg 的 message_reaction 事件形如：
    {"event_type":"message_reaction",
     "data":{"id":"<被引用的消息 msgid>", "body":"👍", "from":"...", "to":"...",
             "fromMe":false, "time":...}}

n8n 会把同一条原消息当成“自己事件”跳过，所以 reaction 必须在 durable_event
入口单独处理，不能依赖后续消息入库链路。
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime

import aiohttp
import aiomysql

from common_func.client_data import get_db_connection
from common_func.reliability import _unwrap, normalize_event


def _text(value) -> str:
    """只接受标量；Provider 偶尔把 body 写成对象，不能把 dict 当表情。"""
    if isinstance(value, (str, int, float)):
        return str(value).strip()
    return ""


def _reaction_parts(payload: dict) -> dict:
    # Provider 的真实投递有两层：n8n 把它包成 webhook item
    #   {headers, params, query, body: {event_type, data: {id, body, from, ...}}}
    # 早期实现只读 payload["data"]，于是 emoji/from 永远为空，
    # 每个真实表情都被当成“空 reaction（取消）”丢掉。
    # 这里复用 normalize_event 的同一套解包规则，避免第二套解析。
    norm = normalize_event(payload or {})
    body = _unwrap(payload or {})
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    return {
        "event_type": str(norm.get("event_type") or ""),
        "target_msgid": str(
            _text(data.get("id")) or _text(data.get("msgid"))
            or norm.get("provider_msg_id") or "").strip(),
        "emoji": (_text(data.get("body")) or _text(data.get("reaction"))
                  or _text(body.get("body")) or "")[:32],
        "from_me": bool(data.get("fromMe")),
        "from": _text(data.get("from")),
        "to": _text(data.get("to")),
    }


async def _notify_6003(row: dict, target_msgid: str, reaction: str, when: str) -> None:
    base = (os.getenv("FOLLOWER_BASE_URL") or "http://127.0.0.1:6003").rstrip("/")
    payload = {
        "phone": row.get("phone_number") or "",
        "chat": row.get("chat") or "",
        "role": row.get("role") or "",
        "recipient": row.get("recipient") or "",
        "msg_id": target_msgid,
        "reaction": reaction or "",
        "time": when,
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{base}/follower/notify_new_msg",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=3),
            ) as resp:
                if resp.status != 200:
                    print(f"[表情] 实时推送失败: HTTP {resp.status}")
    except Exception as e:
        print(f"[表情] 实时推送异常（忽略）: {type(e).__name__}: {e}")


async def handle_reaction(payload: dict) -> dict:
    """把 reaction 写到目标消息行；返回 {handled, target_msgid, reaction, row}。"""
    parts = _reaction_parts(payload)
    if parts["event_type"] != "message_reaction" or not parts["target_msgid"]:
        return {"handled": False, "reason": "not_reaction"}
    print(f"[表情] 收到 reaction target={parts['target_msgid'][-24:]} "
          f"from={parts['from']} fromMe={parts['from_me']} "
          f"emoji={parts['emoji'].encode('unicode_escape').decode('ascii')}")

    target = parts["target_msgid"]
    emoji = parts["emoji"]
    # 空的 reaction 事件有多种来源（取消、Provider 重放/兼容事件，甚至重复投递）。
    # 之前把空 body 当成“取消”，结果刚刚显示的表情被后面的空事件清掉。
    # 这里对空事件只记录、不写库；真正取消时下一次非空事件会覆盖。
    if not emoji:
        print(f"[表情] 收到空 reaction（忽略，不清空已有表情）target={target[-24:]}")
        return {"handled": False, "reason": "empty_reaction", "target_msgid": target}
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id, phone_number, recipient, role, chat, message_time "
                    "FROM chat_history_archive WHERE msgid=%s LIMIT 1",
                    (target,),
                )
                row = await cur.fetchone()
                if not row:
                    return {"handled": False, "reason": "target_not_found", "target_msgid": target}
                await cur.execute(
                    "UPDATE chat_history_archive SET reaction=%s WHERE id=%s",
                    (emoji or None, row["id"]),
                )
            await conn.commit()
    except Exception as e:
        print(f"[表情] 落库失败: {type(e).__name__}: {e}")
        raise

    when = (row.get("message_time") or datetime.now()).isoformat()
    await _notify_6003(row, target, emoji, when)
    _log_emoji = emoji.encode("unicode_escape").decode("ascii") if emoji else "cancelled"
    print(f"[表情] {row.get('phone_number')} 对 {target[-18:]} 表态: {_log_emoji}")
    return {"handled": True, "target_msgid": target, "reaction": emoji, "row": row}
