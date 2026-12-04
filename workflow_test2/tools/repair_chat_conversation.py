"""修复一个会话的聊天记录：

1. 从 UltraMsg 拉最近消息，把「本地库里没有」的补进 chat_history_archive / conversations
   （webhook 丢失、6001 写入失败时，消息只在前端缓存里，刷新就没了）。
2. 把引用字段里的 true_xxx / false_xxx / "[文件]（链接）" 还原成
   "[图片] http://..." / 文件名 / 原文，CRM 才能显示引用图片的缩略图。

默认只预览（dry-run），加 --apply 才写库。

用法：
    python tools/repair_chat_conversation.py \
        --phone 8619926823167@c.us --recipient elian.zhu \
        --instance instance165793 --token <从环境变量 ULTRAMSG_TOKEN_ELIAN 读取>

环境变量（或 --host/--port/... 参数）：
    WORKFLOW_DB_HOST / WORKFLOW_DB_PORT / WORKFLOW_DB_NAME /
    WORKFLOW_DB_USER / WORKFLOW_DB_PASSWORD
"""
import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone, timedelta

import requests


BUSINESS_TZ = timezone(timedelta(hours=8))
DISPLAY = {
    "elian.zhu": "Elian", "ethan.dai": "Ethan", "flori.fan": "Flori",
    "johnny": "Johnny", "sam": "Sam",
}


def _fetch(instance, token, phone, limit):
    # 有些 Windows 环境配了系统代理，访问 UltraMsg 会握手超时；这里强制直连
    s = requests.Session()
    s.trust_env = False
    r = s.get(
        f"https://api.ultramsg.com/{instance}/chats/messages",
        params={"token": token, "chatId": phone, "limit": limit},
        timeout=(10, 60),
    )
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else []


async def _main(args):
    # 让 dbmysql.caozuo 连到目标库（已有环境变量优先）
    os.environ.setdefault("WORKFLOW_DB_HOST", args.host)
    os.environ.setdefault("WORKFLOW_DB_PORT", str(args.port))
    os.environ.setdefault("WORKFLOW_DB_NAME", args.db)
    os.environ.setdefault("WORKFLOW_DB_USER", args.user)
    os.environ.setdefault("WORKFLOW_DB_PASSWORD", args.password)

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from dbmysql.caozuo import init_db_pool, get_db_connection  # noqa: E402
    from dbmysql.unit_of_work import borrowed  # noqa: E402
    from api.quote_fix import _quoted_ref  # noqa: E402

    await init_db_pool()

    msgs = _fetch(args.instance, args.token, args.phone, args.limit)
    msgs.sort(key=lambda m: int(m.get("timestamp") or 0))
    print(f"UltraMsg 拉到 {len(msgs)} 条消息")

    phone, recipient = args.phone, args.recipient
    display = DISPLAY.get(recipient, recipient)
    inserted = 0
    quote_fixed = 0

    async with get_db_connection() as conn, borrowed(conn) as uow:
        async with uow.cursor() as cur:
            tail_after = None
            if args.tail_only:
                await cur.execute(
                    "SELECT MAX(message_time) FROM chat_history_archive "
                    "WHERE phone_number=%s AND recipient=%s", (phone, recipient))
                row = await cur.fetchone()
                tail_after = row[0] if row else None
                if tail_after:
                    print(f"只补 {tail_after} 之后的新消息（--tail-only）")

            for m in msgs:
                mid = str(m.get("id") or "").strip()
                if not mid:
                    continue
                ts = int(m.get("timestamp") or 0)
                if ts <= 0:
                    continue
                t = datetime.fromtimestamp(ts, BUSINESS_TZ).replace(tzinfo=None)
                if tail_after and t <= tail_after:
                    continue
                body = str(m.get("body") or "").strip()
                mtype = str(m.get("type") or "chat").lower()
                if not body:
                    # /chats/messages 不返回媒体 URL，只能记一条类型占位
                    if mtype == "chat":
                        continue
                    body = f"[{mtype}]"
                from_me = bool(m.get("fromMe"))
                role = display if from_me else "user"
                conv_role = "ai" if from_me else "user"

                q = m.get("quotedMsg") or {}
                qid = str(q.get("id") or "") if isinstance(q, dict) else ""
                q_sender, q_text = ("", "")
                if qid:
                    q_sender, q_text = await _quoted_ref(
                        cur, qid, phone, recipient, qtype=str(q.get("type") or ""),
                        quote_time=t)

                # 已存在（按 msgid）→ 只补引用，不重复插入
                await cur.execute(
                    "SELECT id, quoted_text FROM chat_history_archive "
                    "WHERE msgid=%s AND recipient=%s LIMIT 1", (mid, recipient))
                existed = await cur.fetchone()
                if existed:
                    if q_text and q_text != str(existed[1] or ""):
                        print(f"  修引用 {mid[:36]} → {q_text[:70]}")
                        if args.apply:
                            await cur.execute(
                                "UPDATE chat_history_archive SET quoted_sender=%s, quoted_text=%s "
                                "WHERE id=%s", (q_sender, q_text, existed[0]))
                            await cur.execute(
                                "UPDATE conversations SET quoted_sender=%s, quoted_text=%s "
                                "WHERE phone_number=%s AND recipient=%s "
                                "AND chat LIKE CONCAT('%%', %s, '%%') "
                                "AND time BETWEEN %s - INTERVAL 5 SECOND AND %s + INTERVAL 5 SECOND",
                                (q_sender, q_text, phone, recipient, str(body)[:80], t, t))
                        quote_fixed += 1
                    continue

                print(f"  + 补消息 {t} {role}: {str(body)[:60]}"
                      + (f"  [引用 {q_text[:40]}]" if q_text else ""))
                if args.apply:
                    await cur.execute(
                        "INSERT INTO chat_history_archive "
                        "(msgid, conversation_id, phone_number, recipient, chat, role, "
                        " message_time, sender_name, filename, quoted_sender, quoted_text) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (mid, f"{phone}+{recipient}", phone, recipient, body, role, t,
                         None, None, q_sender or None, q_text or None))
                    conv_chat = body if body.lower().startswith(("user:", "ai:")) else f"{conv_role}: {body}"
                    await cur.execute(
                        "SELECT id FROM conversations WHERE phone_number=%s AND recipient=%s "
                        "AND role=%s AND chat=%s AND time=%s LIMIT 1",
                        (phone, recipient, conv_role, conv_chat, t))
                    if not await cur.fetchone():
                        await cur.execute(
                            "INSERT INTO conversations "
                            "(phone_number, chat, time, role, recipient, sender_name, filename, "
                            " quoted_sender, quoted_text) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            (phone, conv_chat, t, conv_role, recipient, None, None,
                             q_sender or None, q_text or None))
                inserted += 1

            # 修复历史引用（raw id / 占位符），最多 300 条
            await cur.execute(
                "SELECT id, msgid, message_time, quoted_text, chat FROM chat_history_archive "
                "WHERE phone_number=%s AND recipient=%s AND role='user' AND ("
                " quoted_text IS NULL OR quoted_text=''"
                " OR quoted_text LIKE 'true\\_%%' OR quoted_text LIKE 'false\\_%%'"
                " OR quoted_text IN ('[文件]（链接）','[文件]','[图片]','[视频]','[语音]')"
                ") ORDER BY id DESC LIMIT 300", (phone, recipient))
            for db_id, msgid, quote_time, cur_q, body in (await cur.fetchall() or []):
                cur_q = str(cur_q or "").strip()
                qm = next((x for x in msgs if str(x.get("id") or "") == str(msgid or "")), None)
                q = (qm or {}).get("quotedMsg") or {}
                qid = str(q.get("id") or "") if isinstance(q, dict) else ""
                qid = qid or cur_q
                if not qid:
                    continue
                q_sender, q_text = await _quoted_ref(
                    cur, qid, phone, recipient,
                    qtype=str(q.get("type") or ""), quote_time=quote_time)
                if not q_text or q_text == cur_q:
                    continue
                print(f"  修引用 {db_id} → {q_text[:70]}")
                if args.apply:
                    await cur.execute(
                        "UPDATE chat_history_archive SET quoted_sender=%s, quoted_text=%s "
                        "WHERE id=%s", (q_sender, q_text, db_id))
                    await cur.execute(
                        "UPDATE conversations SET quoted_sender=%s, quoted_text=%s "
                        "WHERE phone_number=%s AND recipient=%s "
                        "AND chat LIKE CONCAT('%%', %s, '%%') "
                        "AND time BETWEEN %s - INTERVAL 5 SECOND AND %s + INTERVAL 5 SECOND",
                        (q_sender, q_text, phone, recipient, str(body or '')[:80],
                         quote_time, quote_time))
                quote_fixed += 1

        if args.apply:
            await uow.commit()
            print("已写库")
        else:
            print("dry-run：没有写库（加 --apply 执行）")

    print(f"总结：新消息 {inserted} 条，引用修复 {quote_fixed} 条")
    try:
        from dbmysql.caozuo import close_db_pool
        await close_db_pool()
    except Exception:
        pass


def cli():
    p = argparse.ArgumentParser()
    p.add_argument("--phone", required=True)
    p.add_argument("--recipient", required=True)
    p.add_argument("--instance", required=True)
    p.add_argument("--token", required=True)
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--host", default=os.getenv("WORKFLOW_DB_HOST", ""))
    p.add_argument("--port", type=int, default=int(os.getenv("WORKFLOW_DB_PORT", "5455")))
    p.add_argument("--db", default=os.getenv("WORKFLOW_DB_NAME", "rag_flow"))
    p.add_argument("--user", default=os.getenv("WORKFLOW_DB_USER", "root"))
    p.add_argument("--password", default=os.getenv("WORKFLOW_DB_PASSWORD", ""))
    p.add_argument("--tail-only", action="store_true",
                   help="只补本地最后一条之后的新消息，不拉回更早的历史")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    asyncio.run(_main(args))


if __name__ == "__main__":
    cli()
