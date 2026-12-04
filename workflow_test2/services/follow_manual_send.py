"""Phase 25 · CRM 人工发送（从 follow_system_service 抽出）。"""
import asyncio


from services.follow_customer_ops import (
    impl_read_owner as read_owner,
    mark_human_sent,
)


async def impl_manual_send(
    phone: str  = "",
    body: str  = "",
    recipient: str  = "",
    quoted_msg_id: str  = "",
    action_id: str  = "",
):
    text = (body or "").strip()
    if not phone or not text:
        return {"state": "failed", "response": "phone 与 body 不能为空"}

    # 客户地址不是纯手机号：@lid/@g.us/@newsletter 都是不同实体。
    # chat_id 用于落库/会话身份（保留后缀），provider_to 只用于 Provider 发送。
    from services.phone_identity import resolve_chat_identity
    ident = await resolve_chat_identity(phone)
    if not ident.get("sendable"):
        return {"state": "failed",
                "response": f"unsupported_chat:{ident.get('reason') or 'not_sendable'}"}
    chat_id = ident["chat_id"]
    provider_to = ident["provider_to"]

    rec = (recipient or "").strip()
    if not rec:
        try:
            owners = await read_owner(phone=chat_id)
            recs = owners.get("recipients") or []
            if len(recs) != 1:
                return {"state": "failed",
                        "response": "该客户归属不唯一，需指定 recipient"}
            rec = recs[0]
        except Exception as e:
            return {"state": "failed", "response": f"归属查询失败: {type(e).__name__}"}

    from wa_send import WHATSAPP_ACCOUNTS
    from services.message_port import send_text_detailed as _port_send_detailed
    from services import outbox_service as _obs

    _instance = (WHATSAPP_ACCOUNTS.get(rec) or {}).get("instance_id", "")
    _prep = {"oid": None, "proceed": True, "reason": "ok"}
    try:
        _prep = await _obs.begin(
            "crm_manual", _instance, rec, chat_id, "text",
            {"text": text, "sender_type": "human", "quoted_msg_id": quoted_msg_id},
            business_action_id=(action_id or None), dispatch="inline")
    except Exception as _be:
        print(f"[人工发送] Outbox 登记失败，禁止直发: {type(_be).__name__}")
        return {"state": "failed", "response": "outbox_unavailable"}
    if not _prep.get("proceed", True):
        reason = str(_prep.get("reason") or "outbox_blocked")
        if reason.startswith("duplicate") or reason == "queued_for_worker":
            return {"state": "duplicate", "response": reason,
                    "outbox_id": _prep.get("oid"), "phone": chat_id, "recipient": rec}
        return {"state": "failed", "response": f"outbox_blocked:{reason}",
                "outbox_id": _prep.get("oid"), "phone": chat_id, "recipient": rec}

    # 稳定发送身份：同一次发送的即时推送 / UltraMsg 回显 / 历史拉取都用它，
    # 前端据此把三条路径合并成一条气泡。
    _cid = f"crm_manual:{(action_id or _prep.get('oid') or '')}"
    # Provider 仍用「> 」文本引用块（历史经验：quotedMsgId 经常引用不上）。
    # quoted_msg_id 只用于本地落库/精确跳转，不传给 WhatsApp。
    r = await asyncio.to_thread(
        _port_send_detailed, rec, provider_to, text, "", (action_id or _cid))
    try:
        await _obs.end(_prep.get("oid"), r.get("outcome") or "unknown",
                       r.get("provider_id") or "", r.get("error") or "")
    except Exception:
        pass
    if r.get("outcome") != "accepted":
        return {"state": "failed", "outcome": r.get("outcome"),
                "response": r.get("error") or "发送失败"}

    await mark_human_sent(chat_id, rec)
    # 发送方自己先落一条记录（带 client_id）。
    # 以前只等 UltraMsg 回显落库，导致回显那一行没有发送方身份，
    # 前端本地乐观气泡与回显行永远合并不上。
    try:
        from services.sent_record_service import save_sent as _save_sent
        await _save_sent(chat_id, rec, text, client_id=_cid,
                         quoted_msgid=quoted_msg_id)
    except Exception as _se:
        print(f"[人工发送] 写发送记录失败（不影响发送）: {type(_se).__name__}: {_se}")
    try:
        from dbmysql.outbound_origin import record as _record
        await _record(r.get("provider_id") or "", chat_id, rec, "human")
    except Exception as _oe:
        print(f"[人工发送] 来源登记失败（忽略）: {_oe}")

    return {"state": "success", "provider_id": r.get("provider_id") or "",
            "client_id": _cid,
            "phone": chat_id, "provider_to": provider_to,
            "recipient": rec, "ai_state": 0, "takeover": True}
