"""跟进计划的 SQL / DDL 访问层（Phase 6 · Batch 4）。

只做数据读写与建表，业务规则在 services/followup_plan_service.py。
"""
import os
from contextlib import asynccontextmanager
from typing import Optional

import aiomysql


DDL = """
CREATE TABLE IF NOT EXISTS followup_next (
  phone_number VARCHAR(64) NOT NULL,
  recipient    VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  next_at      DATETIME NULL,
  reason       VARCHAR(255) NULL,
  planned_at   DATETIME NULL,
  claimed_until DATETIME NULL,
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (phone_number, recipient),
  KEY idx_next_at (next_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


STEPS_DDL = """
CREATE TABLE IF NOT EXISTS followup_plan_steps (
  id           INT AUTO_INCREMENT PRIMARY KEY,
  phone_number VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  recipient    VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  step_no      INT NOT NULL,
  send_at      DATETIME NOT NULL,
  content      TEXT NOT NULL,
  content_zh   TEXT NULL,
  status       VARCHAR(16) NOT NULL DEFAULT 'pending',
  plan_id      VARCHAR(32) NOT NULL DEFAULT '',
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  started_at   DATETIME NULL,
  sent_at      DATETIME NULL,
  KEY idx_due (status, send_at),
  KEY idx_phone (phone_number, recipient, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


PURGE_LOG_DDL = """
CREATE TABLE IF NOT EXISTS followup_purge_log (
  id        INT AUTO_INCREMENT PRIMARY KEY,
  ran_at    DATETIME NOT NULL,
  deleted   INT NOT NULL DEFAULT 0,
  keep_days INT NOT NULL DEFAULT 7
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


async def _db():
    from dbmysql.repositories.connection_helpers import open_autocommit_connection
    return await open_autocommit_connection()


async def ensure_table():
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute("SELECT GET_LOCK('followup_next_schema', 30)")
            lock_row = await cur.fetchone()
            if not lock_row or lock_row[0] != 1:
                raise RuntimeError("could not acquire followup_next schema lock")
            try:
                await cur.execute(DDL)
                await cur.execute("SHOW COLUMNS FROM followup_next LIKE 'recipient'")
                if not await cur.fetchone():
                    await cur.execute(
                        "ALTER TABLE followup_next ADD COLUMN recipient VARCHAR(100) "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT ''")
                await cur.execute("SHOW COLUMNS FROM followup_next LIKE 'claimed_until'")
                if not await cur.fetchone():
                    await cur.execute(
                        "ALTER TABLE followup_next ADD COLUMN claimed_until DATETIME NULL")
                await cur.execute("SHOW COLUMNS FROM followup_next LIKE 'planned_at'")
                if not await cur.fetchone():
                    await cur.execute(
                        "ALTER TABLE followup_next ADD COLUMN planned_at DATETIME NULL")
                await cur.execute(
                    "UPDATE followup_next SET planned_at=updated_at "
                    "WHERE planned_at IS NULL")
                await cur.execute("""
                    UPDATE followup_next f
                    JOIN customers c ON f.phone_number = c.phone_number
                    SET f.recipient = c.recipient
                    WHERE f.recipient = '' AND c.recipient IS NOT NULL AND c.recipient <> ''
                """)
                await cur.execute("""
                    SELECT COLUMN_NAME
                    FROM information_schema.KEY_COLUMN_USAGE
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'followup_next'
                      AND CONSTRAINT_NAME = 'PRIMARY'
                    ORDER BY ORDINAL_POSITION
                """)
                primary_key = [row[0] for row in await cur.fetchall()]
                if primary_key != ["phone_number", "recipient"]:
                    await cur.execute(
                        "ALTER TABLE followup_next DROP PRIMARY KEY, "
                        "ADD PRIMARY KEY (phone_number, recipient)")
            finally:
                await cur.execute("SELECT RELEASE_LOCK('followup_next_schema')")
        print("[跟进计划] followup_next 表已就绪")
    finally:
        conn.close()


async def get_next(phone: str, recipient: str):
    if not recipient:
        raise ValueError("recipient is required for follow-up schedules")
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT * FROM followup_next WHERE phone_number = %s AND recipient = %s",
                (phone, recipient))
            return await cur.fetchone()
    finally:
        conn.close()


async def set_next(phone: str, when, reason: str = "", recipient: str = ""):
    if not recipient:
        raise ValueError("recipient is required for follow-up schedules")
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO followup_next "
                "(phone_number, recipient, next_at, reason, planned_at, claimed_until) "
                "VALUES (%s,%s,%s,%s,NOW(),NULL) "
                "ON DUPLICATE KEY UPDATE next_at=VALUES(next_at), "
                "reason=VALUES(reason), planned_at=NOW(), claimed_until=NULL",
                (phone, recipient, when, (reason or "")[:250]))
    finally:
        conn.close()


async def clear_next(
    phone: str, reason: str = "", recipient: Optional[str] = None,
):
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            if recipient is not None:
                await cur.execute(
                    "UPDATE followup_next SET next_at = NULL, claimed_until = NULL, reason = %s "
                    "WHERE phone_number = %s AND recipient = %s",
                    ((reason or "cancelled")[:250], phone, recipient))
            else:
                await cur.execute(
                    "UPDATE followup_next SET next_at = NULL, claimed_until = NULL, reason = %s "
                    "WHERE phone_number = %s",
                    ((reason or "cancelled")[:250], phone))
    finally:
        conn.close()


async def claim_next(
    phone: str, recipient: str, expected_next_at, expected_planned_at,
    lease_seconds: int = 1800,
) -> bool:
    if not recipient:
        return False
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_next SET claimed_until = DATE_ADD(NOW(), INTERVAL %s SECOND) "
                "WHERE phone_number = %s AND recipient = %s "
                "AND next_at = %s AND planned_at = %s "
                "AND next_at <= NOW() "
                "AND (claimed_until IS NULL OR claimed_until <= NOW())",
                (lease_seconds, phone, recipient, expected_next_at, expected_planned_at))
            return cur.rowcount == 1
    finally:
        conn.close()


async def release_next_claim(phone: str, recipient: str):
    if not recipient:
        return
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_next SET claimed_until = NULL "
                "WHERE phone_number = %s AND recipient = %s",
                (phone, recipient))
    finally:
        conn.close()


async def last_user_time(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MAX(message_time) t FROM chat_history_archive "
                "WHERE phone_number=%s AND recipient=%s AND role='user'",
                (phone, recipient))
            return (await cur.fetchone() or {}).get("t")
    finally:
        conn.close()


async def last_outbound_time(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MAX(message_time) t FROM chat_history_archive "
                "WHERE phone_number=%s AND recipient=%s AND role<>'user'",
                (phone, recipient))
            return (await cur.fetchone() or {}).get("t")
    finally:
        conn.close()


async def ensure_steps_table():
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute("SELECT GET_LOCK('followup_steps_schema', 30)")
            lock_row = await cur.fetchone()
            if not lock_row or lock_row[0] != 1:
                raise RuntimeError("could not acquire followup steps schema lock")
            try:
                await cur.execute(STEPS_DDL)
                await cur.execute("SHOW COLUMNS FROM followup_plan_steps LIKE 'recipient'")
                if not await cur.fetchone():
                    await cur.execute(
                        "ALTER TABLE followup_plan_steps ADD COLUMN recipient VARCHAR(100) "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT ''")
                await cur.execute("SHOW COLUMNS FROM followup_plan_steps LIKE 'started_at'")
                if not await cur.fetchone():
                    await cur.execute(
                        "ALTER TABLE followup_plan_steps ADD COLUMN started_at DATETIME NULL")
                await cur.execute("SHOW COLUMNS FROM followup_plan_steps LIKE 'customer_type'")
                if not await cur.fetchone():
                    await cur.execute(
                        "ALTER TABLE followup_plan_steps ADD COLUMN customer_type VARCHAR(128) NULL")
                await cur.execute("""
                    UPDATE followup_plan_steps s
                    JOIN customers c ON s.phone_number = c.phone_number
                    SET s.recipient = c.recipient
                    WHERE s.recipient = '' AND c.recipient IS NOT NULL AND c.recipient <> ''
                """)
            finally:
                await cur.execute("SELECT RELEASE_LOCK('followup_steps_schema')")
    finally:
        conn.close()


async def current_plan_type(phone: str, recipient: str):
    """Return whether an active plan exists and its persisted customer type."""
    if not recipient:
        raise ValueError("recipient is required for follow-up plans")
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT plan_id, customer_type "
                "FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status <> 'superseded' "
                "ORDER BY id DESC LIMIT 1",
                (phone, recipient))
            return await cur.fetchone()
    finally:
        conn.close()


async def set_current_plan_type_if_missing(
    phone: str, recipient: str, customer_type: str,
):
    """Attach the current profile type to legacy plans without replacing them."""
    if not recipient or not customer_type:
        return
    plan = await current_plan_type(phone, recipient)
    if not plan or plan.get("customer_type"):
        return
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET customer_type=%s "
                "WHERE phone_number=%s AND recipient=%s AND plan_id=%s "
                "AND (customer_type IS NULL OR customer_type='')",
                (customer_type[:128], phone, recipient, plan["plan_id"]))
    finally:
        conn.close()


async def supersede_plan(phone: str, recipient: str):
    if not recipient:
        raise ValueError("recipient is required for follow-up plans")
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='superseded' "
                "WHERE phone_number=%s AND recipient=%s "
                "AND status NOT IN ('superseded', 'sent')",
                (phone, recipient))
    finally:
        conn.close()


async def mark_step_sent(step_id: int):
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='sent', sent_at=NOW() "
                "WHERE id=%s AND status='sending'",
                (step_id,))
    finally:
        conn.close()


async def claim_step(step_id: int) -> bool:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps AS s "
                "LEFT JOIN followup_plan_steps AS p "
                "ON p.phone_number=s.phone_number "
                "AND p.recipient=s.recipient AND p.plan_id=s.plan_id "
                "AND p.step_no < s.step_no "
                "AND p.status NOT IN ('sent','superseded','cancelled') "
                "SET s.status='sending', s.started_at=NOW() "
                "WHERE s.id=%s AND s.status='pending' AND p.id IS NULL",
                (step_id,))
            return cur.rowcount == 1
    finally:
        conn.close()


async def unclaim_step(step_id: int) -> bool:
    """把已 claim 但未发送的步骤放回 pending（额度不足时用，保留计划）。

    Phase 34.9：`_db()` 返回 autocommit 连接，单条 UPDATE 在 execute 时
    已持久化，原来的显式提交是冗余操作，删除不改变事务语义。
    """
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='pending', started_at=NULL "
                "WHERE id=%s AND status='sending'", (step_id,))
            changed = cur.rowcount
        return changed == 1
    finally:
        conn.close()


async def reschedule_step(step_id: int, send_at) -> bool:
    """把某一步的发送时间往后挪（跟踪反馈额度满时，等 48h 窗口释放再发）。

    只改未发出的步骤；已发送/已取消的不动。
    这样这一步会一直保持 pending、按时发出去，而不是几小时后被“迟到取消”。
    """
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET send_at=%s "
                "WHERE id=%s AND status IN ('pending','sending')",
                (send_at, step_id))
            changed = cur.rowcount
        return changed == 1
    finally:
        conn.close()


async def restore_sent_step(step_id: int) -> bool:
    """把 take_due_step 预标记为 sent 的步骤放回 pending（额度拦截时用）。

    Phase 34.9：同 `unclaim_step`，autocommit 下无需额外提交。
    """
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='pending', sent_at=NULL "
                "WHERE id=%s AND status='sent'", (step_id,))
            changed = cur.rowcount
        return changed == 1
    finally:
        conn.close()


async def fail_stale_steps(age_minutes: int = 120) -> int:
    """把卡在 sending 太久的步骤也走「失败 → 重试」流程，而不是直接判死"""
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id FROM followup_plan_steps "
                "WHERE status='sending' AND started_at < "
                "DATE_SUB(NOW(), INTERVAL %s MINUTE)",
                (age_minutes,))
            ids = [r["id"] for r in await cur.fetchall()]
    finally:
        conn.close()

    for step_id in ids:
        try:
            await mark_step_failed(step_id)
        except Exception as e:
            print(f"[计划重试] 处理超时步骤 {step_id} 失败（忽略）: {e}")
    return len(ids)


async def mark_step_cancelled(step_id: int):
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='cancelled' "
                "WHERE id=%s AND status='pending'", (step_id,))
    finally:
        conn.close()


async def cancel_claimed_step(step_id: int):
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='cancelled' "
                "WHERE id=%s AND status='sending'", (step_id,))
    finally:
        conn.close()


async def ensure_purge_log():
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(PURGE_LOG_DDL)
    finally:
        conn.close()


async def mark_pending_step_sent(step_id: int) -> int:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='sent', sent_at=NOW() "
                "WHERE id=%s AND status='pending'", (step_id,))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def first_pending_step(phone: str, recipient: str, due_only: bool = False):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            sql = ("SELECT id, content, send_at FROM followup_plan_steps "
                   "WHERE phone_number=%s AND recipient=%s AND status='pending' ")
            if due_only:
                sql += "AND send_at <= NOW() "
            sql += "ORDER BY send_at ASC LIMIT 1"
            await cur.execute(sql, (phone, recipient))
            return await cur.fetchone()
    finally:
        conn.close()


async def next_pending_time(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MIN(send_at) t FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status='pending'",
                (phone, recipient))
            return ((await cur.fetchone()) or {}).get("t")
    finally:
        conn.close()


async def due_customers(limit: int = 20):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("""
                SELECT f.phone_number, f.recipient, f.next_at, f.reason,
                       f.planned_at,
                       COALESCE(cs.ai_state,1)        AS ai_state,
                       COALESCE(cs.followup_state,0)  AS followup_state,
                       COALESCE(cs.agent_mode,'turing') AS agent_mode,
                       COALESCE(cs.state_follow, c.state_follow) AS state_follow
                FROM followup_next f
                JOIN customers c ON c.phone_number = f.phone_number
                LEFT JOIN customer_contact_states cs
                  ON cs.phone_number = f.phone_number
                 AND cs.recipient = f.recipient
                WHERE f.next_at IS NOT NULL AND f.next_at <= NOW()
                  AND (f.claimed_until IS NULL OR f.claimed_until <= NOW())
                  AND NOT EXISTS (
                      SELECT 1 FROM followup_plan_steps s
                      WHERE s.phone_number = f.phone_number
                        AND s.recipient = f.recipient
                        AND s.status IN ('pending', 'sending', 'failed')
                  )
                  AND (c.recipient = f.recipient OR EXISTS (
                      SELECT 1 FROM customer_contacts cc
                      WHERE cc.phone_number = c.phone_number
                        AND cc.recipient = f.recipient
                  ))
                GROUP BY f.phone_number, f.next_at, f.reason, f.planned_at,
                         f.recipient, cs.ai_state, cs.followup_state, cs.agent_mode
                ORDER BY f.next_at ASC
                LIMIT %s
            """, (limit,))
            return await cur.fetchall()
    finally:
        conn.close()


async def bootstrap_candidates(recipient: str, phone: str = ""):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("""
                SELECT c.phone_number
                FROM customers c
                LEFT JOIN customer_contact_states cs
                  ON cs.phone_number = c.phone_number
                 AND cs.recipient = %s
                LEFT JOIN followup_next f
                  ON f.phone_number = c.phone_number
                 AND f.recipient = %s
                WHERE COALESCE(cs.agent_mode,'turing') IN ('followup','activation')
                  AND COALESCE(cs.ai_state,1) = 1
                  AND COALESCE(cs.state_follow, c.state_follow, 0) <> 3
                  AND (c.recipient = %s OR EXISTS (
                      SELECT 1 FROM customer_contacts cc
                      WHERE cc.phone_number = c.phone_number
                        AND cc.recipient = %s
                  ))
                  AND (%s = '' OR c.phone_number = %s)
                  AND (f.next_at IS NULL)
                GROUP BY c.phone_number
            """, (recipient, recipient, recipient, recipient, phone, phone))
            return await cur.fetchall()
    finally:
        conn.close()


async def bootstrap_set_next(phone: str, recipient: str, when) -> None:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO followup_next "
                "(phone_number, recipient, next_at, reason, planned_at, claimed_until) "
                "VALUES (%s,%s,%s,%s,NOW(),NULL) "
                "ON DUPLICATE KEY UPDATE "
                "reason=IF(next_at IS NULL, VALUES(reason), reason), "
                "planned_at=IF(next_at IS NULL, VALUES(planned_at), planned_at), "
                "claimed_until=IF(next_at IS NULL, NULL, claimed_until), "
                "next_at=IF(next_at IS NULL, VALUES(next_at), next_at)",
                (phone, recipient, when, "首次排期"))
    finally:
        conn.close()


async def pending_steps(phone: str, recipient: str, limit: int = 2):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT step_no, send_at, content FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status='pending' "
                "ORDER BY send_at ASC LIMIT %s", (phone, recipient, int(limit)))
            return await cur.fetchall()
    finally:
        conn.close()


async def cancel_pending(phone: str, recipient: str = "") -> int:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            if recipient:
                await cur.execute(
                    "UPDATE followup_plan_steps SET status='cancelled' "
                    "WHERE phone_number=%s AND recipient=%s AND status='pending'",
                    (phone, recipient))
            else:
                await cur.execute(
                    "UPDATE followup_plan_steps SET status='cancelled' "
                    "WHERE phone_number=%s AND status='pending'", (phone,))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def pause_pending(phone: str, recipient: str = "") -> int:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            if recipient:
                await cur.execute(
                    "UPDATE followup_plan_steps SET status='paused' "
                    "WHERE phone_number=%s AND recipient=%s AND status='pending'",
                    (phone, recipient))
            else:
                await cur.execute(
                    "UPDATE followup_plan_steps SET status='paused' "
                    "WHERE phone_number=%s AND status='pending'", (phone,))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def sent_step_stats(phone: str, recipient: str) -> dict:
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT COUNT(*) n, MAX(step_no) mx FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status='sent'",
                (phone, recipient))
            return await cur.fetchone() or {}
    finally:
        conn.close()


async def due_steps(limit: int = 20):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("""
                SELECT s.id, s.phone_number, s.recipient, s.step_no, s.send_at, s.content,
                       s.created_at,
                       COALESCE(cs.ai_state,1)        AS ai_state,
                       COALESCE(cs.followup_state,0)  AS followup_state,
                       COALESCE(cs.agent_mode,'turing') AS agent_mode,
                       COALESCE(cs.state_follow, c.state_follow) AS state_follow
                FROM followup_plan_steps s
                JOIN customers c ON c.phone_number = s.phone_number
                LEFT JOIN customer_contact_states cs
                  ON cs.phone_number = s.phone_number
                 AND cs.recipient = s.recipient
                WHERE s.status='pending' AND s.send_at <= NOW()
                  AND s.plan_id = (
                      SELECT p.plan_id FROM followup_plan_steps p
                      WHERE p.phone_number = s.phone_number
                        AND p.recipient = s.recipient
                        AND p.status <> 'superseded'
                      ORDER BY p.id DESC LIMIT 1)
                  AND (c.recipient = s.recipient OR EXISTS (
                      SELECT 1 FROM customer_contacts cc
                      WHERE cc.phone_number = c.phone_number
                        AND cc.recipient = s.recipient
                  ))
                  AND COALESCE(cs.ai_state,1) = 1
                  AND COALESCE(cs.agent_mode,'turing') IN ('followup','activation')
                  AND COALESCE(cs.state_follow, c.state_follow, 0) <> 3
                GROUP BY s.id, s.phone_number, s.recipient, s.step_no,
                         s.send_at, s.content, s.created_at,
                         cs.ai_state, cs.followup_state, cs.agent_mode
                ORDER BY s.send_at ASC
                LIMIT %s
            """, (limit,))
            return await cur.fetchall()
    finally:
        conn.close()


async def steps_by_content(phone: str, recipient: str = ""):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            if recipient:
                await cur.execute(
                    "SELECT id, content FROM followup_plan_steps "
                    "WHERE phone_number=%s AND recipient=%s "
                    "AND status IN ('pending','paused')", (phone, recipient))
            else:
                await cur.execute(
                    "SELECT id, content FROM followup_plan_steps "
                    "WHERE phone_number=%s AND status IN ('pending','paused')", (phone,))
            return await cur.fetchall()
    finally:
        conn.close()


async def mark_step_sent_if_pending(step_id: int) -> int:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='sent', sent_at=NOW() "
                "WHERE id=%s AND status IN ('pending','paused')", (step_id,))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def latest_plan_id(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT plan_id FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s "
                "AND status <> 'superseded' "
                "ORDER BY id DESC LIMIT 1", (phone, recipient))
            row = await cur.fetchone()
            return (row or {}).get("plan_id")
    finally:
        conn.close()


async def paused_steps(phone: str, recipient: str, plan_id: str,
                       limit: int = 200):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, content FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND plan_id=%s "
                "AND status='paused' LIMIT %s",
                (phone, recipient, plan_id, int(limit)))
            return await cur.fetchall()
    finally:
        conn.close()


async def contact_state(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT ai_state, agent_mode FROM customer_contact_states "
                "WHERE phone_number=%s AND recipient=%s LIMIT 1",
                (phone, recipient))
            return await cur.fetchone()
    finally:
        conn.close()


async def customer_state_with_recipient(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT COALESCE(cs.state_follow, c.state_follow) AS state_follow, "
                "c.recipient FROM customers c "
                "LEFT JOIN customer_contact_states cs "
                "  ON cs.phone_number=c.phone_number AND cs.recipient=%s "
                "WHERE c.phone_number=%s LIMIT 1", (recipient, phone))
            return await cur.fetchone()
    finally:
        conn.close()


async def has_customer_contact(phone: str, recipient: str) -> bool:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT 1 FROM customer_contacts "
                "WHERE phone_number=%s AND recipient=%s LIMIT 1",
                (phone, recipient))
            return bool(await cur.fetchone())
    finally:
        conn.close()


async def restore_steps(ids: list) -> int:
    if not ids:
        return 0
    placeholders = ",".join(["%s"] * len(ids))
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='pending' "
                "WHERE id IN (" + placeholders + ") AND status IN ('paused','cancelled')",
                tuple(ids))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def min_pending_time_in_plan(phone: str, recipient: str, plan_id: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MIN(send_at) AS nxt FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status='pending' "
                "AND plan_id=%s", (phone, recipient, plan_id))
            return ((await cur.fetchone()) or {}).get("nxt")
    finally:
        conn.close()


async def find_step_by_exact_content(phone: str, recipient: str, content: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s "
                "AND content=%s "
                "AND status IN ('pending','sending','superseded') "
                "ORDER BY CASE status WHEN 'sending' THEN 0 "
                "WHEN 'pending' THEN 1 ELSE 2 END, send_at ASC, id DESC "
                "LIMIT 1",
                (phone, recipient, content))
            return await cur.fetchone()
    finally:
        conn.close()


async def mark_step_sent_superseded(step_id: int) -> bool:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps "
                "SET status='sent', sent_at=COALESCE(sent_at,NOW()) "
                "WHERE id=%s AND status IN ('pending','sending','superseded')",
                (step_id,))
            return cur.rowcount == 1
    finally:
        conn.close()


async def unsent_steps(phone: str, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, content, created_at FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status <> 'sent' "
                "ORDER BY created_at ASC, step_no ASC, id ASC",
                (phone, recipient))
            return await cur.fetchall()
    finally:
        conn.close()


async def outbound_messages_since(phone: str, recipient: str, since):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, chat, message_time FROM chat_history_archive "
                "WHERE phone_number=%s AND recipient=%s AND role <> 'user' "
                "AND message_time >= %s ORDER BY message_time ASC, id ASC",
                (phone, recipient, since))
            return await cur.fetchall()
    finally:
        conn.close()


async def mark_step_sent_at(step_id: int, when) -> int:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps "
                "SET status='sent', sent_at=%s "
                "WHERE id=%s AND status <> 'sent'", (when, step_id))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def sending_step_retry(step_id: int):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT retry_count FROM followup_plan_steps "
                "WHERE id=%s AND status='sending'", (step_id,))
            return await cur.fetchone()
    finally:
        conn.close()


async def reschedule_step_retry(step_id: int, tries: int, delay: int) -> None:
    """发送失败后的重试排期：+delay 分钟再试（与额度顺延的绝对时间不同）。"""
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps "
                "SET retry_count=%s, status='pending', started_at=NULL, "
                "    send_at = DATE_ADD(NOW(), INTERVAL %s MINUTE) "
                "WHERE id=%s AND status='sending'", (tries, delay, step_id))
    finally:
        conn.close()


async def fail_step(step_id: int, tries: int) -> None:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps "
                "SET retry_count=%s, status='failed' "
                "WHERE id=%s AND status='sending'", (tries, step_id))
    finally:
        conn.close()


async def last_purge_run():
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT ran_at FROM followup_purge_log ORDER BY id DESC LIMIT 1")
            return await cur.fetchone()
    finally:
        conn.close()


async def days_since(when) -> int:
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SELECT TIMESTAMPDIFF(DAY, %s, NOW()) d", (when,))
            return int(((await cur.fetchone()) or {}).get("d") or 0)
    finally:
        conn.close()


async def delete_stale_steps(keep_days: int) -> int:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM followup_plan_steps "
                "WHERE status IN ('superseded', 'cancelled') "
                "AND created_at < DATE_SUB(NOW(), INTERVAL %s DAY)",
                (int(keep_days),))
            return int(cur.rowcount or 0)
    finally:
        conn.close()


async def insert_purge_log(deleted: int, keep_days: int) -> None:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO followup_purge_log (ran_at, deleted, keep_days) "
                "VALUES (NOW(), %s, %s)", (deleted, keep_days))
    finally:
        conn.close()


async def trim_purge_log(limit: int = 20) -> None:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM followup_purge_log WHERE id NOT IN "
                "(SELECT id FROM (SELECT id FROM followup_purge_log "
                " ORDER BY id DESC LIMIT %s) t)", (int(limit),))
    finally:
        conn.close()


async def replace_plan_steps(phone: str, recipient: str, plan_id: str,
                             steps: list, customer_type: str = "",
                             uow_factory=None) -> None:
    """原子替换计划：旧步骤置 superseded + 新步骤插入，同一事务。

    Phase 34.9：事务边界交给 UnitOfWork（自动提交连接需 begin=True）。
    """
    from dbmysql.unit_of_work import UnitOfWork

    @asynccontextmanager
    async def _session():
        conn = await _db()
        try:
            yield conn
        finally:
            conn.close()

    def _new_uow():
        return UnitOfWork(_session, begin=True)

    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE followup_plan_steps SET status='superseded' "
                "WHERE phone_number=%s AND recipient=%s "
                "AND status NOT IN ('superseded', 'sent')",
                (phone, recipient))
            for st in steps:
                await cur.execute(
                    "INSERT INTO followup_plan_steps "
                    "(phone_number, recipient, step_no, send_at, content, content_zh, "
                    "plan_id, customer_type) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (phone, recipient, int(st["no"]), st["at"], st["text"],
                     st.get("text_zh") or "", plan_id,
                     customer_type[:128] if customer_type else None))
        await uow.commit()


async def recent_conversation_chats(phone: str, recipient: str, limit: int = 20):
    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT chat FROM conversations "
                "WHERE phone_number=%s AND recipient=%s "
                "ORDER BY time DESC LIMIT %s", (phone, recipient, int(limit)))
            return await cur.fetchall()
    finally:
        conn.close()


