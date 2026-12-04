"""Phase 29：Prompt 访问端口，Executor 不直接 import prompts.manager。"""
from __future__ import annotations


def get_prompt(key: str) -> str:
    from agent_runtime.prompts.manager import PROMPTS
    return PROMPTS[key]


def post_deal_hint() -> str:
    from agent_runtime.prompts.manager import POST_DEAL_HINT
    return POST_DEAL_HINT
