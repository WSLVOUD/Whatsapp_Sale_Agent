"""Outbox producer/status helpers.

本模块只负责"记录发送动作"和"更新状态"，不直接发消息。

可靠性约定（见 WhatsApp_CRM消息可靠性问题修复计划与解决方向.md P0/P1）：
  * 幂等键必须稳定：同一个业务动作重复 enqueue 只能落一条记录；
  * 没有业务动作 ID 的历史调用保留随机键（legacy: 前缀），不参与去重；
  * 状态机：pending -> sending -> accepted/delivered/read
            异常分支 retry_wait / unknown / failed
  * inline 直发路径用 inline_sending 占位，worker 永远不会领取，
    避免"新旧两条路径各发一次"。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Optional

import aiomysql

from dbmysql.caozuo import get_db_connection
from dbmysql.unit_of_work import UnitOfWork

# ---------------- 状态常量 ----------------
STATUS_PENDING = "pending"
STATUS_INLINE_SENDING = "inline_sending"
STATUS_SENDING = "sending"
STATUS_ACCEPTED = "accepted"
STATUS_DELIVERED = "delivered"
STATUS_READ = "read"
STATUS_RETRY_WAIT = "retry_wait"
STATUS_UNKNOWN = "unknown"
STATUS_FAILED = "failed"

# 终态：不再被任何扫描器领取
TERMINAL_STATUSES = frozenset({STATUS_ACCEPTED, STATUS_DELIVERED, STATUS_READ, STATUS_FAILED})

KEY_VERSION = "v2"
_metric_client = None


async def _bump_metric(name: str, amount: int = 1):
    """幂等命中计数（Redis），失败静默忽略，不影响发送。"""
    global _metric_client
    from config.settings import load_settings
    _rc = load_settings().redis
    try:
        if _metric_client is None:
            import redis.asyncio as aioredis
            _metric_client = aioredis.Redis(
                host=_rc.host,
                port=_rc.port,
                db=_rc.db,
                password=_rc.password,
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
        await _metric_client.incr(f"reliability:metric:{name}", amount)
    except Exception:
        _metric_client = None


def _bump_metric_sync(name: str, amount: int = 1):
    from config.settings import load_settings
    _rc = load_settings().redis
    try:
        import redis
        r = redis.Redis(
            host=_rc.host,
            port=_rc.port,
            db=_rc.db,
            password=_rc.password,
            socket_connect_timeout=1, socket_timeout=1)
        r.incrby(f"reliability:metric:{name}", amount)
    except Exception:
        pass


def _new_uow() -> UnitOfWork:
    """本次事务边界（Phase 34.9）。

    默认工厂在调用时解析模块级 `get_db_connection`，保持既有测试/部署的
    注入点（`patch.object(outbox, "get_db_connection", ...)`）继续有效。
    """
    return UnitOfWork(get_db_connection)


def stable_key(
    business_action_id: str,
    instance: str = "",
    recipient: str = "",
    chat_id: str = "",
    message_type: str = "text",
    part_index: int = 0,
) -> str:
    """由稳定业务身份生成幂等键。

    业务动作 ID 由上游定义，例如：
      * AI 回复   -> ai_run 的 run_key
      * 人工发送  -> 前端持久化的 client action id
      * 自动问候  -> greeting:<task_id>:<round>
      * 跟进/视频 -> followup:<step_id> / video:<task_id>
    同一动作重复调用 → 同一个 key；不同动作即使正文相同 → 不同 key。
    """
    raw = "|".join([
        KEY_VERSION,
        str(business_action_id or ""),
        str(instance or ""),
        str(recipient or ""),
        str(chat_id or ""),
        str(message_type or "text"),
        str(int(part_index or 0)),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def legacy_key(*parts) -> str:
    """没有业务动作 ID 时的兜底键。

    加随机后缀，保证不会误把两条合法消息去重；但也意味着这条路不具备
    真正的幂等保护。Phase 5 会逐条迁移为 stable_key。
    """
    raw = "|".join(str(p or "") for p in parts)
    raw += f"|legacy|{uuid.uuid4().hex}|{time.time_ns()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def derive_key(
    instance: str,
    recipient: str,
    chat_id: str,
    message_type: str,
    idempotency_key: Optional[str] = None,
    business_action_id: Optional[str] = None,
    part_index: int = 0,
) -> str:
    """与 enqueue_ex 完全一致的幂等键推导。

    Phase 16 · P0：发送前先算出 key，入队异常时才能用同一个 key 回查
    "到底有没有写进去"，避免 commit 结果不确定时盲目直发 + worker 重复发。
    """
    if idempotency_key:
        return idempotency_key
    if business_action_id:
        return stable_key(business_action_id, instance, recipient, chat_id,
                          message_type, part_index)
    return legacy_key(instance, recipient, chat_id, message_type)


async def find_by_key(key: str) -> Optional[dict]:
    """按幂等键回查记录；数据库异常向上抛（调用方必须区分"没有"和"不知道"）。"""
    if not key:
        return None
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, status, provider_msg_id, business_action_id, attempts "
                "FROM outbox_messages WHERE idempotency_key=%s LIMIT 1", (key,))
            return await cur.fetchone()



async def enqueue_ex2(
    instance: str,
    recipient: str,
    chat_id: str,
    message_type: str,
    payload: dict,
    idempotency_key: Optional[str] = None,
    *,
    business_action_id: Optional[str] = None,
    part_index: int = 0,
    dispatch: str = "inline",
    uow_factory=None,
) -> tuple[Optional[int], bool, Optional[BaseException]]:
    """同 enqueue_ex，但把异常作为第三个返回值交回调用方。

    Phase 16 · P0：commit 失败 / commit-ack-lost 时，调用方必须能区分
    "确定没入队" 与 "不知道有没有入队"，不能一律当成可直发。

    Phase 34.9：插入 + 回查在同一 `UnitOfWork` 内，成功只提交一次。
    """
    key = derive_key(instance, recipient, chat_id, message_type,
                     idempotency_key, business_action_id, part_index)
    initial = STATUS_INLINE_SENDING if dispatch == "inline" else STATUS_PENDING
    # inline 直发也要有租约：进程若在发送中途崩溃，reaper 能把它转成 UNKNOWN，
    # 而不是永远停在 inline_sending。
    inline_lease = int(__import__("os").getenv("OUTBOX_INLINE_LEASE_SECONDS", "600"))
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    """
                    INSERT INTO outbox_messages
                      (idempotency_key, instance, recipient, chat_id, message_type,
                       payload, status, business_action_id, part_index, lease_until)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,
                            IF(%s='inline', DATE_ADD(NOW(3), INTERVAL %s SECOND), NULL))
                    ON DUPLICATE KEY UPDATE id = id
                    """,
                    (key, instance or "", recipient or "", chat_id or "",
                     message_type or "text", json.dumps(payload or {}, ensure_ascii=False),
                     initial, business_action_id or None, int(part_index or 0),
                     dispatch, inline_lease),
                )
                created = cur.rowcount == 1
                if created:
                    oid = cur.lastrowid
                else:
                    await cur.execute(
                        "SELECT id FROM outbox_messages WHERE idempotency_key=%s LIMIT 1",
                        (key,))
                    oid = ((await cur.fetchone()) or {}).get("id")
            await uow.commit()
        if not created:
            print(f"[outbox] 幂等命中，复用记录 {oid} key={key[:16]}…")
            await _bump_metric("outbox_idem_reuse")
        return oid, created, None
    except Exception as e:
        print(f"[outbox] enqueue failed: {type(e).__name__}: {e}")
        return None, False, e


async def enqueue_ex(
    instance: str,
    recipient: str,
    chat_id: str,
    message_type: str,
    payload: dict,
    idempotency_key: Optional[str] = None,
    *,
    business_action_id: Optional[str] = None,
    part_index: int = 0,
    dispatch: str = "inline",
) -> tuple[Optional[int], bool]:
    """入队，返回 (outbox_id, created)。

    created=False 表示同一业务动作已存在，返回既有记录 id（不新建）。
    dispatch="inline"（默认）表示调用方会自己发送，worker 不得领取；
    只有真正交给 worker 发送的路径才显式传 dispatch="worker"。
    """
    oid, created, _err = await enqueue_ex2(
        instance, recipient, chat_id, message_type, payload, idempotency_key,
        business_action_id=business_action_id, part_index=part_index,
        dispatch=dispatch)
    return oid, created


async def enqueue(
    instance: str,
    recipient: str,
    chat_id: str,
    message_type: str,
    payload: dict,
    idempotency_key: Optional[str] = None,
    *,
    business_action_id: Optional[str] = None,
    part_index: int = 0,
    dispatch: str = "inline",
) -> Optional[int]:
    oid, _created = await enqueue_ex(
        instance, recipient, chat_id, message_type, payload, idempotency_key,
        business_action_id=business_action_id, part_index=part_index, dispatch=dispatch)
    return oid


async def mark(
    oid: Optional[int],
    status: str,
    provider_msg_id: str = "",
    error: str = "",
    *,
    claim_version: Optional[int] = None,
    resolution_reason: Optional[str] = None,
    provider_status: Optional[str] = None,
    count_attempt: bool = True,
    uow_factory=None,
) -> bool:
    """更新 Outbox 状态。

    claim_version 不为 None 时启用 fencing：只有当前领取者能写状态，
    过期 worker 的写入会被拒绝（rowcount=0），避免覆盖新状态。
    返回是否写入成功。
    """
    if not oid:
        return False
    sets = ["status=%s", "last_error=%s"]
    params: list = [status, (error or "")[:2000]]
    if count_attempt:
        sets.append("attempts=attempts+1")
    if claim_version is not None:
        sets.append("claim_version=%s")
        params.append(int(claim_version))
    if status == STATUS_UNKNOWN:
        sets.append("unknown_since=COALESCE(unknown_since, NOW(3))")
        sets.append("lease_until=NULL")
    elif status in (STATUS_ACCEPTED, STATUS_DELIVERED, STATUS_READ):
        sets.append("lease_until=NULL")
    elif status in (STATUS_FAILED,):
        sets.append("lease_until=NULL")
    if resolution_reason is not None:
        sets.append("resolution_reason=%s")
        params.append(resolution_reason[:255])
    if provider_status is not None:
        sets.append("provider_status=%s")
        params.append(provider_status[:32])
    if provider_msg_id:
        sets.append("provider_msg_id=%s")
        params.append(provider_msg_id[:191])
    params.append(oid)
    sql = "UPDATE outbox_messages SET " + ", ".join(sets) + " WHERE id=%s"
    if claim_version is not None:
        sql += " AND claim_version=%s AND status=%s"
        params.append(int(claim_version))
        params.append(STATUS_SENDING)
    elif status == STATUS_ACCEPTED:
        # Phase 16 · P1：ACK 可能先于本地 sent 状态到达并已推进到 delivered/read。
        # accepted 是更低的状态，不能把 delivered/read 覆盖回去。
        sql += " AND status NOT IN ('delivered','read')"
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(sql, params)
                affected = cur.rowcount
            await uow.commit()
        if claim_version is not None and affected == 0:
            print(f"[outbox] 忽略过期 worker 的状态写入 id={oid} token={claim_version}")
            return False
        return True
    except Exception as e:
        print(f"[outbox] mark failed: {type(e).__name__}: {e}")
        return False


async def mark_retry_wait(
    oid: Optional[int],
    delay_seconds: int,
    error: str = "",
    *,
    claim_version: Optional[int] = None,
    reason: str = "provider_retryable",
    uow_factory=None,
) -> bool:
    """已知 Provider 未接受：进入 retry_wait，到点后可被重新领取。"""
    if not oid:
        return False
    delay = max(1, int(delay_seconds))
    sets = [
        "status=%s",
        "last_error=%s",
        "next_attempt_at=DATE_ADD(NOW(3), INTERVAL %s SECOND)",
        "lease_until=NULL",
        "resolution_reason=%s",
    ]
    params: list = [STATUS_RETRY_WAIT, (error or "")[:2000], delay, reason[:255]]
    if claim_version is not None:
        sets.append("claim_version=%s")
        params.append(int(claim_version))
    params.append(oid)
    sql = "UPDATE outbox_messages SET " + ", ".join(sets) + " WHERE id=%s"
    if claim_version is not None:
        sql += " AND claim_version=%s AND status=%s"
        params.append(int(claim_version))
        params.append(STATUS_SENDING)
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(sql, params)
                affected = cur.rowcount
            await uow.commit()
        if claim_version is not None and affected == 0:
            print(f"[outbox] 忽略过期 worker 的 retry 写入 id={oid} token={claim_version}")
            return False
        return True
    except Exception as e:
        print(f"[outbox] mark_retry_wait failed: {type(e).__name__}: {e}")
        return False


async def mark_sent_record_failed(oid: Optional[int], error: str = "",
                                  uow_factory=None) -> bool:
    """发送已 accepted、但聊天记录写入失败时打标记（供对账/补写恢复）。

    Phase 16 · P0：不把"已发出"降级成失败（Provider 已接受），只追加
    `resolution_reason='sent_record_failed'` 与错误摘要，避免静默丢失。
    """
    if not oid:
        return False
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(
                    "UPDATE outbox_messages SET resolution_reason='sent_record_failed', "
                    "last_error=%s WHERE id=%s AND status=%s",
                    ((error or "")[:2000], oid, STATUS_ACCEPTED))
                affected = cur.rowcount
            await uow.commit()
        return affected > 0
    except Exception as e:
        print(f"[outbox] mark_sent_record_failed failed: {type(e).__name__}: {e}")
        return False


async def get(oid: Optional[int]) -> Optional[dict]:
    """读取一条 Outbox 记录（判断是否已被接受，用于重复抑制）。"""
    if not oid:
        return None
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id, status, provider_msg_id, business_action_id, attempts "
                    "FROM outbox_messages WHERE id=%s", (oid,))
                return await cur.fetchone()
    except Exception as e:
        print(f"[outbox] get failed: {type(e).__name__}: {e}")
        return None


async def count_by_status() -> dict:
    """监控用：各状态数量。"""
    out: dict = {}
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT status, COUNT(*) AS n FROM outbox_messages GROUP BY status")
                for row in await cur.fetchall():
                    out[row.get("status")] = int(row.get("n") or 0)
    except Exception as e:
        print(f"[outbox] count_by_status failed: {type(e).__name__}: {e}")
    return out


def enqueue_sync(
    instance: str,
    recipient: str,
    chat_id: str,
    message_type: str,
    payload: dict,
    idempotency_key: Optional[str] = None,
    *,
    business_action_id: Optional[str] = None,
    part_index: int = 0,
    dispatch: str = "inline",
) -> Optional[int]:
    """同步生产者（历史同步发送路径使用）。"""
    if idempotency_key:
        key = idempotency_key
    elif business_action_id:
        key = stable_key(business_action_id, instance, recipient, chat_id,
                         message_type, part_index)
    else:
        key = legacy_key(instance, recipient, chat_id, message_type)
    initial = STATUS_INLINE_SENDING if dispatch == "inline" else STATUS_PENDING
    try:
        import os
        import pymysql
        conn = pymysql.connect(
            host=os.environ["WORKFLOW_DB_HOST"], port=int(os.environ["WORKFLOW_DB_PORT"]),
            user=os.environ["WORKFLOW_DB_USER"], password=os.environ["WORKFLOW_DB_PASSWORD"],
            database=os.environ["WORKFLOW_DB_NAME"], charset="utf8mb4", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO outbox_messages "
                    "(idempotency_key,instance,recipient,chat_id,message_type,payload,"
                    "status,business_action_id,part_index) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE id=id",
                    (key, instance or "", recipient or "", chat_id or "",
                     message_type or "text", json.dumps(payload or {}, ensure_ascii=False),
                     initial, business_action_id or None, int(part_index or 0)))
                if cur.rowcount == 1:
                    return cur.lastrowid
                _bump_metric_sync("outbox_idem_reuse")
                cur.execute(
                    "SELECT id FROM outbox_messages WHERE idempotency_key=%s LIMIT 1", (key,))
                row = cur.fetchone()
                return row[0] if row else None
        finally:
            conn.close()
    except Exception as e:
        print(f"[outbox] enqueue_sync failed: {type(e).__name__}: {e}")
        return None


def mark_sync(oid: Optional[int], status: str, error: str = "",
              provider_msg_id: str = "") -> bool:
    if not oid:
        return False
    sets = ["status=%s", "last_error=%s", "attempts=attempts+1"]
    params: list = [status, (error or "")[:2000]]
    if provider_msg_id:
        sets.append("provider_msg_id=%s")
        params.append(provider_msg_id)
    if status in (STATUS_ACCEPTED, STATUS_DELIVERED, STATUS_READ, STATUS_FAILED):
        sets.append("lease_until=NULL")
    if status == STATUS_UNKNOWN:
        sets.append("unknown_since=COALESCE(unknown_since, NOW(3))")
    params.append(oid)
    try:
        import os
        import pymysql
        conn = pymysql.connect(
            host=os.environ["WORKFLOW_DB_HOST"], port=int(os.environ["WORKFLOW_DB_PORT"]),
            user=os.environ["WORKFLOW_DB_USER"], password=os.environ["WORKFLOW_DB_PASSWORD"],
            database=os.environ["WORKFLOW_DB_NAME"], charset="utf8mb4", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE outbox_messages SET " + ", ".join(sets) + " WHERE id=%s",
                    params)
                return cur.rowcount > 0
        finally:
            conn.close()
    except Exception as e:
        print(f"[outbox] mark_sync failed: {type(e).__name__}: {e}")
        return False


async def renew(oid: Optional[int], claim_version: int, seconds: int,
                uow_factory=None) -> bool:
    """Phase 28：续租当前领取者；claim_version 不匹配则失败。"""
    if not oid:
        return False
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(
                    "UPDATE outbox_messages "
                    "SET lease_until=DATE_ADD(NOW(3), INTERVAL %s SECOND) "
                    "WHERE id=%s AND claim_version=%s "
                    "AND status IN ('sending','inline_sending')",
                    (max(1, int(seconds)), oid, int(claim_version)))
                affected = cur.rowcount or 0
            await uow.commit()
        return affected > 0
    except Exception as e:
        print(f"[outbox] renew failed: {type(e).__name__}: {e}")
        return False
