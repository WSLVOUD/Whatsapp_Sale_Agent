"""Phase 27 · 跨主机任务租约（MySQL task_leases 表）。

Phase 31：SQL 写入已迁入 `dbmysql.repositories.task_lease_repository`；
本模块只保留 owner 生成、异常策略与对外接口（行为保持不变）。
任何 DB 异常一律视为拿不到租约（fail closed）。
"""
from __future__ import annotations

import os
import socket

from dbmysql.repositories import task_lease_repository as _repo


def _owner(name: str) -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{name}"


async def acquire(name: str, ttl_seconds: int = 300,
                  owner: str = "") -> str:
    """返回 owner 表示成功，空串表示失败。"""
    owner = owner or _owner(name)
    try:
        return await _repo.acquire(name, owner, ttl_seconds)
    except Exception as e:
        print(f"[task-lease] acquire failed {name}: {type(e).__name__}: {e}")
        return ""


async def renew(name: str, owner: str, ttl_seconds: int = 300) -> bool:
    try:
        return await _repo.renew(name, owner, ttl_seconds)
    except Exception as e:
        print(f"[task-lease] renew failed {name}: {type(e).__name__}: {e}")
        return False


async def release(name: str, owner: str) -> None:
    try:
        await _repo.release(name, owner)
    except Exception:
        pass
