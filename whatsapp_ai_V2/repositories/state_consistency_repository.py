"""Phase 31 · 阶段 7：CRM 状态一致性只读检查。

customer_contact_states 是权威数据；new_client.ai_state 是旧投影。
本模块只读，不写库，用于测试/运维检查两条状态是否一致。

调用方传入 cursor，事务边界由调用方控制。
"""
from __future__ import annotations

from typing import Any


def _row_value(row: Any, key: str, index: int):
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[index]
    except Exception:
        return None


async def find_mismatches(cur, limit: int = 200) -> dict:
    """返回 {legacy_vs_derived: [...], missing_legacy: [...]}。

    - legacy_vs_derived：new_client.ai_state 与 MAX(states.ai_state) 归一化后不一致；
    - missing_legacy：有 states 但 new_client 没有对应行。
    """
    n = max(1, min(int(limit or 200), 2000))
    await cur.execute(
        """
        SELECT n.phone_number,
               n.ai_state AS legacy_state,
               MAX(s.ai_state) AS derived_state
        FROM new_client n
        JOIN customer_contact_states s
          ON BINARY s.phone_number = BINARY n.phone_number
        GROUP BY n.phone_number, n.ai_state
        HAVING (CASE WHEN COALESCE(MAX(s.ai_state), 0) > 0 THEN 1 ELSE 0 END)
               <> (CASE WHEN COALESCE(n.ai_state, 0) > 0 THEN 1 ELSE 0 END)
        LIMIT %s
        """, (n,))
    forward = [
        {"phone_number": _row_value(r, "phone_number", 0),
         "legacy_state": _row_value(r, "legacy_state", 1),
         "derived_state": _row_value(r, "derived_state", 2)}
        for r in (await cur.fetchall() or [])
    ]

    await cur.execute(
        """
        SELECT DISTINCT s.phone_number
        FROM customer_contact_states s
        LEFT JOIN new_client n
          ON BINARY n.phone_number = BINARY s.phone_number
        WHERE n.phone_number IS NULL
        LIMIT %s
        """, (n,))
    missing = [{"phone_number": _row_value(r, "phone_number", 0)}
               for r in (await cur.fetchall() or [])]
    return {"legacy_vs_derived": forward, "missing_legacy": missing}


async def is_consistent(cur, limit: int = 200) -> bool:
    data = await find_mismatches(cur, limit)
    return not data["legacy_vs_derived"] and not data["missing_legacy"]
