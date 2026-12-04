"""Phase 25 · 客户资料与产品类型辅助（从 sale_tool 抽出）。"""
import re

from services.agent_crm_service import AgentCrmService as _AgentCrmService


async def get_client_by_phone(phone_number):
    return await _AgentCrmService().client(phone_number)


async def query_customers(phone_number):
    return await _AgentCrmService().customer(phone_number)


async def get_card(phone_number):
    return await _AgentCrmService().card(phone_number)


async def update_client_info(*args, **kwargs):
    return await _AgentCrmService().update_client_info(*args, **kwargs)


async def update_client_business_card(*args, **kwargs):
    return await _AgentCrmService().update_client_business_card(*args, **kwargs)


async def update_client_images_by_phone(*args, **kwargs):
    return await _AgentCrmService().update_client_images_by_phone(*args, **kwargs)


def _norm_product_type(x: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", str(x or "").lower()).split()
    words = [w for w in words if w not in ("led", "lcd", "screen", "display")]
    return " ".join(words)


def _product_type_matches(user_type: str, full_type: str) -> bool:
    a = _norm_product_type(user_type)
    b = _norm_product_type(full_type)
    if not a or not b:
        return False
    return a == b or a in b or b in a
