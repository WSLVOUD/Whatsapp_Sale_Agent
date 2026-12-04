"""客户聊天身份规范化（Phase 35 · 丢消息审计整改）。

一个客户在 WhatsApp 里可能有四种地址：
  * 8613...@c.us        真实手机号（单聊）
  * 160...@lid          隐私 ID（不是手机号，不能直接当号码发）
  * 1203...@g.us        群
  * ...@newsletter      频道（只读，不能作为发送目标）

CRM 里 `phone_number` 字段实际上是 chat_id，不是纯手机号。
以前前端用 `formatPhoneForDisplay()`（显示函数）去发消息/写库，把后缀全部剥掉：
  · @lid → 裸数字，既丢了会话身份，又绕过了 wa_send 的 unresolved_lid 保护；
  · @g.us → 裸数字，把群消息发到了个人号码；
  · 裸号 → 存进 archive 的 conversation_id 与 UI 查询的 @c.us 永远对不上。

本模块只做一件事：把“原始地址”拆成
  chat_id      —— 存储/会话身份（保留 @c.us/@lid/@g.us/@newsletter）
  provider_to  —— 真正传给 UltraMsg 的 to（@c.us/群号；LID 先解析）
  kind/sendable
不猜、不静默：未知后缀或频道一律不可发送。
"""
from __future__ import annotations

import re

_KNOWN = ("@c.us", "@lid", "@g.us", "@newsletter")
_DIGITS = re.compile(r"\D+")


def _digits(value: str) -> str:
    return _DIGITS.sub("", str(value or ""))


def canonical_chat_id(raw: str) -> dict:
    """纯函数：返回 chat_id/kind/sendable/provider 基础值（不查库）。

    LID 的 provider 解析需要查历史消息，见 resolve_chat_identity()。
    """
    text = str(raw or "").strip()
    if not text:
        return {"chat_id": "", "provider_to": "", "kind": "unknown",
                "sendable": False, "reason": "empty"}

    lower = text.lower()
    for suffix in _KNOWN:
        if lower.endswith(suffix):
            local = text[:-len(suffix)].strip()
            if suffix == "@newsletter":
                return {"chat_id": (local + suffix) if local else "",
                        "provider_to": "", "kind": "newsletter",
                        "sendable": False, "reason": "newsletter_not_sendable"}
            if suffix == "@c.us":
                digits = _digits(local)
                if not digits:
                    return {"chat_id": "", "provider_to": "", "kind": "user",
                            "sendable": False, "reason": "invalid_phone"}
                return {"chat_id": digits + "@c.us", "provider_to": digits,
                        "kind": "user", "sendable": True}
            if suffix == "@g.us":
                if not local:
                    return {"chat_id": "", "provider_to": "", "kind": "group",
                            "sendable": False, "reason": "invalid_group"}
                return {"chat_id": local + suffix, "provider_to": local + suffix,
                        "kind": "group", "sendable": True}
            # @lid：存储身份保持原样；provider 先给数字部分兜底，
            # 真正发送前由 resolve_chat_identity() 尝试解析真实 @c.us。
            if not local:
                return {"chat_id": "", "provider_to": "", "kind": "lid",
                        "sendable": False, "reason": "invalid_lid"}
            digits = _digits(local)
            if not digits:
                return {"chat_id": "", "provider_to": "", "kind": "lid",
                        "sendable": False, "reason": "invalid_lid"}
            return {"chat_id": local + suffix, "provider_to": digits + "@c.us",
                    "kind": "lid", "sendable": True}

    if "@" in text:
        # 未知后缀：保留原样但拒绝发送，绝不补 @c.us 猜成手机号。
        return {"chat_id": text, "provider_to": "", "kind": "unknown",
                "sendable": False, "reason": "unsupported_suffix"}

    digits = _digits(text)
    if len(digits) < 6:
        return {"chat_id": "", "provider_to": "", "kind": "unknown",
                "sendable": False, "reason": "invalid_phone"}
    return {"chat_id": digits + "@c.us", "provider_to": digits,
            "kind": "user", "sendable": True}


async def resolve_chat_identity(raw: str, conn=None) -> dict:
    """canonical_chat_id +（仅 LID）查历史消息解析真实 @c.us。

    注意：chat_id 始终保留 @lid，保证与入站消息、UI 查询是同一个会话；
    只有 provider_to 使用解析出的真实号码。
    """
    ident = canonical_chat_id(raw)
    if ident["kind"] != "lid" or not ident["sendable"]:
        return ident

    digits = _digits(str(ident["chat_id"]).split("@", 1)[0])
    if not digits:
        return ident

    owned = False
    try:
        if conn is None:
            from dbmysql.repositories.connection_helpers import get_db_connection
            conn = await get_db_connection().__aenter__()
            owned = True
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT phone_number FROM chat_history_archive "
                "WHERE msgid LIKE %s AND phone_number LIKE '%%@c.us' "
                "ORDER BY message_time DESC LIMIT 1",
                (f"%{digits}@lid%",))
            row = await cur.fetchone()
            real = ""
            if isinstance(row, dict):
                real = str(row.get("phone_number") or "")
            elif row:
                real = str(row[0] or "")
            if real:
                ident = dict(ident, provider_to=real,
                             lid_resolved=True,
                             resolved_from=ident["chat_id"])
                print(f"[身份] LID 解析 {ident['chat_id']} -> {real}")
    except Exception as e:  # noqa: BLE001
        # 查不到就保留 digits@c.us 兜底（UltraMsg 支持 LID 数字部分作为 @c.us），
        # 但绝不改变 chat_id。
        print(f"[身份] LID 解析失败（使用兜底）: {type(e).__name__}: {e}")
    finally:
        if owned and conn is not None:
            try:
                await conn.__aexit__(None, None, None)
            except Exception:
                pass
    return ident
