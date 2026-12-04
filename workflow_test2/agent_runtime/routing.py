"""Phase 25 · Agent 选择（从 executor 抽出的纯路由逻辑）。

行为与 `executor.pick_agent_by_state` 完全一致；executor 保留同名 re-export，
避免调用方和测试的导入路径变化。
"""
import re


async def pick_agent_by_state(input_text: str, recipient: str = ""):
    """根据客户当前跟进状态选择 Agent。

    优先级：
      state_follow == 3（成交客户）→ post_deal_agent
      业务员打开“跟踪反馈” → followup_agent
      其他/查不到/出错 → manager（售前 Turing）
    任何异常都退回售前，绝不让对话中断。
    """
    try:
        m = re.search(r"ChatID:\s*([^\s\n]+)", input_text or "")
        if not m:
            from agents_team.sale_team import manager
            return manager
        chat_id = m.group(1).strip()

        from agent_runtime.registry import resolve_agent
        return await resolve_agent(
            chat_id, chain="main", recipient=recipient)
    except Exception as e:
        print(f"[agent切换] 查询状态失败，退回售前 Agent: {e}")

    from agents_team.sale_team import manager
    return manager
