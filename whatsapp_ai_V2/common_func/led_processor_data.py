"""
LED处理器产品数据层 —— 从 products/led_processor.json 读取
唯一产品标识 = Type + Item
"""
import json
from pathlib import Path
from typing import Optional, List, Dict, Any

JSON_PATH = Path(__file__).parent.parent / "products" / "led_processor.json"


def _load() -> List[Dict[str, Any]]:
    with open(JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


async def query_lp_products(
    lp_type: Optional[str] = None,
    limit: int = 12,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    all_data = _load()
    if lp_type:
        all_data = [p for p in all_data if p.get("Type") == lp_type]
    # 按 Type + Item 去重
    seen = set()
    deduped = []
    for p in all_data:
        key = (p.get("Type", ""), p.get("Item", ""))
        if key not in seen:
            seen.add(key)
            deduped.append(p)
    return deduped[offset : offset + limit]


async def count_lp_products(lp_type: Optional[str] = None) -> int:
    all_data = _load()
    if lp_type:
        all_data = [p for p in all_data if p.get("Type") == lp_type]
    seen = set((p.get("Type", ""), p.get("Item", "")) for p in all_data)
    return len(seen)


async def get_lp_filter_options() -> Dict[str, List[str]]:
    all_data = _load()
    types = sorted(set(p.get("Type", "") for p in all_data if p.get("Type")))
    return {"types": types}


async def get_lp_product(type_name: str, item_name: str) -> Optional[Dict[str, Any]]:
    """按 Type + Item 精确查找产品"""
    all_data = _load()
    for p in all_data:
        if p.get("Type") == type_name and p.get("Item") == item_name:
            return p
    return None
