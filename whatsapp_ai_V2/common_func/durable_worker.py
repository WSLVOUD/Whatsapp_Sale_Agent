"""Shadow worker for durable inbox events.

Phase 2: atomic claim + lease + retry/DLQ. It intentionally does NOT trigger AI
or write legacy tables yet. Once shadow data is verified, the processor can be
replaced with projection/AI dispatch.

Phase 16 · P1（缺陷 7）：失败事件不再"立即重新领取、快速耗尽 attempts 进 DLQ"。
  * 使用表里已有的 `next_attempt_at` 做指数退避（不新增 Schema）；
  * 领取/完成都带 `claim_version` fencing，旧 worker 晚到写不进去；
  * `failed` 事件到达退避时间才重新可领；
  * 提供 `requeue()` 作为 DLQ 的显式恢复出口（不是永久黑洞）。
"""
from __future__ import annotations

import asyncio
import os
import socket
import uuid

import aiomysql

from common_func.client_data import get_db_connection
from config.settings import load_settings

_D = load_settings().durable

ENABLED = _D.worker_enabled
POLL_SECONDS = _D.worker_poll_seconds
LEASE_SECONDS = _D.worker_lease_seconds
MAX_ATTEMPTS = _D.worker_max_attempts
# Phase 16：重试退避（必须有上界，避免无限重试/重试风暴）
RETRY_BASE_SECONDS = _D.worker_retry_base
RETRY_MAX_SECONDS = _D.worker_retry_max
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
_task = None
_spool_task = None
SPOOL_POLL_SECONDS = _D.spool_poll_seconds


def backoff_seconds(attempts: int) -> int:
    """指数退避：5s, 10s, 20s, 40s… 上限 RETRY_MAX_SECONDS。"""
    try:
        n = max(0, int(attempts) - 1)
    except Exception:
        n = 0
    return min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** min(n, 6)))


async def _claim_one():
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await conn.begin()
            await cur.execute(
                """
                SELECT id, event_key, event_type, instance, provider_msg_id, payload,
                       attempts, claim_version
                FROM inbox_events
                WHERE (status='received'
                       OR (status='processing' AND lease_until < NOW(3))
                       OR (status='failed'
                           AND (next_attempt_at IS NULL OR next_attempt_at <= NOW(3))))
                  AND attempts < %s
                ORDER BY id ASC
                LIMIT 1
                FOR UPDATE SKIP LOCKED
                """,
                (MAX_ATTEMPTS,),
            )
            row = await cur.fetchone()
            if not row:
                await conn.commit()
                return None
            old_version = int(row.get("claim_version") or 0)
            await cur.execute(
                """
                UPDATE inbox_events
                SET status='processing', attempts=attempts+1,
                    claim_version=claim_version+1, worker_id=%s,
                    lease_until=DATE_ADD(NOW(3), INTERVAL %s SECOND),
                    next_attempt_at=NULL
                WHERE id=%s AND claim_version=%s
                """,
                (WORKER_ID, LEASE_SECONDS, row["id"], old_version),
            )
            if cur.rowcount != 1:
                await conn.commit()
                return None
            await conn.commit()
            row["claim_version"] = old_version + 1
            return row


async def _finish(event_id: int, ok: bool, error: str = "", token=None):
    """写入终态；token 不为 None 时启用 fencing（旧 worker 写不进去）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            fence = ""
            fence_params: tuple = ()
            if token is not None:
                fence = " AND claim_version=%s"
                fence_params = (int(token),)
            if ok:
                await cur.execute(
                    "UPDATE inbox_events SET status='processed', processed_at=NOW(3), "
                    "last_error=NULL, lease_until=NULL, next_attempt_at=NULL "
                    "WHERE id=%s" + fence,
                    (event_id, *fence_params),
                )
                if cur.rowcount != 1:
                    print(f"[durable-worker] 忽略过期 worker 的成功写入 id={event_id}")
            else:
                if token is not None:
                    await cur.execute(
                        "SELECT attempts FROM inbox_events WHERE id=%s AND claim_version=%s",
                        (event_id, int(token)))
                else:
                    await cur.execute(
                        "SELECT attempts FROM inbox_events WHERE id=%s", (event_id,))
                row = await cur.fetchone()
                attempts = int((row or (0,))[0] or 0)
                if attempts >= MAX_ATTEMPTS:
                    status, next_at_sql, params = "dlq", "NULL", ()
                else:
                    status = "failed"
                    next_at_sql = "DATE_ADD(NOW(3), INTERVAL %s SECOND)"
                    params = (backoff_seconds(attempts),)
                await cur.execute(
                    "UPDATE inbox_events SET status=%s, last_error=%s, "
                    "lease_until=NULL, next_attempt_at=" + next_at_sql + " "
                    "WHERE id=%s" + fence,
                    (status, error[:2000], *params, event_id, *fence_params),
                )
                if cur.rowcount != 1:
                    print(f"[durable-worker] 忽略过期 worker 的失败写入 id={event_id}")
        await conn.commit()


async def requeue(event_id: int) -> bool:
    """DLQ 的显式恢复出口：把一条 dlq 事件放回可领取状态。"""
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE inbox_events SET status='received', attempts=0, "
                    "lease_until=NULL, next_attempt_at=NULL, last_error=NULL "
                    "WHERE id=%s AND status='dlq'", (event_id,))
                affected = cur.rowcount
            await conn.commit()
        if affected:
            print(f"[durable-worker] DLQ 事件已重新入队 id={event_id}")
        return affected > 0
    except Exception as e:
        print(f"[durable-worker] DLQ 重新入队失败: {type(e).__name__}: {e}")
        return False


async def process_once() -> bool:
    row = await _claim_one()
    if not row:
        return False
    token = int(row.get("claim_version") or 0) or None
    try:
        # Shadow processor + legacy projection: if old n8n path claimed but
        # failed to write legacy tables, repair from inbox_messages.
        from common_func.legacy_projection import project_event
        if not row.get("event_key"):
            raise ValueError("missing event_key")
        if not await project_event(row):
            raise RuntimeError("legacy projection missing canonical message/recipient")
        await _finish(int(row["id"]), True, token=token)
        return True
    except Exception as e:
        await _finish(int(row["id"]), False, f"{type(e).__name__}: {e}", token=token)
        return False


async def _loop():
    from common_func.task_lease import acquire, renew, release
    owner = await acquire("durable_worker", ttl_seconds=300)
    if not owner:
        print("[durable-worker] 跨主机租约未获取，跳过")
        return
    print(f"[durable-worker] started {WORKER_ID} shadow=1 lease={owner}")
    try:
        while True:
            if not await renew("durable_worker", owner, ttl_seconds=300):
                print("[durable-worker] 租约失效，停止")
                return
            try:
                worked = await process_once()
                if not worked:
                    await asyncio.sleep(POLL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[durable-worker] loop error: {type(e).__name__}: {e}")
                await asyncio.sleep(2)
    finally:
        await release("durable_worker", owner)


async def replay_spool_once(limit: int = 10) -> int:
    """Phase 17.3：重放磁盘 spool 中的 durable 补偿事件。

    durable_event 的 event_key 有唯一键，重复重放天然幂等；spool 用软租约
    避免同一进程内并发重复处理（多进程各自重放也只会产生一条 inbox 事件）。
    """
    from common_func import durable_spool
    from api.durable import ingest_payload

    done = 0
    for row in durable_spool.due_rows(limit=limit):
        key = row.get("event_key") or ""
        claimed = durable_spool.claim(key)
        if not claimed:
            continue
        try:
            await ingest_payload(claimed.get("payload") or {})
        except Exception as e:
            durable_spool.fail(key, f"{type(e).__name__}: {e}")
            print(f"[durable-worker] 补偿重放失败 {key[:16]}…: {type(e).__name__}: {e}")
        else:
            durable_spool.complete(key)
            done += 1
            print(f"[durable-worker] 补偿重放成功 {key[:16]}…")
    return done


async def _spool_loop():
    from common_func import durable_spool
    print(f"[durable-worker] spool compensation started dir={durable_spool.spool_dir()}")
    while True:
        try:
            await replay_spool_once()
            await asyncio.sleep(SPOOL_POLL_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[durable-worker] spool loop error: {type(e).__name__}: {e}")
            await asyncio.sleep(2)


def start():
    global _task, _spool_task
    if not ENABLED or _task:
        return
    try:
        from common_func.task_lock import acquire
        if not acquire("durable_worker"):
            print("[durable-worker] 已有实例持有锁，跳过启动")
            return
    except Exception as e:
        print(f"[durable-worker] 任务锁不可用，跳过启动: {e}")
        return
    _task = asyncio.create_task(_loop())
    if _spool_task is None:
        _spool_task = asyncio.create_task(_spool_loop())
