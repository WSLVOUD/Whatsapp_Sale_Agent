"""AI 状态 / 客户归属 只读一致性巡检（Phase 3 · Task 3.18）。

严格只读：只执行 SELECT，不修改任何数据、不恢复 AI、不取消接管、不触发 n8n/WhatsApp。
用法：
    python tools/state_consistency_report.py
    python tools/state_consistency_report.py --json
    python tools/state_consistency_report.py --only mismatch,multi_owner

建议只在测试环境配置 cron，示例见 deploy/phase3/state-consistency.cron。
"""
import argparse
import asyncio
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import aiomysql  # noqa: E402

from common_func.client_data import get_db_connection  # noqa: E402


# (key, 说明, 计数 SQL, 样例 SQL)
CHECKS = [
    ("mismatch",
     "states 的 MAX(ai_state) 与 new_client.ai_state 不一致",
     """
     SELECT COUNT(*) AS c FROM (
       SELECT phone_number, MAX(ai_state) AS mx
       FROM customer_contact_states GROUP BY phone_number
     ) s JOIN new_client n ON n.phone_number = s.phone_number
     WHERE n.ai_state <> s.mx
     """,
     """
     SELECT s.phone_number, s.mx AS states_max, n.ai_state AS legacy
     FROM (SELECT phone_number, MAX(ai_state) AS mx
           FROM customer_contact_states GROUP BY phone_number) s
     JOIN new_client n ON n.phone_number = s.phone_number
     WHERE n.ai_state <> s.mx LIMIT %s
     """),
    ("states_without_legacy",
     "有 states 但缺 new_client 兼容记录",
     """
     SELECT COUNT(*) AS c FROM (
       SELECT DISTINCT phone_number FROM customer_contact_states
     ) s LEFT JOIN new_client n ON n.phone_number = s.phone_number
     WHERE n.phone_number IS NULL
     """,
     """
     SELECT s.phone_number FROM (
       SELECT DISTINCT phone_number FROM customer_contact_states
     ) s LEFT JOIN new_client n ON n.phone_number = s.phone_number
     WHERE n.phone_number IS NULL LIMIT %s
     """),
    ("legacy_without_states",
     "只有 new_client、没有任何 states（历史客户）",
     """
     SELECT COUNT(*) AS c FROM new_client n
     LEFT JOIN (SELECT DISTINCT phone_number FROM customer_contact_states) s
       ON s.phone_number = n.phone_number
     WHERE s.phone_number IS NULL
     """,
     """
     SELECT n.phone_number FROM new_client n
     LEFT JOIN (SELECT DISTINCT phone_number FROM customer_contact_states) s
       ON s.phone_number = n.phone_number
     WHERE s.phone_number IS NULL LIMIT %s
     """),
    ("multi_owner",
     "同一客户存在多个负责人（customer_contacts）",
     """
     SELECT COUNT(*) AS c FROM (
       SELECT phone_number FROM customer_contacts
       WHERE recipient IS NOT NULL AND recipient <> ''
       GROUP BY phone_number HAVING COUNT(DISTINCT recipient) > 1
     ) t
     """,
     """
     SELECT phone_number, COUNT(DISTINCT recipient) AS n
     FROM customer_contacts
     WHERE recipient IS NOT NULL AND recipient <> ''
     GROUP BY phone_number HAVING COUNT(DISTINCT recipient) > 1 LIMIT %s
     """),
    ("customer_without_owner",
     "customers 主档没有负责人",
     "SELECT COUNT(*) AS c FROM customers WHERE recipient IS NULL OR TRIM(recipient) = ''",
     """
     SELECT id, phone_number FROM customers
     WHERE recipient IS NULL OR TRIM(recipient) = '' LIMIT %s
     """),
    ("customer_without_phone",
     "customers 主档号码为空",
     "SELECT COUNT(*) AS c FROM customers WHERE phone_number IS NULL OR TRIM(phone_number) = ''",
     """
     SELECT id FROM customers
     WHERE phone_number IS NULL OR TRIM(phone_number) = '' LIMIT %s
     """),
    ("duplicate_phone",
     "customers 同一 phone_number 多条记录",
     """
     SELECT COUNT(*) AS c FROM (
       SELECT phone_number FROM customers
       GROUP BY phone_number HAVING COUNT(*) > 1
     ) t
     """,
     """
     SELECT phone_number, COUNT(*) AS n FROM customers
     GROUP BY phone_number HAVING COUNT(*) > 1 LIMIT %s
     """),
    ("orphan_states",
     "states 指向不存在的 customers",
     """
     SELECT COUNT(*) AS c FROM (
       SELECT DISTINCT phone_number FROM customer_contact_states
     ) s LEFT JOIN customers c ON c.phone_number = s.phone_number
     WHERE c.id IS NULL
     """,
     """
     SELECT s.phone_number FROM (
       SELECT DISTINCT phone_number FROM customer_contact_states
     ) s LEFT JOIN customers c ON c.phone_number = s.phone_number
     WHERE c.id IS NULL LIMIT %s
     """),
    ("takeover_but_ai_on",
     "已人工接管但 ai_state=1（状态自相矛盾）",
     """
     SELECT COUNT(*) AS c FROM customer_contact_states
     WHERE takeover_by IS NOT NULL AND takeover_by <> '' AND ai_state = 1
     """,
     """
     SELECT phone_number, recipient, takeover_by, ai_state
     FROM customer_contact_states
     WHERE takeover_by IS NOT NULL AND takeover_by <> '' AND ai_state = 1 LIMIT %s
     """),
    ("takeover_partial",
     "接管字段不完整（只有 at 没有 by，或相反）",
     """
     SELECT COUNT(*) AS c FROM customer_contact_states
     WHERE (takeover_at IS NOT NULL AND (takeover_by IS NULL OR takeover_by = ''))
        OR (takeover_by IS NOT NULL AND takeover_by <> '' AND takeover_at IS NULL)
     """,
     """
     SELECT phone_number, recipient, takeover_by, takeover_at
     FROM customer_contact_states
     WHERE (takeover_at IS NOT NULL AND (takeover_by IS NULL OR takeover_by = ''))
        OR (takeover_by IS NOT NULL AND takeover_by <> '' AND takeover_at IS NULL)
     LIMIT %s
     """),
    ("orphan_contacts",
     "customer_contacts 指向不存在的 customers",
     """
     SELECT COUNT(*) AS c FROM (
       SELECT DISTINCT phone_number FROM customer_contacts
     ) t WHERE NOT EXISTS (
       SELECT 1 FROM customers c
       WHERE BINARY c.phone_number = BINARY t.phone_number
     )
     """,
     """
     SELECT t.phone_number FROM (
       SELECT DISTINCT phone_number FROM customer_contacts
     ) t WHERE NOT EXISTS (
       SELECT 1 FROM customers c
       WHERE BINARY c.phone_number = BINARY t.phone_number
     )
     LIMIT %s
     """),
    ("lid_identities",
     "使用 @lid 作为身份的客户（无法直接发送）",
     "SELECT COUNT(*) AS c FROM customers WHERE phone_number LIKE '%%@lid'",
     "SELECT id, phone_number FROM customers WHERE phone_number LIKE '%%@lid' LIMIT %s"),
    ("group_identities",
     "customers 里出现群 ID",
     "SELECT COUNT(*) AS c FROM customers WHERE phone_number LIKE '%%@g.us'",
     "SELECT id, phone_number FROM customers WHERE phone_number LIKE '%%@g.us' LIMIT %s"),
    ("first_contact_missing_customer",
     "有 first_contact 但没有 customers 记录",
     """
     SELECT COUNT(*) AS c FROM first_contact f
     LEFT JOIN customers c ON c.phone_number = f.phone_number
     WHERE c.id IS NULL
     """,
     """
     SELECT f.phone_number FROM first_contact f
     LEFT JOIN customers c ON c.phone_number = f.phone_number
     WHERE c.id IS NULL LIMIT %s
     """),
]


def _assert_readonly(sql: str) -> str:
    lowered = sql.lower()
    for kw in ("insert ", "update ", "delete ", "replace ", "alter ", "drop ",
               "truncate "):
        if kw in lowered:
            raise ValueError(f"只读巡检里出现写语句: {kw}")
    return sql


async def run_checks(only=None, limit=5) -> list[dict]:
    results = []
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            for key, desc, count_sql, sample_sql in CHECKS:
                if only and key not in only:
                    continue
                item = {"key": key, "description": desc, "count": None,
                        "samples": []}
                try:
                    await cur.execute(_assert_readonly(count_sql))
                    row = await cur.fetchone() or {}
                    item["count"] = int(row.get("c") or 0)
                    if item["count"] and sample_sql and limit > 0:
                        await cur.execute(_assert_readonly(sample_sql), (limit,))
                        item["samples"] = [dict(r) for r in (await cur.fetchall() or [])]
                except Exception as e:
                    item["error"] = f"{type(e).__name__}: {e}"
                results.append(item)
    return results


def render_text(results: list[dict]) -> str:
    lines = ["AI 状态 / 客户归属 只读一致性巡检", "=" * 40]
    bad = 0
    for r in results:
        if r.get("error"):
            lines.append(f"[ERR] {r['key']}: {r['description']} → {r['error']}")
            bad += 1
            continue
        flag = "OK " if r["count"] == 0 else "WARN"
        if r["count"]:
            bad += 1
        lines.append(f"[{flag}] {r['key']}: {r['description']} = {r['count']}")
        for s in r["samples"]:
            lines.append(f"        sample: {s}")
    lines.append("=" * 40)
    lines.append(f"检查项 {len(results)}，非零 {bad}（只读，未修改任何数据）")
    return "\n".join(lines)


async def _ensure_pool():
    """独立进程里没有 FastAPI lifespan，这里手动建一个只读用途的连接池。"""
    from common_func import client_data as cd
    if getattr(cd, "db_pool", None) is not None:
        return False
    import aiomysql
    cd.db_pool = await aiomysql.create_pool(
        host=os.environ["WHATSAPP_DB_HOST"],
        port=int(os.environ.get("WHATSAPP_DB_PORT", "3306")),
        db=os.environ["WHATSAPP_DB_NAME"],
        user=os.environ["WHATSAPP_DB_USER"],
        password=os.environ["WHATSAPP_DB_PASSWORD"],
        charset="utf8mb4", minsize=1, maxsize=3, autocommit=True)
    return True


async def main_async(args) -> int:
    only = set(args.only.split(",")) if args.only else None
    created = await _ensure_pool()
    try:
        results = await run_checks(only=only, limit=args.limit)
    finally:
        if created:
            from common_func import client_data as cd
            cd.db_pool.close()
            await cd.db_pool.wait_closed()
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    else:
        print(render_text(results))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="只读一致性巡检")
    p.add_argument("--json", action="store_true")
    p.add_argument("--only", default="", help="逗号分隔的检查 key")
    p.add_argument("--limit", type=int, default=5)
    return asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
