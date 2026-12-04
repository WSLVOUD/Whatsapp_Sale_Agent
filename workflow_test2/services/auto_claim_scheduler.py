"""自动捞起公海的后台调度器（Phase 36 v2）。

每 60 秒检查一次 `auto_claim_settings` 里到点的开关，执行批量捞起并排下一次。
用 `task_leases` 的 `auto_claim_scheduler` 租约保证多实例下只有一个在执行；
服务重启后靠持久化的 `next_run_at` 继续，不会重复执行。
"""
from __future__ import annotations

import asyncio
import os
import socket

INTERVAL_SECONDS = 60
LEASE_NAME = "auto_claim_scheduler"
_task = None


def _owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{LEASE_NAME}"


async def tick() -> None:
    from services import task_lease
    got = await task_lease.acquire(LEASE_NAME, ttl_seconds=INTERVAL_SECONDS + 30,
                                   owner=_owner())
    if not got:
        return
    from services import public_sea_auto_claim
    await public_sea_auto_claim.run_due()


async def _loop() -> None:
    await asyncio.sleep(20)   # 启动后等一下，别和初始化抢资源
    while True:
        try:
            await tick()
        except Exception as e:  # noqa: BLE001
            print(f"[自动捞起] 调度 tick 失败（忽略）: {type(e).__name__}: {e}")
        await asyncio.sleep(INTERVAL_SECONDS)


def start() -> None:
    """app.py lifespan 调用。"""
    global _task
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())
    print(f"[自动捞起] 调度器已启动：每 {INTERVAL_SECONDS}s 检查一次开关")
