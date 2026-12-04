"""回填人工接管：只处理「最后一条消息确定是人工发出」的会话。

判定依据是 `origin='human'`（由 author 证明是手机端发送），
**不**根据消息文本、时间、空值等推断（计划 §5.1 明确禁止）。

用法：
    python tools/backfill_human_takeover.py            # 只打印
    python tools/backfill_human_takeover.py --apply    # 执行
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

_SERVICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.caozuo import get_db_connection, set_takeover, init_db_pool  # noqa: E402

QUERY = """
SELECT a.phone_number, a.recipient, a.message_time
FROM chat_history_archive a
JOIN (
    SELECT phone_number, recipient, MAX(id) AS mid
    FROM chat_history_archive
    WHERE origin IS NOT NULL
    GROUP BY phone_number, recipient
) t ON t.mid = a.id
WHERE a.origin = 'human'
ORDER BY a.message_time DESC
"""


async def find_candidates():
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(QUERY)
            return [tuple(r) for r in (await cur.fetchall() or [])]


async def current_state(phone, recipient):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT ai_state, takeover_by FROM customer_contact_states "
                "WHERE phone_number=%s AND recipient=%s", (phone, recipient))
            row = await cur.fetchone()
    if not row:
        return 1, None
    return int(row[0] or 0), row[1]


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    await init_db_pool()
    rows = await find_candidates()
    print(f"候选（最后一条是 human 的会话）: {len(rows)}")
    done = 0
    for phone, recipient, when in rows:
        ai_state, by = await current_state(phone, recipient)
        if by:
            print(f"  跳过 {phone}/{recipient}：已有接管 {by}")
            continue
        print(f"  {'执行' if args.apply else '待执行'} {phone}/{recipient} "
              f"ai_state={ai_state} last={when}")
        if args.apply:
            ok = await set_takeover(phone, recipient, by=recipient,
                                    reason="human_message")
            if ok:
                done += 1
    print(f"完成: {done}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
