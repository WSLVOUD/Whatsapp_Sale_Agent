"""Agent 注册与路由（复用 agents_team）。"""


def resolve_agent(phone: str, recipient: str = "", chain: str = "main"):
    from agents_team.agent_router import resolve_agent as _resolve
    return _resolve(phone, chain=chain, recipient=recipient)
