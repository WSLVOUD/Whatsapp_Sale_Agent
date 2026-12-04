"""6003 内部接口可选鉴权（Phase 8 Batch 2 §7.5）。

默认不启用，保持现有 n8n 调用兼容；设置 AGENT_INTERNAL_TOKEN 后必须带
X-Internal-Token，认证失败明确 401。
"""
import hmac
import os
from typing import Optional

from fastapi import Header, HTTPException
from config.settings import load_settings


async def require_internal_token(
        x_internal_token: Optional[str] = Header(default=None)) -> None:
    expected = load_settings().security.agent_internal_token
    if not expected:
        return
    if not hmac.compare_digest((x_internal_token or "").strip(), expected):
        raise HTTPException(status_code=401, detail="invalid internal token")
