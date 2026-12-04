"""画像后台重判的并发去重状态（Phase 34 修复）。

executor 与 profiles 共用同一个集合，避免任一模块使用时 NameError。
"""
from __future__ import annotations

_PROFILE_REFRESH_INFLIGHT: set[str] = set()
