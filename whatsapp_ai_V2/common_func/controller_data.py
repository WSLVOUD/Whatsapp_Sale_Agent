"""
控制器产品数据层 —— 从 products/controllers.json 读取
"""
import json
from pathlib import Path
from typing import Optional, List, Dict, Any

CTRLS_JSON = Path(__file__).parent.parent / "products" / "controllers.json"


def _load_controllers() -> List[Dict[str, Any]]:
    with open(CTRLS_JSON, "r", encoding="utf-8") as f:
        return json.load(f)


async def query_controller_products(
    ctrl_type: Optional[str] = None,
    model: Optional[str] = None,
    limit: int = 12,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """查询控制器产品，支持按 type / model 筛选"""
    all_data = _load_controllers()
    filtered = [p for p in all_data
                if (not ctrl_type or p.get("type") == ctrl_type)
                and (not model or p.get("Model") == model)]
    return filtered[offset : offset + limit]


async def count_controller_products(ctrl_type: Optional[str] = None) -> int:
    all_data = _load_controllers()
    if not ctrl_type:
        return len(all_data)
    return sum(1 for p in all_data if p.get("type") == ctrl_type)


async def get_controller_filter_options() -> Dict[str, List[str]]:
    all_data = _load_controllers()
    types = sorted(set(p.get("type", "") for p in all_data if p.get("type")))
    return {"types": types}
