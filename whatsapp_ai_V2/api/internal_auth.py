"""6001 内部接口可选鉴权。"""
from __future__ import annotations

import hmac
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
