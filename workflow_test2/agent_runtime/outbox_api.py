"""Phase 25 · n8n 文本 Outbox 入口（从 executor 抽出）。"""
from typing import Optional

from fastapi import Form

from agent_runtime.context import INTERNAL_NOTIFY_NUMBERS
from services.message_send_service import MessageSendService
from agent_runtime.gates import deny_reason as _ai_gate_deny_reason
from services import gate_metrics as ai_gate


async def impl_agent_outbox_send(
    instance: str = Form(...),
    to: str = Form(...),
    text: str = Form(...),
    source: str = Form("n8n"),
    action_id: Optional[str] = Form(None),
):
    from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
    instance = (instance or "").strip()
    to = (to or "").strip()
    text = text or ""
    if not instance or not to or not text.strip():
        return {"ok": False, "info": "missing_param"}

    recipient = next(
        (r for r, a in CASE_VIDEO_ACCOUNTS.items()
         if isinstance(a, dict) and a.get("instance_id") == instance), "")
    if not recipient:
        return {"ok": False, "info": "unknown_instance"}

    if to not in INTERNAL_NOTIFY_NUMBERS:
        _deny = await _ai_gate_deny_reason(to, recipient)
        if _deny:
            try:
                ai_gate.record(_deny, to, recipient)
            except Exception:
                pass
            print(f"[outbox_send] 闸门拒绝 {to}/{recipient}: {_deny}")
            return {"ok": True, "info": f"skipped:{_deny}", "queued": False}

    from services.message_idempotency_service import fallback_action_id
    _bid = action_id or fallback_action_id(
        "n8n_text", instance, recipient, to, "text", text)

    from services.message_send_service import MessageSendRequest
    from agent_runtime.context import context_from
    _ctx = context_from(to, recipient, instance, source)
    _req = MessageSendRequest(
        phone=_ctx.phone, recipient=_ctx.recipient, message_type="text",
        content=text,
        source="n8n_text", origin="agents_outbox_send",
        sender_type="n8n", instance=_ctx.instance, action_id=_bid,
        business_context={"source": _ctx.source},
    )
    _res = await MessageSendService().send(_req, bypass_permission=True)

    if _res.status == "duplicate":
        return {"ok": True, "info": _res.reason or "duplicate",
                "queued": False, "outbox_id": _res.outbox_id}
    if _res.status == "queued":
        return {"ok": True, "info": "queued_for_worker",
                "queued": True, "outbox_id": _res.outbox_id}
    if _res.status == "rejected":
        return {"ok": False, "info": _res.reason or "rejected",
                "outbox_id": _res.outbox_id}
    if _res.status == "sent":
        return {"ok": True, "info": f"ok:{_res.provider_id}",
                "outbox_id": _res.outbox_id}
    return {"ok": False, "info": (_res.reason or _res.status)[:200],
            "outbox_id": _res.outbox_id}
