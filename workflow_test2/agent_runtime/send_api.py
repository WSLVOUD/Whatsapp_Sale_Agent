"""Phase 25 · 统一发送/查重（从 executor 抽出）。"""
from typing import Optional

from fastapi import Query


async def impl_unified_send(ChatID: Optional[str] = Query(None, description="客户号码"),
                            text: Optional[str] = Query(None, description="要发送的文本"),
                            source: str = Query("n8n", description="来源"),
                            recipient: Optional[str] = Query(None, description="业务账号"),
                            action_id: Optional[str] = Query(None, description="审批动作ID")):
    try:
        if not (ChatID or "").strip() or not (text or "").strip():
            print(f"[统一发送] 参数缺失 ChatID={ChatID!r} text_len={len(text or '')}")
            return {"ok": False, "info": "missing_param"}
        from services.unified_send_service import send_via_unified
        ok, info = await send_via_unified(
            ChatID, text, source=source, recipient=recipient,
            action_id=action_id)
        return {"ok": ok, "info": info}
    except Exception as e:
        print(f"[统一发送] 接口异常: {type(e).__name__}: {e}")
        return {"ok": False, "info": f"{type(e).__name__}: {e}"[:150]}


async def impl_should_send(ChatID: str, text: str):
    try:
        from services.reply_dedupe import is_duplicate
        dup = await is_duplicate(ChatID, text)
        return {"send": (not dup), "reason": "duplicate" if dup else "ok"}
    except Exception as e:
        print(f"[查重] 失败（放行）: {type(e).__name__}: {e}")
        return {"send": True, "reason": "error"}
