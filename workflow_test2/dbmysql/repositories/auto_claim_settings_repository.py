"""自动捞起设置（Phase 36 v2）：每个业务员一行开关配置。

- `recipient` 主键；`enabled` 1/0；`count` 每次捞取数量；
- `auto_activation` 捞起后是否自动接入激活客户AI（Phase 36 追加列）；
- `next_run_at` 由数据库时间计算（`NOW(3)`），避免 6003 与 MySQL 时区不一致；
- 表在首次访问时 `CREATE TABLE IF NOT EXISTS`（与 `task_leases` 同一模式），
  已有表缺列时用 `SHOW COLUMNS` + `ALTER TABLE` 补齐。
"""
import aiomysql

from dbmysql.connection import get_db_connection

_ensured = False

_DDL = """
CREATE TABLE IF NOT EXISTS auto_claim_settings (
  recipient VARCHAR(64) NOT NULL,
  enabled TINYINT NOT NULL DEFAULT 0,
  count INT NOT NULL DEFAULT 5,
  auto_activation TINYINT NOT NULL DEFAULT 0,
  next_run_at DATETIME(3) NULL,
  last_run_at DATETIME(3) NULL,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
    ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (recipient)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


async def _ensure(cur) -> None:
    global _ensured
    if _ensured:
        return
    await cur.execute(_DDL)
    await cur.execute(
        "SHOW COLUMNS FROM auto_claim_settings LIKE 'auto_activation'")
    if not await cur.fetchone():
        await cur.execute(
            "ALTER TABLE auto_claim_settings "
            "ADD COLUMN auto_activation TINYINT NOT NULL DEFAULT 0")
    _ensured = True


async def get(recipient: str) -> dict | None:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await _ensure(cur)
            await cur.execute(
                "SELECT recipient, enabled, count, auto_activation, "
                "       next_run_at, last_run_at, "
                "       TIMESTAMPDIFF(SECOND, NOW(3), next_run_at) AS seconds_until_next "
                "FROM auto_claim_settings WHERE recipient=%s", (recipient,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def save(recipient: str, enabled: bool, count: int,
               auto_activation: bool = False,
               next_in_seconds: int | None = None) -> None:
    """新增/更新设置。

    `next_in_seconds` 为 None 时保留原 `next_run_at`（开关本身不改变排期），
    非 None 时按数据库时间 `NOW(3) + N 秒` 重设（打开开关/执行完成后用）。
    """
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await _ensure(cur)
            await cur.execute(
                "INSERT INTO auto_claim_settings "
                "(recipient, enabled, count, auto_activation, next_run_at) "
                "VALUES (%s, %s, %s, %s, IF(%s IS NULL, NULL, "
                "        DATE_ADD(NOW(3), INTERVAL %s SECOND))) "
                "ON DUPLICATE KEY UPDATE "
                "  enabled=VALUES(enabled), count=VALUES(count), "
                "  auto_activation=VALUES(auto_activation), "
                "  next_run_at=IF(%s IS NULL, next_run_at, VALUES(next_run_at))",
                (recipient, 1 if enabled else 0, int(count),
                 1 if auto_activation else 0,
                 next_in_seconds, next_in_seconds, next_in_seconds))
        await conn.commit()


async def list_due() -> list[dict]:
    """已开启且到点的设置（`next_run_at` 为空的也视为到点，防漏跑）。"""
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await _ensure(cur)
            await cur.execute(
                "SELECT recipient, enabled, count, auto_activation, next_run_at "
                "FROM auto_claim_settings "
                "WHERE enabled=1 AND (next_run_at IS NULL OR next_run_at <= NOW(3)) "
                "ORDER BY next_run_at IS NULL DESC, next_run_at ASC")
            rows = list(await cur.fetchall() or [])
    return [dict(r) for r in rows]


async def mark_run(recipient: str, next_in_seconds: int) -> None:
    """记录本次执行时间并排下一次。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await _ensure(cur)
            await cur.execute(
                "UPDATE auto_claim_settings "
                "SET last_run_at=NOW(3), "
                "    next_run_at=DATE_ADD(NOW(3), INTERVAL %s SECOND) "
                "WHERE recipient=%s", (int(next_in_seconds), recipient))
        await conn.commit()
