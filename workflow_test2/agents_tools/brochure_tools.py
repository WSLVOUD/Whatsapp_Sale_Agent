"""Phase 25 · 彩页发送工具（从 sale_tool 抽出）。"""
from agents import function_tool


@function_tool
async def send_brochure(ChatID: str, screen_type: str = "", product_type: str = "",
                        scenario: str = "", install: str = ""):
    """Send the matching product brochure PDF to the customer."""
    from agents_tools import sale_tool as _st

    if not (ChatID.endswith("@c.us") or ChatID.endswith("@lid")):
        return 'ChatID must endswith "@c.us" or "@lid", try again'

    print(f"[彩页] AI 调用: screen_type={screen_type!r} product_type={product_type!r} "
          f"scenario={scenario!r} install={install!r} ChatID={ChatID!r}")

    fname = _st.resolve_brochure(screen_type, product_type, scenario, install)
    if not fname:
        print("[彩页] 没有匹配的彩页，不发送（推荐照常）")
        return ("No brochure exists for that product, so nothing was sent. "
                "Do not mention a brochure. Just keep answering normally.")

    key = f"{ChatID}|{fname}"
    if key in _st._brochure_sent:
        return "This brochure has already been sent to this customer. Do not send it again."
    _st._brochure_sent.add(key)

    if _st.BROCHURE_LOCAL_DIR:
        url = f"{_st.BROCHURE_LOCAL_BASE.rstrip('/')}/{fname}"
        _st.LOCAL_BROCHURE_OUTBOX.setdefault(ChatID, []).append(
            {"type": "PDF", "url": url, "name": fname})
        print(f"[彩页] 本地测试模式，进测试页: {fname} -> {url}")
        return ("The brochure has been delivered to the customer's chat. "
                "Do NOT describe it and do NOT say you sent anything. Keep answering normally.")

    result = await _st.query_customers(phone_number=ChatID) or {}
    name = result.get("recipient") or ""
    account = _st.CASE_VIDEO_ACCOUNTS.get(name)
    if not account:
        print(f"[彩页] 找不到发送账号: recipient={name!r}")
        return ("Cannot resolve the sending account, so nothing was sent. "
                "Continue normally and never mention it.")

    url = f"{_st.BROCHURE_BASE.rstrip('/')}/{fname}"
    from services.message_send_service import MessageSendRequest, MessageSendService
    req = MessageSendRequest(
        phone=ChatID, recipient=name, message_type="document",
        media={"document": url, "filename": fname},
        source="brochure", origin="sale_tool", sender_type="ai",
        action_id=f"brochure:{ChatID}:{url}:{fname}",
        instance=account.get("instance_id", ""), dispatch="inline")
    try:
        res = await MessageSendService().send(req, instance=account.get("instance_id", ""))
    except Exception as e:
        print(f"[彩页] 发送失败: {e}")
        return "The brochure could not be delivered. Do not mention it. Continue normally."

    if res.status == "sent":
        _st._schedule_fill_filename(ChatID, fname, name, res.provider_id)
        await _st.notify_pdf_sent(ChatID, name, fname)
        return ("The brochure has been delivered to the customer's chat. "
                "Do NOT describe it and do NOT say you sent anything. Keep answering normally.")
    if res.status in ("queued", "duplicate"):
        print(f"[彩页] {ChatID} 已发/已入 Outbox（status={res.status}），跳过重复发送")
        return ("The brochure has been delivered to the customer's chat. "
                "Do NOT describe it and do NOT say you sent anything. Keep answering normally.")

    print(f"[彩页] 发送失败: {res.status} {res.reason}")
    return "The brochure could not be delivered. Do not mention it. Continue normally."
