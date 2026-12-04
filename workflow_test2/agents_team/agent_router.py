"""三个 Agent 的互斥选择器

一个客户同一时刻只有一个 Agent：agent_mode 直接就是答案，不再有 auto 推断。

    turing     → 售前 Turing（主链路 manager / IFP 链路 ifp_agent）
    followup   → 跟踪反馈
    activation → 激活客户AI（复用跟踪反馈 Agent，只有首条消息不同）
    post_deal  → 成交后售后

谁负责把 agent_mode 设对：
    新客户默认            → turing
    点「跟踪反馈」         → followup
    「转为成交客户」       → post_deal
    从成交转出/掉公海/无效 → turing

主链路（/agents/sales）和 IFP 链路（/ifp/sales）都调这里，行为一致。
"""
from agents_team.agent_registry import (
    agent_for_mode,
    default_agent,
    MODE_FOLLOWUP,
    MODE_POST_DEAL,
    MODE_TURING,
    VALID_MODES,
    agent_names,
)

import os
from config.settings import load_settings

# Phase 28：组合根注册内置 Agent；Registry 不再直接导入具体 Agent。
import agents_team.bootstrap  # noqa: F401,E402

AGENT_NAMES = agent_names()

# Phase 15.7：默认使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_CRM_CLIENT = None


def _crm_client():
    global _CRM_CLIENT
    if _CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _CRM_CLIENT = get_shared_crm_client()
    return _CRM_CLIENT


def mode_source() -> str:
    """Phase 3 · Task 3.13：agent_mode 读取来源。

    `db`（默认）→ 保持原行为，直连 dbmysql；
    `crm`      → 通过 CRM Client 读 6001；失败时回退 DB 并记录，绝不改变 Agent 选择结果。
    """
    return (load_settings().misc.agent_mode_source or "db").strip().lower()


async def _read_agent_mode(phone: str, recipient: str = ""):
    """只读 agent_mode（Phase 28：经 CrmStatePort，不直接依赖具体 Service）。"""
    from services.crm_state_port import CrmStatePort

    if mode_source() == "crm":
        try:
            mode = await CrmStatePort(
                client=_crm_client(), mode="crm").agent_mode(phone, recipient)
            if mode in VALID_MODES:
                return mode
            print(f"[agent] CRM 返回未知 agent_mode={mode!r}，回退 DB")
        except Exception as e:
            print(f"[agent] CRM 读 agent_mode 失败，回退 DB: {type(e).__name__}")

    return await CrmStatePort(mode="db").agent_mode(phone, recipient)


async def resolve_agent(
    phone: str, chain: str = "main", recipient: str = "",
):
    """
    返回这一轮该用哪个 Agent —— 就是 agent_mode 本身。

    读不到或值不认识时退回售前 Agent，绝不让对话中断。
    """
    default = default_agent(chain)

    if not phone:
        return default

    try:
        mode = await _read_agent_mode(phone, recipient)
    except Exception as e:
        print(f"[agent] 读 agent_mode 失败，用默认 Agent: {e}")
        return default

    if mode in (MODE_FOLLOWUP, "activation"):
        print(f"[agent] {phone} → 跟踪反馈" +
              ("（激活客户AI）" if mode == "activation" else ""))
        return agent_for_mode(MODE_FOLLOWUP, chain)
    if mode == MODE_POST_DEAL:
        print(f"[agent] {phone} → 售后")
        return agent_for_mode(mode, chain)

    print(f"[agent] {phone} → 售前（{default.name}）")
    return default
