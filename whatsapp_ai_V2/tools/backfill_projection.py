"""Backfill canonical inbox_messages that are missing from legacy archive.

Dry-run by default. Use --apply to project. This does not call AI or send messages.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common_func.client_data import init_db_pool, close_db_pool, get_db_connection
from common_func.legacy_projection import project_event
import aiomysql


async def run(apply: bool, limit: int):
    await init_db_pool()
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    """
                    SELECT m.instance, m.provider_msg_id, m.chat_id, m.direction,
                           m.message_type, m.content, m.provider_timestamp
                    FROM inbox_messages m
                    LEFT JOIN chat_history_archive a
                      ON a.msgid COLLATE utf8mb4_unicode_ci =
                         m.provider_msg_id COLLATE utf8mb4_unicode_ci
                    WHERE a.id IS NULL
                      AND m.provider_msg_id NOT LIKE 'projection-live-%%'
                    ORDER BY m.id ASC
                    LIMIT %s
                    """,
                    (limit,),
                )
                rows = await cur.fetchall()
        print("missing", len(rows))
        for r in rows:
            print(r["instance"], r["provider_msg_id"], r["direction"],
                  (r.get("content") or "")[:60])
            if apply:
                ok = await project_event({
                    "event_type": "message_received",
                    "instance": r["instance"],
                    "provider_msg_id": r["provider_msg_id"],
                })
                print("  projected", ok)
    finally:
        await close_db_pool()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true")
    p.add_argument("--limit", type=int, default=50)
    a = p.parse_args()
    asyncio.run(run(a.apply, a.limit))
