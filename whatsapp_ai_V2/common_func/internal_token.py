"""6001 CRM 内部 token 校验（共享给 6001 路由）。"""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import HTTPException

from config.settings import load_settings


def check_crm_token(token: Optional[str]) -> None:
    sec = load_settings().security
    expected = sec.crm_internal_token
    if not expected and sec.crm_internal_token_required:
        raise HTTPException(status_code=503, detail="internal token not configured")
    if expected and not hmac.compare_digest((token or "").strip(), expected):
        raise HTTPException(status_code=401, detail="invalid internal token")
