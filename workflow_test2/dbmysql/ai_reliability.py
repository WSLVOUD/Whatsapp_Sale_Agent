"""AI run idempotency guard (Phase 3 foundation).

One trigger message can create at most one effective ai_run. This guards
duplicate webhooks and concurrent retries without changing the reply prompt.
"""
from __future__ import annotations

import hashlib
import os
import socket
import uuid
import asyncio
from datetime import datetime, timedelta
from typing import Optional

import aiomysql

from dbmysql.caozuo import get_db_connection
from dbmysql.unit_of_work import UnitOfWork
from config.settings import load_settings

_R = load_settings().reliability
ENABLED = _R.enabled
LEASE_SECONDS = _R.lease_seconds
LOCK_WAIT_SECONDS = _R.lock_wait_seconds
HOLDER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
_LOCKS = {}


def _new_uow(begin: bool = False) -> UnitOfWork:
    """本次事务边界（Phase 34.9）。

    在调用时解析模块级 `get_db_connection`，保持既有测试注入点有效
    （`ai_reliability.get_db_connection = factory`）。
    """
    return UnitOfWork(get_db_connection, begin=begin)


async def _last_user_msgid(phone: str, recipient: str) -> str:
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT msgid FROM chat_history_archive "
                    "WHERE phone_number=%s AND role='user' "
                    "ORDER BY message_time DESC, id DESC LIMIT 1", (phone,))
                row = await cur.fetchone() or {}
                return str(row.get("msgid") or "")
    except Exception:
        return ""


async def _acquire_lock(conversation_key: str, uow_factory=None) -> Optional[int]:
    """Return fencing token when this process owns the conversation, else None."""
    deadline = datetime.now().timestamp() + max(0, LOCK_WAIT_SECONDS)
    while True:
        try:
            # Phase 34.9：SELECT ... FOR UPDATE 与后续写入同一事务，每轮只提交一次。
            async with (uow_factory or _new_uow)(begin=True) as uow:
                async with uow.cursor(aiomysql.DictCursor) as cur:
                    await cur.execute(
                        "SELECT holder, lease_until, fencing_token FROM conversation_locks "
                        "WHERE conversation_key=%s FOR UPDATE", (conversation_key,))
                    row = await cur.fetchone()
                    now = datetime.now()
                    if not row:
                        token = 1
                        await cur.execute(
                            "INSERT INTO conversation_locks "
                            "(conversation_key,holder,lease_until,fencing_token) "
                            "VALUES (%s,%s,%s,%s)",
                            (conversation_key, HOLDER,
                             now + timedelta(seconds=LEASE_SECONDS), token))
                        await uow.commit()
                        return token
                    lease = row.get("lease_until")
                    token = int(row.get("fencing_token") or 0)
                    if not lease or lease <= now:
                        token += 1
                        await cur.execute(
                            "UPDATE conversation_locks SET holder=%s, lease_until=%s, "
                            "fencing_token=%s WHERE conversation_key=%s",
                            (HOLDER, now + timedelta(seconds=LEASE_SECONDS),
                             token, conversation_key))
                        await uow.commit()
                        return token
                    await uow.commit()
        except Exception as e:
            # 两个 worker 同时首次插入时，一个会撞主键；不要 fail-open，
            # 回滚（由 UnitOfWork 自动完成）后重试，下一次 SELECT 会看到对方持有的 lease。
            if "Duplicate entry" in str(e) or "1062" in str(e):
                await asyncio.sleep(0.1)
                if datetime.now().timestamp() < deadline:
                    continue
            print(f"[AI会话锁] 获取失败（放行）: {type(e).__name__}: {e}")
            return None
        if datetime.now().timestamp() >= deadline:
            print(f"[AI会话锁] 等待超时，放行: {conversation_key}")
            return None
        await asyncio.sleep(0.5)


async def _release_lock(conversation_key: str, uow_factory=None):
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(
                    "UPDATE conversation_locks SET lease_until=DATE_SUB(NOW(3), INTERVAL 1 SECOND) "
                    "WHERE conversation_key=%s AND holder=%s", (conversation_key, HOLDER))
            await uow.commit()
    except Exception as e:
        print(f"[AI会话锁] 释放失败（忽略）: {type(e).__name__}: {e}")


async def begin_run(phone: str, recipient: str, trigger_hint: str = "",
                    uow_factory=None):
    """
    返回 (run_key, fencing_token)。

    - run_key 非空：本次执行拥有该 run，finish 时必须带同一个 token；
    - run_key 为 None：同一 trigger 已处理/处理中，应跳过；
    - ("", 0)：幂等关闭或数据库异常，降级放行（保持旧行为）。
    """
    if not ENABLED or not phone:
        return "", 0
    try:
        if trigger_hint:
            # 用本次输入生成 trigger，避免同一客户快速两条消息都取到"最后一条 msgid"
            trigger = "input:" + hashlib.sha256(trigger_hint.encode("utf-8")).hexdigest()[:40]
        else:
            trigger = await _last_user_msgid(phone, recipient)
        if not trigger:
            trigger = f"auto:{trigger_hint or 'none'}"
        conversation_key = f"{phone}|{recipient or ''}"
        token = await _acquire_lock(conversation_key)
        if token is None:
            # 锁等待超时就放行，避免直接丢掉客户消息；此时 FIFO 降级。
            print(f"[AI会话锁] 未取得锁，降级放行: {conversation_key}")
            token = 0
        run_key = hashlib.sha256(f"{conversation_key}|{trigger}".encode("utf-8")).hexdigest()
        now = datetime.now()
        lease_until = now + timedelta(seconds=LEASE_SECONDS)
        effective_token = int(token or 0)
        duplicate_terminal = False
        # Phase 34.9：插入/冲突判定/接管更新在同一事务，成功只提交一次。
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "INSERT IGNORE INTO ai_runs "
                    "(run_key,conversation_key,trigger_message_key,status,lease_until,fencing_token) "
                    "VALUES (%s,%s,%s,'running',%s,%s)",
                    (run_key, conversation_key, trigger, lease_until, effective_token))
                inserted = cur.rowcount
                if not inserted:
                    await cur.execute(
                        "SELECT status,lease_until,fencing_token FROM ai_runs WHERE run_key=%s",
                        (run_key,))
                    row = await cur.fetchone() or {}
                    status = row.get("status")
                    lease = row.get("lease_until")
                    if status == "done" or (status == "running" and lease and lease > now):
                        await uow.commit()
                        duplicate_terminal = True
                    else:
                        await cur.execute(
                            "UPDATE ai_runs SET status='running', lease_until=%s, "
                            "fencing_token=fencing_token+1, last_error=NULL WHERE run_key=%s",
                            (lease_until, run_key))
                        # 取回递增后的 token：旧执行（拿着旧 token）不能再写回
                        await cur.execute(
                            "SELECT fencing_token FROM ai_runs WHERE run_key=%s", (run_key,))
                        effective_token = int(((await cur.fetchone()) or {}).get("fencing_token") or 0)
                        await uow.commit()
                else:
                    await uow.commit()
        if duplicate_terminal:
            if token:
                await _release_lock(conversation_key)
            return None, 0
        _LOCKS[run_key] = conversation_key
        return run_key, effective_token
    except Exception as e:
        print(f"[AI幂等] 检查失败（放行）: {type(e).__name__}: {e}")
        return "", 0


async def finish_run(run_key: Optional[str], ok: bool, error: str = "", *,
                     token: Optional[int] = None, uow_factory=None) -> bool:
    """结束一次 AI run。

    token 不为 None 时启用 fencing：只有当前持有者能写回；
    过期执行返回 False，且不会释放新持有者的会话锁。
    """
    if not run_key:
        return False
    applied = False
    try:
        sql = ("UPDATE ai_runs SET status=%s, lease_until=NULL, last_error=%s, "
               "updated_at=NOW(3) WHERE run_key=%s")
        params = ["done" if ok else "failed", (error or "")[:2000], run_key]
        if token is not None:
            sql += " AND fencing_token=%s"
            params.append(int(token))
        # Phase 34.9：单条状态写回一个事务。
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(sql, params)
                applied = (cur.rowcount or 0) > 0
            await uow.commit()
        if token is not None and not applied:
            print(f"[AI幂等] 忽略过期 AI run 写回: {run_key[:16]}… token={token}")
    except Exception as e:
        print(f"[AI幂等] 完成标记失败（忽略）: {type(e).__name__}: {e}")
    finally:
        conversation_key = _LOCKS.pop(run_key, "")
        # 只有写回成功才释放锁；过期执行不能解开新持有者的锁
        if conversation_key and applied:
            await _release_lock(conversation_key)
    return applied
