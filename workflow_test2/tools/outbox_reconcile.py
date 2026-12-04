"""Outbox reconciliation CLI.

Read-only by default. It never resends automatically, because a timeout can mean
the provider already accepted the message. Operators can explicitly mark a row
after checking UltraMsg.

Usage:
  python tools/outbox_reconcile.py
  python tools/outbox_reconcile.py --status unknown --older-than 10
  python tools/outbox_reconcile.py --mark 123 --status failed
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dbmysql.caozuo import init_db_pool, close_db_pool, get_db_connection
from dbmysql.unit_of_work import UnitOfWork
import aiomysql


async def _run(args):
    await init_db_pool()
    try:
        # Phase 34.9：--mark 的写回也在一个事务里（只提交一次）。
        async with UnitOfWork(get_db_connection) as uow:
            conn = uow.conn
            async with conn.cursor(aiomysql.DictCursor) as cur:
                if args.mark:
                    await cur.execute(
                        "UPDATE outbox_messages SET status=%s, last_error=%s WHERE id=%s",
                        (args.status, "manual reconcile", args.mark))
                    await uow.commit()
                    print(json.dumps({"marked": args.mark, "status": args.status}))
                    return
                sql = ("SELECT id, instance, recipient, chat_id, message_type, status, "
                       "attempts, provider_msg_id, last_error, created_at, updated_at "
                       "FROM outbox_messages WHERE status=%s")
                params = [args.status]
                if args.older_than:
                    sql += " AND updated_at < DATE_SUB(NOW(3), INTERVAL %s MINUTE)"
                    params.append(args.older_than)
                sql += " ORDER BY id ASC LIMIT %s"
                params.append(args.limit)
                await cur.execute(sql, params)
                rows = await cur.fetchall()
                for r in rows:
                    for k in ("created_at", "updated_at"):
                        if r.get(k):
                            r[k] = r[k].isoformat()
                print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
    finally:
        await close_db_pool()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--status", default="unknown")
    p.add_argument("--older-than", type=int, default=0, help="minutes")
    p.add_argument("--limit", type=int, default=200)
    p.add_argument("--mark", type=int, default=0)
    args = p.parse_args()
    # Phase 31：UNKNOWN 只能人工确认后改为终态；禁止改回 pending/retry_wait 触发重发。
    markable = {"failed", "accepted", "delivered", "read", "unknown"}
    if args.mark:
        if "--status" not in sys.argv:
            p.error("--mark 必须显式指定 --status（禁止隐式置为 unknown）")
        if args.status not in markable:
            p.error(f"--mark 不允许状态 {args.status!r}；只允许 {sorted(markable)}")
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
