"""Reconcile Outbox rows stuck in unknown by reading UltraMsg history.

This never sends a message. If UltraMsg eventually exposes the sent message,
fill provider_msg_id/status automatically; otherwise it remains unknown.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pymysql
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CST = timezone(timedelta(hours=8))
DB = dict(
    host=os.environ["WORKFLOW_DB_HOST"], port=int(os.environ["WORKFLOW_DB_PORT"]),
    user=os.environ["WORKFLOW_DB_USER"], password=os.environ["WORKFLOW_DB_PASSWORD"],
    database=os.environ["WORKFLOW_DB_NAME"], charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor, autocommit=True,
)


def account_for(recipient: str):
    from wa_send import WHATSAPP_ACCOUNTS
    a = WHATSAPP_ACCOUNTS.get(recipient) or {}
    return a.get("instance_id", ""), a.get("token", "")


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    cur.execute("""
        SELECT id, chat_id, recipient, message_type, payload, created_at
        FROM outbox_messages
        WHERE status='unknown' AND created_at > NOW() - INTERVAL 7 DAY
        ORDER BY id DESC LIMIT 100
    """)
    rows = cur.fetchall()
    fixed = 0
    for r in rows:
        inst, token = account_for(r["recipient"])
        if not inst or not token or not r["chat_id"]:
            continue
        try:
            p = json.loads(r.get("payload") or "{}")
            resp = requests.get(
                f"https://api.ultramsg.com/{inst}/chats/messages",
                params={"token": token, "chatId": r["chat_id"], "limit": 200},
                timeout=30)
            if resp.status_code != 200:
                continue
            msgs = resp.json()
            msgs = msgs if isinstance(msgs, list) else msgs.get("messages", [])
            created = r["created_at"]
            if created.tzinfo is None:
                created = created.replace(tzinfo=CST)
            ts = int(created.timestamp())
            hit = None
            for m in msgs:
                if not m.get("fromMe"):
                    continue
                mt = int(m.get("timestamp") or 0)
                if abs(mt - ts) > 600:
                    continue
                if r["message_type"] == "text":
                    want = str(p.get("text") or "").strip()
                    if want and str(m.get("body") or "").strip() == want:
                        hit = m
                        break
                else:
                    want = str(p.get(r["message_type"]) or "").strip()
                    body = str(m.get("body") or "").strip()
                    if want and body and (body == want or want in body or body in want):
                        hit = m
                        break
            if hit and str(hit.get("id") or "").strip():
                cur.execute(
                    "UPDATE outbox_messages SET status='accepted', provider_msg_id=%s, "
                    "last_error='reconciled from UltraMsg history' WHERE id=%s",
                    (str(hit["id"])[:191], r["id"]))
                print("reconciled", r["id"], hit["id"])
                fixed += 1
        except Exception as e:
            print("reconcile error", r["id"], type(e).__name__, e)
    print(f"unknown={len(rows)} fixed={fixed}")
    conn.close()


if __name__ == "__main__":
    main()
