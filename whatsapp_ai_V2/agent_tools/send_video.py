"""发送视频给客户（兼容入口）。

Phase 21 §8.3 整改后的行为：

* **import 本模块不会发送任何消息**（旧版本在模块底部直接向真实客户号码发送）；
* 不再硬编码 UltraMsg Token / instance，凭证由
  ``common_func.ultramsg_provider`` 从环境变量读取（见该模块说明）；
* 真实 Provider 调用统一经过 Provider 适配器与 Phase 18 发送 Gate；
* 缺少凭证或 Gate 拒绝时返回结构化失败结果，不发 HTTP。

返回格式（Phase 21 起）：

    {"sent": bool, "status": "accepted"|"failed"|"denied"|"unknown",
     "reason": str, "provider_id": str, "http_status": int, "response": str}

旧实现返回 ``response.text``（str）。历史调用方为 0（仅有测试/审计脚本引用），
原文保留在 ``response`` 字段；如后续出现旧调用方，按此字段适配。
"""
from __future__ import annotations

from common_func.ultramsg_provider import send_media


def send_video(video_url: str, to: str, account_name: str = "") -> dict:
    """发送视频给客户。

    参数:
        video_url: 视频公网地址
        to: 客户 WhatsApp 号码（``861...@c.us`` 或纯号码）
        account_name: 可选，指定业务员账号；默认使用
            ``AGENT_TOOL_SEND_ACCOUNT`` 或 ``ethan.dai``
    """
    return send_media("video", to=to, media_url=video_url,
                      account_name=account_name or None)
