"""
把 chat_history_archive 里「有、但 conversations 里没有」的消息补进 conversations。

为什么需要：AI 的上下文（n8n「获取历史」）读的是 conversations 表；
以前只有 AI 处理的那一轮才会写进去，AI 暂停期间的消息只落在 archive，
恢复 AI 后会"失忆"（例如重复问客户已经发过的邮箱）。

用法（默认只统计不写）：
    python tools/backfill_conversations.py
    python tools/backfill_conversations.py --days 30
    python tools/backfill_conversations.py --phone 971554903123@c.us --apply
    python tools/backfill_conversations.py --days 30 --include-groups --apply

去重规则与线上写入一致：同手机号 + 业务账号 + 同角色 + 正文相同就跳过。
"""
import argparse
import asyncio
import os
import sys
from datetime import datetime, timedelta

import aiomysql
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.unit_of_work import borrowed  # noqa: E402

FIND_SQL = """
SELECT a.id, a.phone_number, a.recipient, a.chat, a.role, a.message_time,
       a.sender_name, a.filename, a.quoted_sender, a.quoted_text
FROM chat_history_archive a
WHERE a.message_time >= %s
  AND a.recipient IS NOT NULL
  AND a.recipient <> ''
  {phone_filter}
  {recipient_filter}
  {group_filter}
  AND NOT EXISTS (
        SELECT 1 FROM conversations c
        WHERE c.phone_number = a.phone_number
          AND c.recipient = a.recipient
          AND c.role = IF(a.role = 'user', 'user', 'ai')
          -- 同一条消息只要「正文相同」就算已经有了（n8n 写 AI 回合时时间可能差几十秒，
          -- 只用时间判断会把 AI 的回复重复补一遍）
          AND (c.chat = a.chat
               OR c.chat = CONCAT(IF(a.role = 'user', 'user', 'ai'), ': ', a.chat))
          AND c.time BETWEEN a.message_time - INTERVAL 10 MINUTE
                         AND a.message_time + INTERVAL 10 MINUTE
  )
ORDER BY a.id
"""

# 分批提交：避免一个几万行的大事务长时间锁表，影响线上写入。
# Phase 34.9：每一批是一个 UnitOfWork（`write_batches`）。
BATCH_SIZE = 300


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30, help="只处理最近 N 天（默认 30）")
    ap.add_argument("--phone", default="", help="只处理某个号码，例如 971554903123@c.us")
    ap.add_argument("--recipient", default="", help="只处理某个业务员名下的客户，例如 sam")
    ap.add_argument("--include-groups", action="store_true", help="连群聊/新闻号一起补（默认只补单聊）")
    ap.add_argument("--apply", action="store_true", help="真的写库（不加就是 dry-run）")
    args = ap.parse_args()

    since = datetime.now() - timedelta(days=args.days)
    phone_filter = "AND a.phone_number = %s" if args.phone else ""
    recipient_filter = "AND a.recipient = %s" if args.recipient else ""
    group_filter = "" if args.include_groups else "AND a.phone_number LIKE '%%@c.us'"
    sql = FIND_SQL.format(phone_filter=phone_filter, recipient_filter=recipient_filter,
                          group_filter=group_filter)
    params = [since]
    if args.phone:
        params.append(args.phone)
    if args.recipient:
        params.append(args.recipient)
    params = tuple(params)

    conn = await aiomysql.connect(
        host=os.getenv("WORKFLOW_DB_HOST"), port=int(os.getenv("WORKFLOW_DB_PORT")),
        db=os.getenv("WORKFLOW_DB_NAME"), user=os.getenv("WORKFLOW_DB_USER"),
        password=os.getenv("WORKFLOW_DB_PASSWORD"), charset="utf8mb4")

    async with conn.cursor(aiomysql.DictCursor) as cur:
        await cur.execute(sql, params)
        rows = await cur.fetchall()

    phones = {r["phone_number"] for r in rows}
    print(f"范围：最近 {args.days} 天"
          + (f"，仅 {args.phone}" if args.phone else "，仅单聊" if not args.include_groups else "")
          + f"；需要补 {len(rows)} 行，涉及 {len(phones)} 个会话")
    print(f"模式：{'【真写】' if args.apply else '【dry-run，不写】'}")

    for r in rows[:10]:
        print(f"   {r['id']:6} {r['phone_number']:24} {r['role']:8} {r['message_time']} | {str(r['chat'])[:50]!r}")
    if len(rows) > 10:
        print(f"   … 其余 {len(rows) - 10} 行略")

    if not args.apply or not rows:
        conn.close()
        print("\n未写入。确认后加 --apply 再跑。")
        return

    written = await write_batches(conn, rows, BATCH_SIZE)
    conn.close()
    print(f"\n✅ 已补写 {written} 行")


async def write_batches(conn, rows, batch_size: int = 300) -> int:
    """按批写入 conversations：**一批 = 一个 UnitOfWork**。

    保留原来的增量提交语义（避免一个几万行的大事务长时间锁表），
    只是把 commit/rollback 交给 UoW，异常时该批整体回滚。
    """
    written = 0
    for start in range(0, len(rows), batch_size):
        chunk = rows[start:start + batch_size]
        async with borrowed(conn) as uow:
            async with uow.cursor() as cur:
                for r in chunk:
                    raw = (r["chat"] or "").strip()
                    if not raw:
                        continue
                    role_conv = "user" if (r["role"] or "") == "user" else "ai"
                    chat = raw if raw.lower().startswith(("user:", "ai:", "assistant:")) else f"{role_conv}: {raw}"
                    await cur.execute(
                        "INSERT INTO conversations "
                        "(phone_number, chat, time, role, recipient, sender_name, filename, "
                        "quoted_sender, quoted_text) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (r["phone_number"], chat, r["message_time"], role_conv, r["recipient"],
                         r["sender_name"], r["filename"], r["quoted_sender"], r["quoted_text"]))
                    written += 1
            await uow.commit()
        print(f"   已写入 {written}/{len(rows)} …", flush=True)
    return written


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
