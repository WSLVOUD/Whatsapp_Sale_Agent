"""Phase 25 · 成交后测试端点（从 executor 抽出）。"""
import asyncio
from datetime import datetime

from fastapi import Query


async def impl_post_deal_pending(ChatID: str = Query(..., description="客户号码")):
    """本地测试：取出「客户没回复 → 自动开场」生成的消息（取完即清空）。"""
    from agent_runtime import executor as _ex
    items = _ex._pending_auto_start.pop(ChatID, [])
    return {"count": len(items), "data": items}


async def impl_post_deal_start(
    ChatID: str = Query(..., description="客户号码"),
    recipient: str = Query("flori.fan", description="归属业务员"),
    product: str = Query("LED", description="买的是什么：LED / LCD / IFP"),
    send_letter: bool = Query(False, description="是否真的发感谢信（测试号会失败）"),
):
    """测试页面点「成交后」：改状态、可选发感谢信、挂自动开场任务。"""
    from agent_runtime import executor as _ex
    phone = ChatID if ChatID.endswith("@c.us") or ChatID.endswith("@lid") else ChatID + "@c.us"

    await _ex._AgentData().ensure_deal_customer(phone, recipient, product)

    thanks = None
    if send_letter:
        try:
            from services.thanks_service import send_deal_thanks
            thanks = await send_deal_thanks(phone=phone, recipient=recipient)
        except Exception as e:
            thanks = {"sent": False, "reason": "error", "detail": str(e)[:200]}

    letter = ""
    try:
        from wa_send import load_thanks_letter
        letter = load_thanks_letter(recipient)
    except Exception:
        pass

    try:
        _started_at = datetime.now()
        asyncio.create_task(
            _ex._post_deal_auto_start(phone, recipient, product, _started_at))
        print(f"[自动开场] 已挂后台任务: {phone} "
              f"等待 {_ex.POST_DEAL_SILENT_WAIT:.0f} 秒")
    except Exception as _e:
        print(f"[自动开场] 挂任务失败（不影响主流程）: {_e}")

    return {
        "status": "success",
        "phone": phone,
        "state_follow": 3,
        "post_deal_stage": 0,
        "recipient": recipient,
        "product": product,
        "thanks": thanks,
        "letter": letter,
        "auto_start_after": _ex.POST_DEAL_SILENT_WAIT,
    }
