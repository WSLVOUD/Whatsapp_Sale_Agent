"""跟踪反馈 AI 发送额度（Service 层）：滚动 36 小时最多 2 条实际 WhatsApp 消息。

Phase 21 §7.3/§9：实现从 `api/followup_quota.py` 迁到 Service 层，
`api/followup_quota.py` 仅保留兼容导出。

设计要点（对应 ai优化计划.md 需求一）：
  * 只统计 `send_source='followup_ai'`；普通销售 AI、人工、固定话术不计。
  * 按拆分后的实际条数（part）统计：一次发 2 段 = 占 2 条额度。
  * 同一客户用 GET_LOCK 串行化检查+预留，不同客户互不阻塞。
  * `(task_id, part_index)` 唯一键：同一任务重试不会重复占额度。
  * 额度表读不到 → followup_ai 失败关闭（只影响它自己）。
  * unknown 计入额度，避免盲目重发导致超发。
"""
from __future__ import annotations

import os

import aiomysql

from dbmysql.repositories.connection_helpers import get_db_connection
from dbmysql.unit_of_work import UnitOfWork
from config.settings import load_settings

_Q = load_settings().followup_quota
MAX_PER_WINDOW = _Q.max_per_window
WINDOW_HOURS = _Q.window_hours
ENABLED = _Q.enabled

COUNTED_STATUSES = ("reserved", "sending", "success", "unknown")
SOURCE = "followup_ai"

_DDL = """
CREATE TABLE IF NOT EXISTS followup_send_log (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  phone_number VARCHAR(64) NOT NULL,
  recipient VARCHAR(100) NOT NULL DEFAULT '',
  task_id VARCHAR(191) NOT NULL,
  part_index INT NOT NULL DEFAULT 0,
  send_source VARCHAR(32) NOT NULL DEFAULT 'followup_ai',
  outbox_id BIGINT UNSIGNED NULL,
  provider_msg_id VARCHAR(191) NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'reserved',
  reserved_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  sent_at DATETIME(3) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_followup_task_part (task_id, part_index),
  KEY idx_followup_window (phone_number, recipient, status, reserved_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

_seen_lock = "fu"


def _new_uow():
    """默认事务实现：使用本模块的 get_db_connection 符号，保持既有测试注入点可用。"""
    return UnitOfWork(get_db_connection)


async def ensure_table(uow_factory=None) -> None:
    # Phase 34.9：事务边界由 UnitOfWork 统一管理（成功提交、异常回滚）。
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(_DDL)
        await uow.commit()


def _placeholders(n: int) -> str:
    return ", ".join(["%s"] * n)


async def _count_window(cur, phone: str, recipient: str,
                        exclude_task: str = "") -> int:
    sql = (
        "SELECT COUNT(*) AS c FROM followup_send_log "
        "WHERE phone_number=%s AND recipient=%s "
        "AND status IN (" + _placeholders(len(COUNTED_STATUSES)) + ") "
        "AND COALESCE(sent_at, reserved_at) >= "
        "DATE_SUB(NOW(3), INTERVAL %s HOUR)"
    )
    params = [phone, recipient, *COUNTED_STATUSES, WINDOW_HOURS]
    if exclude_task:
        sql += " AND task_id <> %s"
        params.append(exclude_task)
    await cur.execute(sql, tuple(params))
    row = await cur.fetchone()
    return int((row[0] if isinstance(row, (tuple, list)) else row.get("c")) or 0)


async def reserve(phone: str, recipient: str, task_id: str, parts: int,
                  source: str = SOURCE, uow_factory=None) -> tuple[bool, str]:
    """为本次发送预留额度。返回 (ok, reason)。

    Phase 34.9：整段操作在一个 UnitOfWork 事务内；成功只 commit 一次，
    额度超限/异常由事务回滚，不再各分支自行 commit/rollback。
    """
    if not ENABLED:
        return True, "disabled"
    if source != SOURCE:
        return True, "not_followup"
    n = max(1, int(parts or 1))
    lock_name = f"fu:{phone}:{recipient}"
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cur:
                await cur.execute("SELECT GET_LOCK(%s, 5) AS ok", (lock_name,))
                got = await cur.fetchone()
                if not got or int(got.get("ok") or 0) != 1:
                    return False, "followup_quota_busy"
                try:
                    await cur.execute(_DDL)
                    await cur.execute(
                        "SELECT part_index FROM followup_send_log WHERE task_id=%s",
                        (task_id,))
                    have = {int(r["part_index"]) for r in (await cur.fetchall() or [])}
                    need = [i for i in range(n) if i not in have]
                    if not need:
                        await uow.commit()
                        return True, "already_reserved"
                    used = await _count_window(cur, phone, recipient,
                                               exclude_task=task_id)
                    if used + len(need) > MAX_PER_WINDOW:
                        await uow.rollback()
                        return False, "followup_quota_exceeded"
                    for i in need:
                        from dbmysql.repositories.followup_quota_repository import (
                            insert_part)
                        await insert_part(cur, phone, recipient, task_id, i, source)
                    await uow.commit()
                    return True, "reserved"
                finally:
                    try:
                        await cur.execute("SELECT RELEASE_LOCK(%s)", (lock_name,))
                    except Exception:
                        pass
    except Exception as e:
        print(f"[跟进额度] 预留失败（失败关闭）: {type(e).__name__}: {e}")
        return False, "followup_quota_unavailable"


async def mark_result(task_id: str, part_index: int, status: str,
                      provider_msg_id: str = "", outbox_id: int | None = None,
                      uow_factory=None) -> None:
    """回写单条 part 的发送结果。status: success/failed/unknown/sending。"""
    if status not in ("success", "failed", "unknown", "sending"):
        status = "unknown"
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                from dbmysql.repositories.followup_quota_repository import (
                    mark_result as _mark_result)
                await _mark_result(cur, task_id, int(part_index), status,
                                   provider_msg_id, outbox_id)
            await uow.commit()
    except Exception as e:
        print(f"[跟进额度] 回写失败（忽略）: {type(e).__name__}: {e}")


async def verify(task_id: str, part_index: int) -> str:
    """worker 发送前复核。返回状态：reserved/sending/success/unknown/failed/missing。"""
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT status FROM followup_send_log "
                    "WHERE task_id=%s AND part_index=%s",
                    (task_id, int(part_index)))
                row = await cur.fetchone()
        return (row or {}).get("status") or "missing"
    except Exception as e:
        print(f"[跟进额度] 复核失败（失败关闭）: {type(e).__name__}: {e}")
        return "unavailable"


async def remaining(phone: str, recipient: str):
    """本窗口还剩几条额度（None = 额度功能关闭/查不到）。"""
    if not ENABLED:
        return None
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                used = await _count_window(cur, phone, recipient)
        return max(0, MAX_PER_WINDOW - used)
    except Exception as e:
        print(f"[跟进额度] 查询剩余额度失败（忽略）: {type(e).__name__}: {e}")
        return None


async def earliest_expiry(phone: str, recipient: str):
    """窗口内最早一条记录「过期」的时刻（= 最早发送时间 + 窗口长度 + 1 分钟余量）。

    注意：不能再返回发送时间本身；否则额度满时把计划改到过去，会每 30 秒
    重试一次、直到迟到被取消。加 1 分钟余量是为了让计数 SQL 的 `>=` 边界
    真正滚出窗口。
    """
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT MIN(COALESCE(sent_at, reserved_at)) FROM followup_send_log "
                    "WHERE phone_number=%s AND recipient=%s AND status IN ("
                    + _placeholders(len(COUNTED_STATUSES)) + ") "
                    "AND COALESCE(sent_at, reserved_at) >= "
                    "DATE_SUB(NOW(3), INTERVAL %s HOUR)",
                    (phone, recipient, *COUNTED_STATUSES, WINDOW_HOURS))
                row = await cur.fetchone()
        if not row or not row[0]:
            return None
        from datetime import timedelta
        return row[0] + timedelta(hours=WINDOW_HOURS, minutes=1)
    except Exception:
        return None
