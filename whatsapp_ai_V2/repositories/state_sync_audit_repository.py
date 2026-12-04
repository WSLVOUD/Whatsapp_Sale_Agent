"""AI 状态同步审计 Repository（Phase 3 · Task 3.17）。

- 只做审计写入与只读查询，不参与业务状态判定。
- 手机号只存 SHA-256，不落明文。
- 审计表不存在（迁移未执行）时**静默降级**：业务不受影响，只打印一次提示。
- 任何审计异常都不能影响主流程。
"""
import hashlib
import os
from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection
from config.settings import load_settings

_table_missing = False
_warned = False


def phone_digest(phone: str) -> str:
    return hashlib.sha256((phone or "").encode("utf-8")).hexdigest()


def enabled() -> bool:
    return load_settings().misc.ai_state_audit_enabled


async def record(phone: str, recipient: str, action: str, ok: bool,
                 reason: str = "") -> bool:
    """写一条审计；失败返回 False，但绝不抛异常。"""
    global _table_missing, _warned
    if not enabled():
        return False
    if not phone:
        return False
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO ai_state_sync_audit "
                    "(phone_hash, recipient, action, ok, reason) "
                    "VALUES (%s,%s,%s,%s,%s)",
                    (phone_digest(phone), (recipient or "")[:100],
                     (action or "")[:32], 1 if ok else 0, (reason or "")[:255]))
            await conn.commit()
        return True
    except Exception as e:
        code = getattr(e, "args", [None])[0]
        if code == 1146:  # Table doesn't exist
            _table_missing = True
            if not _warned:
                _warned = True
                print("[state-audit] ai_state_sync_audit 表不存在，审计降级为仅日志")
        else:
            print(f"[state-audit] 写入失败（忽略）: {type(e).__name__}")
        return False


async def failures(limit: int = 50) -> list[dict]:
    """只读：最近的同步失败记录。"""
    n = max(1, min(int(limit or 50), 500))
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, phone_hash, recipient, action, ok, reason, created_at "
                "FROM ai_state_sync_audit WHERE ok=0 "
                "ORDER BY id DESC LIMIT %s", (n,))
            return list(await cur.fetchall() or [])


async def summary() -> dict:
    """只读：成功/失败计数（最近 24h 与全量）。"""
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT ok, COUNT(*) AS c FROM ai_state_sync_audit "
                "GROUP BY ok")
            rows = await cur.fetchall() or []
            await cur.execute(
                "SELECT COUNT(*) AS c FROM ai_state_sync_audit "
                "WHERE ok=0 AND created_at >= NOW() - INTERVAL 1 DAY")
            recent = (await cur.fetchone() or {}).get("c") or 0
    total = {"ok": 0, "failed": 0}
    for r in rows:
        key = "ok" if int(r.get("ok") or 0) else "failed"
        total[key] = int(r.get("c") or 0)
    total["failed_24h"] = int(recent)
    total["table_missing"] = _table_missing
    return total
