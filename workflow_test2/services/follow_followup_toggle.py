"""Phase 25 · 跟踪反馈开关/计划重建（从 follow_system_service 抽出）。"""
import asyncio


from services.follow_data_access import (
    clear_takeover,
    get_followup_flags,
    set_agent_mode,
    set_ai_state,
    set_followup_state,
)
from services.kickoff_service import kickoff_async


async def _reset_followup_plan(phone: str, recipient: str) -> None:
    try:
        from services.followup_plan_service import pause_pending_steps, clear_next
        n = await pause_pending_steps(phone, recipient)
        await clear_next(phone, "重新开启跟踪反馈，旧排期先冻结", recipient=recipient)
        print(f"[跟踪反馈] {phone}/{recipient} 旧计划已暂停 {n} 步（等新计划替换）")
    except Exception as e:
        print(f"[跟踪反馈] 暂停旧计划失败（忽略）: {type(e).__name__}: {e}")


async def _regenerate_followup(phone: str, recipient: str,
                               customer_type: str | None = None) -> bool:
    try:
        from services.agent_data_service import AgentDataService
        state_follow = 1
        rows = await AgentDataService().conversation_chats(phone, recipient, 40)
        from services.customer_owner_service import CustomerOwnerService
        _sf = await CustomerOwnerService().state_follow(phone)
        if _sf is not None:
            state_follow = int(_sf)
        rows.reverse()
        dialog = "\n".join(str(r) for r in (rows or []))
        if not dialog.strip():
            print(f"[跟踪反馈] {phone} 没有聊天记录，跳过自动生成")
            return False
        from agent_runtime import _suggestions_impl
        from agent_runtime.composition import build_ports
        await _suggestions_impl(
            ports=build_ports(), input=dialog, state=state_follow, customer_type=customer_type,
            chat_id=phone, recipient=recipient)
        n = await AgentDataService().pending_step_count(phone, recipient)
        print(f"[跟踪反馈] {phone}/{recipient} 已重新生成计划与话术（新待发送 {n} 步）")
        return n > 0
    except Exception as e:
        print(f"[跟踪反馈] 重新生成失败（忽略）: {type(e).__name__}: {e}")
        return False


async def _on_followup_enabled(phone: str, recipient: str,
                               customer_type: str | None = None) -> None:
    await _reset_followup_plan(phone, recipient)
    if not recipient:
        return

    async def _job():
        ok = await _regenerate_followup(phone, recipient, customer_type)
        if ok:
            return
        try:
            from services.followup_plan_service import resume_paused_steps
            back = await resume_paused_steps(phone, recipient)
            print(f"[跟踪反馈] 生成失败，恢复旧计划 {back} 步")
        except Exception as e:
            print(f"[跟踪反馈] 恢复旧计划失败: {type(e).__name__}: {e}")

    asyncio.create_task(_job())


async def impl_write_followup_state(
    phone: str  = "",
    enabled: int  = "",
    recipient: str  = "",
):
    if enabled not in (0, 1):
        return {"state": "failed", "response": "enabled 只能是 1 或 0"}
    flags = await get_followup_flags(phone=phone, recipient=recipient or None)
    if enabled == 1 and not flags["profile_confirmed"]:
        return {"state": "failed", "response": "请先确认 AI 画像正确，再开启跟踪反馈"}
    ok = await set_followup_state(
        phone=phone, enabled=enabled, recipient=recipient or None)
    if not ok:
        return {"state": "failed", "response": "更新失败，请检查 phone 是否正确"}
    flags = await get_followup_flags(phone=phone, recipient=recipient or None)
    if enabled == 1:
        await set_ai_state(phone=phone, enabled=1, recipient=recipient or None)
        try:
            if recipient:
                await clear_takeover(phone, recipient)
        except Exception as _ce:
            print(f"[跟踪反馈] 解除接管失败（忽略）: {_ce}")
        try:
            await set_agent_mode(phone=phone, mode="followup",
                                 recipient=recipient or None)
        except Exception as _me:
            print(f"[跟踪反馈] 写 agent_mode 失败（忽略）: {_me}")
        await _on_followup_enabled(phone, recipient or "")
        kickoff_async(phone, reason="followup_on", recipient=recipient)
    else:
        try:
            await set_agent_mode(phone=phone, mode="turing",
                                 recipient=recipient or None)
        except Exception as _me:
            print(f"[跟踪反馈] 退回 turing 失败（忽略）: {_me}")
        from services.followup_plan_service import clear_next, cancel_pending_steps
        await clear_next(phone, "跟踪反馈已关闭", recipient=recipient or None)
        await cancel_pending_steps(
            phone, "跟踪反馈已关闭", recipient=recipient or "")
    return {
        "state": "success", "phone": phone,
        "profile_confirmed": flags["profile_confirmed"],
        "followup_state": flags["followup_state"],
        "response": ("跟踪反馈 AI 已开启，正在按客户类型发第一条" if enabled
                     else "跟踪反馈 AI 已关闭"),
    }
