"""Phase 25 · 跟进计划查询（从 executor 抽出）。"""
from fastapi import Query

from agent_runtime.text_utils import plan_time_visible
from agent_runtime.ports_bundle import RuntimePorts
from services.agent_data_service import AgentDataService as _AgentData


async def impl_get_followup_plan(
    ChatID: str = Query(..., description="客户号码"),
    recipient: str = Query(..., description="当前业务账号"),
    ports: RuntimePorts = None,
):
    if ports is None:
        raise ValueError("followup_plan requires RuntimePorts")
    try:
        from services.followup_plan_service import (
            get_next, reconcile_sent_steps, resume_paused_steps,
        )
        _ai_on = 1
        try:
            _ai_on = await ports.state_port.ai_state(ChatID, recipient)
        except Exception as _e:
            print(f"[计划] 读 ai_state 失败（按接入处理）: {_e}")
        if _ai_on:
            await resume_paused_steps(ChatID, recipient)
        recovered = await reconcile_sent_steps(ChatID, recipient)
        if recovered:
            print(f"[计划] 从聊天记录恢复 {ChatID}/{recipient} {recovered} 个已发送步骤")
        rows = await _AgentData().plan_steps(ChatID, recipient)

        plan = [{
            "no": r["step_no"],
            "at": (r["send_at"].strftime("%Y-%m-%d %H:%M")
                   if r["send_at"] and plan_time_visible(r, rows) else ""),
            "text": r["content"] or "",
            "text_zh": r["content_zh"] or "",
            "status": r["status"],
        } for r in rows]

        nx = await get_next(ChatID, recipient)
        quota_left = None
        quota_max = None
        try:
            from services import followup_quota_service as _fq
            quota_left = await _fq.remaining(ChatID, recipient)
            quota_max = _fq.MAX_PER_WINDOW
        except Exception as _qe:
            print(f"[计划] 查询剩余额度失败（忽略）: {_qe}")
        return {"state": "success", "plan": plan,
                "ai_on": bool(_ai_on),
                "quota_left": quota_left,
                "quota_max": quota_max,
                "next_at": str(nx.get("next_at")) if nx and nx.get("next_at") else ""}
    except Exception as e:
        print(f"[计划] 查询失败: {type(e).__name__}: {e}")
        return {"state": "failed", "plan": [], "next_at": "", "message": str(e)[:200]}
