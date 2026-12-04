"""Phase 30：Executor 工具辅助端口（避免直接 import agents_tools）。"""
from __future__ import annotations

import importlib

_SKILL = {"analyze_customer", "need_refresh", "get_profile"}
_SALE = {
    "pop_local_videos", "send_case_video_direct", "case_video_already_sent",
    "pop_match_type", "notify_human", "send_testimonial_video",
    "pop_local_testimonial", "pop_local_brochures", "ensure_price_alert",
}


def __getattr__(name):
    if name in _SKILL:
        mod = importlib.import_module("agents_tools.skill_customer")
    elif name in _SALE:
        mod = importlib.import_module("agents_tools.sale_tool")
    else:
        raise AttributeError(name)
    return getattr(mod, name)
