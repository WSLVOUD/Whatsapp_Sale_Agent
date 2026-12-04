"""
历史群消息发送者回填

背景：
    群消息的 webhook 里带 author（发言人号码），但之前的存储节点没有保存它，
    所以历史群消息的 sender_name 全是空的，CRM 里分不清谁在说话。
    这个脚本用 UltraMsg 的 /chats/messages 把每条消息的 author 拉回来，
    再查一次联系人名字，写回 chat_history_archive.sender_name。

用法：
    # 先看会补多少（不动数据库）
    python backfill_group_senders.py --dry-run

    # 真正写入
    python backfill_group_senders.py

    # 只处理某个群
    python backfill_group_senders.py --group 120363427607724866@g.us

    # 每个群最多拉多少条（默认 500）
    python backfill_group_senders.py --limit 200
"""

import argparse
import asyncio
import os
import sys

import aiohttp
import aiomysql

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common_func.client_data import init_db_pool, close_db_pool, get_db_connection
from common_func.group_member import resolve_group_member, _accounts

ULTRAMSG_API = "https://api.ultramsg.com"


async def _fetch_messages(session, inst: str, token: str, chat_id: str, limit: int):
    url = f"{ULTRAMSG_API}/{inst}/chats/messages"
    try:
        async with session.get(url, params={"token": token, "chatId": chat_id, "limit": limit},
                               timeout=aiohttp.ClientTimeout(total=40)) as r:
            if r.status != 200:
                return []
            data = await r.json()
            return data if isinstance(data, list) else []
    except Exception as e:
        print(f"   ! 拉取 {chat_id} 失败: {type(e).__name__} {str(e)[:60]}")
        return []


def _account_for(recipient: str):
    accounts = _accounts()
    if recipient in accounts:
        return accounts[recipient]
    short = (recipient or "").split(".")[0]
    for k, v in accounts.items():
        if k.split(".")[0] == short:
            return v
    return None


async def backfill(group_filter: str, limit: int, dry_run: bool):
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            if group_filter:
                await cur.execute(
                    "SELECT DISTINCT phone_number, recipient FROM chat_history_archive "
                    "WHERE phone_number=%s", (group_filter,))
            else:
                await cur.execute(
                    "SELECT phone_number, recipient, COUNT(*) n FROM chat_history_archive "
                    "WHERE phone_number LIKE '%%@g.us' "
                    "AND (sender_name IS NULL OR TRIM(sender_name)='') "
                    "GROUP BY phone_number, recipient ORDER BY n DESC")
            groups = await cur.fetchall()

    print(f"待处理群会话 {len(groups)} 个\n")
    total_updated = 0
    total_scanned = 0

    async with aiohttp.ClientSession() as session:
        for g in groups:
            chat_id = g["phone_number"]
            recipient = g.get("recipient") or ""
            acc = _account_for(recipient)
            if not acc:
                print(f"  - {chat_id} 找不到业务号（recipient={recipient}），跳过")
                continue
            inst, token = acc

            msgs = await _fetch_messages(session, inst, token, chat_id, limit)
            if not msgs:
                print(f"  - {chat_id} 没拉到消息，跳过")
                continue

            # msgid -> author
            author_map = {}
            for m in msgs:
                mid = str(m.get("id") or "")
                author = str(m.get("author") or "")
                if mid and author:
                    author_map[mid] = author

            if not author_map:
                print(f"  - {chat_id} 返回里没有 author 字段，跳过")
                continue

            # 老消息常常没有 msgid（早期没存），再用「正文 + 时间」兜底匹配
            text_map = []
            for m in msgs:
                body = (m.get("body") or "").strip()
                media = (m.get("media") or "").strip()
                author = str(m.get("author") or "")
                ts = int(m.get("timestamp") or 0)
                if not author or not ts:
                    continue
                text_map.append((body or media, __import__("datetime").datetime.fromtimestamp(ts), author))

            async with get_db_connection() as conn:
                async with conn.cursor(aiomysql.DictCursor) as cur:
                    await cur.execute(
                        "SELECT id, msgid, chat, message_time FROM chat_history_archive "
                        "WHERE phone_number=%s AND (sender_name IS NULL OR TRIM(sender_name)='')",
                        (chat_id,))
                    rows = await cur.fetchall()
                    total_scanned += len(rows)

                    updated = 0
                    for r in rows:
                        author = author_map.get(str(r["msgid"])) if r["msgid"] else None

                        if not author and text_map:
                            body = str(r["chat"] or "").strip()
                            body = body.split("\n")[0][:120]
                            mt = r["message_time"]
                            if body and mt:
                                best, best_gap = None, 999999
                                for t_body, t_time, t_author in text_map:
                                    tb = t_body.split("\n")[0][:120]
                                    if tb != body:
                                        continue
                                    gap = abs((t_time - mt).total_seconds())
                                    if gap < 300 and gap < best_gap:
                                        best, best_gap = t_author, gap
                                author = best

                        if not author:
                            continue
                        display = await resolve_group_member(author, recipient)
                        if not display:
                            continue
                        if dry_run:
                            updated += 1
                            if updated <= 2:
                                print(f"     [dry] A{r['id']} -> {display}")
                            continue
                        await cur.execute(
                            "UPDATE chat_history_archive SET sender_name=%s WHERE id=%s",
                            (display, r["id"]))
                        updated += 1
                    if not dry_run and updated:
                        await conn.commit()
                    total_updated += updated
                    print(f"  ✅ {chat_id}：拉到 {len(author_map)} 条 author，更新 {updated} 条")

    print(f"\n共扫描 {total_scanned} 条空发送者记录，{'待更新' if dry_run else '已更新'} {total_updated} 条")


def main():
    ap = argparse.ArgumentParser(description="历史群消息发送者回填")
    ap.add_argument("--group", help="只处理这个群 ID")
    ap.add_argument("--limit", type=int, default=500, help="每个群最多拉多少条消息")
    ap.add_argument("--dry-run", action="store_true", help="只看结果，不写库")
    args = ap.parse_args()

    async def runner():
        await init_db_pool()
        try:
            await backfill(args.group, args.limit, args.dry_run)
        finally:
            await close_db_pool()

    asyncio.run(runner())


if __name__ == "__main__":
    main()
