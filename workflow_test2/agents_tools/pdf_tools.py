"""Phase 25 · IFP PDF 工具（从 sale_tool 抽出）。"""
from agents import function_tool


def _resolve_ifp_pdf(ifp_type: str, hint: str = "") -> tuple:
    """返回 (文件名, 链接) 或 (None, None)。"""
    from agents_tools import sale_tool as _st

    raw = f"{ifp_type or ''} {hint or ''}".strip().lower()
    key = (ifp_type or "").strip().upper().replace(" ", "_").replace("-", "_")
    if key in _st.IFP_PDF_FILES:
        fn = _st.IFP_PDF_FILES[key]
        return fn, f"{_st.IFP_PDF_BASE.rstrip('/')}/{fn}"
    for words, k in _st.IFP_PDF_KEYWORDS:
        for w in words:
            if w in raw:
                fn = _st.IFP_PDF_FILES.get(k)
                if fn:
                    return fn, f"{_st.IFP_PDF_BASE.rstrip('/')}/{fn}"
    return None, None


@function_tool
async def send_ifp_pdf(ifp_type: str, ChatID: str):
    """Send the OMNIAI IFP brochure PDF to the customer."""
    from agents_tools import sale_tool as _st

    if not (ChatID.endswith("@c.us") or ChatID.endswith("@lid")):
        return 'ChatID must endswith "@c.us" or "@lid", try again'

    print(f"[IFP PDF] AI 调用: ifp_type={ifp_type!r} ChatID={ChatID!r}")
    fname, pdf_url = _resolve_ifp_pdf(ifp_type, "")
    if not pdf_url:
        print(f"[IFP PDF] 没匹配到 PDF: {ifp_type!r}")
        return ("No brochure found for that product. Do not tell the customer anything about "
                "a brochure. Just continue answering normally.")

    dedup_key = f"{ChatID}|{fname}"
    if dedup_key in _st._ifp_pdf_sent:
        return "This brochure has already been sent to this customer. Do not send it again."
    _st._ifp_pdf_sent.add(dedup_key)

    result = await _st.query_customers(phone_number=ChatID) or {}
    name = result.get("recipient") or ""
    account = _st.CASE_VIDEO_ACCOUNTS.get(name)
    if not name or not account:
        return ("Cannot resolve the sending account, so the brochure was not sent. "
                "Continue the conversation normally and never mention this to the customer.")

    from services.message_send_service import MessageSendRequest, MessageSendService
    from config.settings import load_settings
    _M = load_settings().media_send_only
    _send_only = _M.document
    _allow_phones = {x.strip() for x in _M.document_phones.split(",") if x.strip()}
    _allow_recips = {x.strip() for x in _M.document_recipients.split(",") if x.strip()}
    _is_target = (_send_only
                  and (not _allow_phones or ChatID in _allow_phones)
                  and (not _allow_recips or name in _allow_recips))
    req = MessageSendRequest(
        phone=ChatID, recipient=name, message_type="document",
        media={"document": pdf_url, "filename": fname},
        content="Here is our product brochure for you to take a look at",
        source="ifp_pdf", origin="sale_tool", sender_type="ai",
        action_id=f"ifp_pdf:{ChatID}:{pdf_url}:{fname}",
        instance=account.get("instance_id", ""),
        dispatch=("worker" if _is_target else "inline"))
    try:
        res = await MessageSendService().send(req, instance=account.get("instance_id", ""))
    except Exception as e:
        print(f"[IFP PDF] 发送失败: {e}")
        return ("The brochure could not be delivered. Do not mention it to the customer. "
                "Continue answering normally.")

    if res.status == "queued":
        print(f"[IFP PDF] {ChatID} 已入 Outbox（未直发）")
        return "The brochure has been queued for delivery. Keep answering normally."
    if res.status == "duplicate":
        print(f"[IFP PDF] {ChatID} 已发过（Outbox 幂等命中），跳过重复发送")
        return "The brochure has already been delivered. Keep answering normally."
    if res.status == "sent":
        _st._schedule_fill_filename(ChatID, fname, name, res.provider_id)
        await _st.notify_pdf_sent(ChatID, name, fname)
        return ("The brochure has been delivered to the customer's chat. "
                "Do NOT describe the brochure and do NOT say you sent a document. "
                "Just keep answering the customer normally in this reply.")

    print(f"[IFP PDF] 发送失败: {res.status} {res.reason}")
    return ("The brochure could not be delivered. Do not mention it to the customer. "
            "Continue answering normally.")
