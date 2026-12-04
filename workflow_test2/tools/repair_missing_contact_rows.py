"""修复「客户有主、但 customer_contacts 缺主负责人关系行」的历史数据。

为什么需要：
    6001「客户管理」对非管理员账号用 `EXISTS (SELECT 1 FROM customer_contacts …)`
    过滤列表。而旧的交接（公海捞起 / 换人跟进）会先清空 `customer_contacts`
    再只补 `customer_contact_states`，没有把新主负责人补回 `customer_contacts`。
    结果是这些客户在 6001 客户管理里对负责人不可见（6003 工作台靠
    `c.recipient = 我` 兜底，所以看起来正常）。

现在交接实现已修好；本脚本只处理**修复上线前**已经产生的历史数据。

用法（默认只统计、不写库）：
    python tools/repair_missing_contact_rows.py
    python tools/repair_missing_contact_rows.py --phone 8613800000000@c.us
    python tools/repair_missing_contact_rows.py --apply

只补「主负责人自己」那一行（INSERT IGNORE），不恢复旧协同关系、不改任何状态。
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

MISSING_SQL = """
SELECT c.phone_number, c.recipient, c.state_follow
FROM customers c
WHERE c.recipient IS NOT NULL
  AND TRIM(c.recipient) <> ''
  AND c.state_follow IN (0, 1, 2, 3, 5, 6)
  AND NOT EXISTS (
        SELECT 1 FROM customer_contacts cc
        WHERE cc.phone_number = c.phone_number
          AND cc.recipient = c.recipient
  )
  {phone_filter}
ORDER BY c.id
"""

BATCH_SIZE = 300


async def main() -> int:
    ap = argparse.ArgumentParser(description="补齐 customer_contacts 缺失的主负责人关系行")
    ap.add_argument("--phone", default="", help="只处理某个号码，例如 8613800000000@c.us")
    ap.add_argument("--apply", action="store_true", help="真的写库（不加就是 dry-run）")
    args = ap.parse_args()

    phone_filter = "AND c.phone_number = %s" if args.phone else ""
    sql = MISSING_SQL.format(phone_filter=phone_filter)
    params = (args.phone,) if args.phone else ()

    from dbmysql.connection import close_db_pool, get_db_connection

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(sql, params)
            rows = list(await cur.fetchall())

        print(f"模式：{'【真写】' if args.apply else '【dry-run，不写】'}")
        print(f"需要补关系的客户：{len(rows)} 个")
        for r in rows[:20]:
            print(f"   {r['phone_number']:24} 负责人={r['recipient']:16} "
                  f"state={r['state_follow']}")
        if len(rows) > 20:
            print(f"   … 其余 {len(rows) - 20} 个略")

        written = 0
        if args.apply and rows:
            from dbmysql.repositories import repair_repository as _repair
            for start in range(0, len(rows), BATCH_SIZE):
                chunk = rows[start:start + BATCH_SIZE]
                await _repair.add_missing_contact_rows(
                    conn, [(r["phone_number"], r["recipient"]) for r in chunk])
                await conn.commit()
                written += len(chunk)
                print(f"   已补 {written}/{len(rows)} …", flush=True)

    await close_db_pool()

    if not args.apply or not rows:
        print("\n未写入。确认后加 --apply 再跑。")
        return 0

    print(f"\n✅ 已补 customer_contacts {written} 行")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
