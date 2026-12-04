"""只读一致性检查（Task 2.19）。

统计 customer_contact_states 汇总值与 new_client 的差异，以及仅存在于
new_client 的历史客户数量。**不修改任何数据**。
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aiomysql  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from common_func.client_data import get_db_connection  # noqa: E402

Q = {
    "states_rows": "SELECT COUNT(*) FROM customer_contact_states",
    "new_client_rows": "SELECT COUNT(*) FROM new_client",
    "mismatch": ("SELECT COUNT(*) FROM (SELECT phone_number, MAX(ai_state) mx "
                 "FROM customer_contact_states GROUP BY phone_number) x "
                 "JOIN new_client n ON n.phone_number=x.phone_number "
                 "WHERE n.ai_state<>x.mx"),
    "legacy_only": ("SELECT COUNT(*) FROM new_client n WHERE NOT EXISTS "
                    "(SELECT 1 FROM customer_contact_states s WHERE s.phone_number=n.phone_number)"),
}


async def main() -> int:
    load_dotenv()
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            for name, sql in Q.items():
                await cur.execute(sql)
                row = await cur.fetchone()
                print(f"{name}={list(row.values())[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
