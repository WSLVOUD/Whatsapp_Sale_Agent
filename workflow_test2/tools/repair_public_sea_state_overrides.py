"""清理「客户已在公海，但按业务员状态仍停在旧页签」的历史数据。

为什么需要：
    6003 工作台列表的状态取 `COALESCE(customer_contact_states.state_follow,
    customers.state_follow)`。以前「掉落公海」只改 customers/sales，没有清掉
    `customer_contact_states.state_follow`，于是客户已经在公海了，原业务员的
    「激活/跟进/逼单…」页签仍然显示它——点「掉落公海」看起来像是没成功。

    现在写入已修复（客户级状态变更会清空按人状态）；本脚本只修历史数据：
    把「customers.state_follow=4 且 cs.state_follow 不是 4」的行置 NULL，
    让列表回落到客户级状态。

用法（默认只统计）：
    python tools/repair_public_sea_state_overrides.py
    python tools/repair_public_sea_state_overrides.py --apply
"""
import argparse
import asyncio
import os
import sys

import aiomysql
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

load_dotenv(os.path.join(_SERVICE, ".env"))

FIND_SQL = """
SELECT cs.phone_number, cs.recipient AS cs_recipient, cs.state_follow,
       c.recipient AS owner, c.return_time
FROM customers c
JOIN customer_contact_states cs ON cs.phone_number = c.phone_number
WHERE c.state_follow = 4
  AND cs.state_follow IS NOT NULL
  AND cs.state_follow <> 4
ORDER BY c.return_time DESC
"""


async def main() -> int:
    ap = argparse.ArgumentParser(
        description="清理公海客户残留的按业务员状态覆盖")
    ap.add_argument("--apply", action="store_true", help="真的写库（不加就是 dry-run）")
    args = ap.parse_args()

    from dbmysql.connection import close_db_pool, get_db_connection

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(FIND_SQL)
            rows = list(await cur.fetchall())

        print(f"模式：{'【真写】' if args.apply else '【dry-run，不写】'}")
        print(f"需要清理的按人状态行：{len(rows)}")
        for r in rows[:20]:
            print(f"   {r['phone_number']:24} 按人={r['cs_recipient']:12} "
                  f"cs.state={r['state_follow']}  客户负责人={r['owner']}")
        if len(rows) > 20:
            print(f"   … 其余 {len(rows) - 20} 行略")

        if args.apply and rows:
            from dbmysql.repositories import repair_repository as _repair
            affected = await _repair.clear_public_sea_state_overrides(conn)
            await conn.commit()
            print(f"\n✅ 已清空 {affected} 行按人状态（客户级状态保留）")
        else:
            print("\n未写入。确认后加 --apply 再跑。")

    await close_db_pool()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
