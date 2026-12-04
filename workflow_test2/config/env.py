"""Phase 29：唯一 env 加载入口（显式调用，不在业务模块导入时执行）。"""
from __future__ import annotations

import os
from pathlib import Path

_LOADED = False


def load_env_once() -> None:
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    try:
        from dotenv import load_dotenv
        root = Path(__file__).resolve().parent.parent
        for candidate in (root / ".env", root / "workflow_test2" / ".env"):
            if candidate.exists():
                load_dotenv(candidate, override=False)
    except Exception:
        pass
