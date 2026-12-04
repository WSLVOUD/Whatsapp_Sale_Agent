"""Phase 25 · Agent 模式切换（从 follow_system_service 抽出）。

Phase 36：新增 `activation`（激活客户AI）——只有激活客户（state=1）可切；
机制完全复用跟踪反馈，区别是开启时先发一条定制开场（之后按跟踪反馈走）。
"""

from services.follow_data_access import (
    get_agent_mode,
    get_followup_flags,
    set_agent_mode,
)
from services.kickoff_service import kickoff_async
from services.thanks_service import maybe_send_deal_thanks

_FOLLOWUP_MODES = ("followup", "activation")


async def impl_read_agent_mode(
    phone: str  = "",
    recipient: str  = "",
):
    return {
        "state": "success",
        "phone": phone,
        "agent_mode": await get_agent_mode(phone=phone, recipient=recipient or None),
    }


async def _state_follow(phone: str):
    try:
        from services.customer_owner_service import CustomerOwnerService
        value = await CustomerOwnerService().state_follow(phone)
        return int(value) if value is not None else None
    except Exception as e:
        print(f"[Agent切换] 读取客户状态失败（跳过状态校验）: {e}")
        return None


async def impl_write_agent_mode(
    phone: str  = "",
    mode: str  = "",
    recipient: str  = "",
):
    from services import follow_system_service as _fs

    if mode not in ("turing", "followup", "post_deal", "activation"):
        return {"state": "failed",
                "response": "mode 只能是 turing/followup/post_deal/activation"}

    if mode == "followup":
        flags = await get_followup_flags(phone=phone, recipient=recipient or None)
        if not flags["profile_confirmed"]:
            return {"state": "failed", "response": "请先确认 AI 画像正确，再切到跟踪反馈"}

    if mode == "activation":
        state_follow = await _state_follow(phone)
        if state_follow is not None and state_follow != 1:
            return {"state": "failed",
                    "response": "只有「激活客户」才能使用激活客户AI，请先把客户转为激活客户"}
        if not (recipient or "").strip():
            return {"state": "failed", "response": "缺少业务员账号，无法开启激活客户AI"}

    ok = await set_agent_mode(phone=phone, mode=mode, recipient=recipient or None)
    if not ok:
        return {"state": "failed", "response": "写入失败，请检查 phone"}

    labels = {"turing": "售前 Turing", "followup": "跟踪反馈",
              "post_deal": "成交后售后", "activation": "激活客户AI"}
    _ai_ok = await _fs._force_ai_on(phone, recipient or "")
    if not _ai_ok:
        print(f"[Agent切换] {phone}/{recipient} 强制开启 AI 失败（继续切换）")

    if mode in _FOLLOWUP_MODES:
        # 激活客户AI 的客户画像默认按「毫无回应的客户」生成计划
        await _fs._on_followup_enabled(
            phone, recipient or "",
            customer_type=("毫无回应的客户" if mode == "activation" else None))
    else:
        from services.followup_plan_service import clear_next, cancel_pending_steps
        await clear_next(phone, f"Agent 切换为 {mode}", recipient=recipient or None)
        await cancel_pending_steps(
            phone, f"Agent 切换为 {mode}", recipient=recipient or "")

    thanks = None
    if mode == "post_deal":
        thanks = await maybe_send_deal_thanks(
            phone=phone, recipient=recipient or None)
        if thanks and thanks.get("sent"):
            print(f"[感谢信] {phone} 已发感谢信，跳过 kickoff")
            return {
                "state": "success", "phone": phone, "agent_mode": mode,
                "ai_state": 1, "followup_state": 0, "thanks": thanks,
                "response": "已切换到成交后售后 AI，感谢信已发给客户",
            }

    if mode == "activation":
        # 首条消息由激活客户AI 自己发（每客户一次），不再走通用 kickoff。
        try:
            from services import activation_ai
            activation_ai.schedule_intro(phone, recipient or "")
        except Exception as e:
            print(f"[激活AI] 首条消息调度失败（忽略）: {type(e).__name__}: {e}")
        return {
            "state": "success", "phone": phone, "agent_mode": mode,
            "ai_state": 1, "followup_state": 1, "thanks": None,
            "response": "已开启激活客户AI，正在发送第一条介绍，之后每 24 小时按跟踪反馈机制跟进",
        }

    kickoff_async(phone, reason=("followup_on" if mode == "followup"
                                 else "post_deal_on" if mode == "post_deal"
                                 else "agent_switch"), recipient=recipient)
    return {
        "state": "success", "phone": phone, "agent_mode": mode,
        "ai_state": 1, "followup_state": 1 if mode == "followup" else 0,
        "thanks": thanks,
        "response": f"已切换到{labels[mode]}，正在按上下文发第一条",
    }
