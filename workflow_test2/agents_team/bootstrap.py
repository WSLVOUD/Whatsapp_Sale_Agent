"""Phase 28 · Agent 组合根。

Registry 不直接导入具体 Agent；由本模块在应用启动/路由导入时注册 provider。
只保持原 Agent 选择结果，不改变路由。
"""
from __future__ import annotations

from agents_team.agent_registry import (
    MODE_POST_DEAL, MODE_TURING, set_builtin_provider,
)


def _builtin_provider(mode: str, chain: str):
    if chain == "ifp" and mode == MODE_TURING:
        from agents_team.ifp_team import ifp_agent
        return ifp_agent
    from agents_team.sale_team import manager, followup_agent, post_deal_agent
    return {
        MODE_TURING: manager,
        "followup": followup_agent,
        MODE_POST_DEAL: post_deal_agent,
    }[mode]


set_builtin_provider(_builtin_provider)


def malice_agent():
    """组合根提供 Malice 话术 Agent，Runtime 不直接 import 具体实现。"""
    from agents_team.sale_team import Malice0
    return Malice0
