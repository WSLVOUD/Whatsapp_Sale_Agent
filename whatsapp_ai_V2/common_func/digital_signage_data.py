"""
数字标牌产品数据层 —— 从 products/digital_signage.json 读取
每个 Type 唯一，点击后选 Specs（规格），每种规格有 3 个价格档位
"""
import json
from pathlib import Path
from typing import Optional, List, Dict, Any

DS_JSON = Path(__file__).parent.parent / "products" / "digital_signage.json"


def _load() -> List[Dict[str, Any]]:
    with open(DS_JSON, "r", encoding="utf-8") as f:
        return json.load(f)


async def query_ds_products(
    ds_type: Optional[str] = None,
    limit: int = 12,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """查询数字标牌产品列表，按 Type 去重"""
    all_data = _load()
    if ds_type:
        all_data = [p for p in all_data if p.get("Type") == ds_type]
    return all_data[offset : offset + limit]


async def count_ds_products(ds_type: Optional[str] = None) -> int:
    all_data = _load()
    if ds_type:
        return sum(1 for p in all_data if p.get("Type") == ds_type)
    return len(all_data)


async def get_ds_filter_options() -> Dict[str, List[str]]:
    all_data = _load()
    types = sorted(set(p.get("Type", "") for p in all_data if p.get("Type")))
    return {"types": types}


async def get_ds_product_by_type(type_name: str) -> Optional[Dict[str, Any]]:
    """按 Type 获取单个产品详情（含全部 Specs）"""
    all_data = _load()
    for p in all_data:
        if p.get("Type") == type_name:
            return p
    return None
