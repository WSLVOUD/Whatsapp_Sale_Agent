"""
LCD 产品数据层 —— 从 products/lcds.json 读取
"""
import json
import os
from pathlib import Path
from typing import Optional, List, Dict, Any

LCDS_JSON = Path(__file__).parent.parent / "products" / "lcds.json"


def _load_lcds() -> List[Dict[str, Any]]:
    """加载全部 LCD 产品数据"""
    with open(LCDS_JSON, "r", encoding="utf-8") as f:
        return json.load(f)


async def query_lcd_products(
    category: Optional[str] = None,
    lcd_type: Optional[str] = None,
    model: Optional[str] = None,
    limit: int = 12,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """
    查询 LCD 产品，支持按 category / type / model 筛选
    """
    all_data = _load_lcds()

    # 筛选
    filtered = []
    for p in all_data:
        if category and p.get("category") != category:
            continue
        if lcd_type and p.get("type") != lcd_type:
            continue
        if model and p.get("Model") != model:
            continue
        filtered.append(p)

    return filtered[offset : offset + limit]


async def count_lcd_products(
    category: Optional[str] = None,
    lcd_type: Optional[str] = None,
) -> int:
    """统计符合条件的 LCD 产品数量"""
    all_data = _load_lcds()
    count = 0
    for p in all_data:
        if category and p.get("category") != category:
            continue
        if lcd_type and p.get("type") != lcd_type:
            continue
        count += 1
    return count


async def get_lcd_filter_options() -> Dict[str, Any]:
    """获取所有可用的筛选选项（types 按 category 分组，用于前端级联筛选）"""
    all_data = _load_lcds()
    categories = sorted(set(p.get("category", "") for p in all_data if p.get("category")))
    types_by_category: Dict[str, List[str]] = {}
    for p in all_data:
        cat = p.get("category", "")
        t = p.get("type", "")
        if cat and t:
            if cat not in types_by_category:
                types_by_category[cat] = []
            if t not in types_by_category[cat]:
                types_by_category[cat].append(t)
    # sort each list
    for cat in types_by_category:
        types_by_category[cat] = sorted(types_by_category[cat])
    return {"categories": categories, "types_by_category": types_by_category}
