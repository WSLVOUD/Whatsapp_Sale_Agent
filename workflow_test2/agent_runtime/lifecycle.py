"""Phase 25 · 首次建联/品类推断（从 executor 抽出）。"""
from services.agent_data_service import AgentDataService

_AgentData = AgentDataService


async def _record_first_contact(phone: str, recipient: str = None,
                                source: str = "ai") -> None:
    await _AgentData().record_first_contact(phone, recipient or "", source)


async def _infer_bought_from_chat(phone: str) -> str:
    try:
        chats = await _AgentData().recent_user_chats(phone)
        from agent_runtime import post_deal
        return post_deal.infer_product_from_chats(chats)
    except Exception as e:
        print(f"[成交后] 从聊天猜品类失败（忽略）: {e}")
    return ""
