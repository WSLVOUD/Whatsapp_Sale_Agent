"""Read-only provider delivery/read status reconciliation for Outbox rows."""
from __future__ import annotations

import os
import sys

import pymysql
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DB = dict(
    host=os.environ["WORKFLOW_DB_HOST"], port=int(os.environ["WORKFLOW_DB_PORT"]),
    user=os.environ["WORKFLOW_DB_USER"], password=os.environ["WORKFLOW_DB_PASSWORD"],
    database=os.environ["WORKFLOW_DB_NAME"], charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor, autocommit=True,
)


def main():
    from wa_send import WHATSAPP_ACCOUNTS
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    cur.execute("""
        SELECT id, chat_id, recipient, provider_msg_id, status
        FROM outbox_messages
        WHERE status IN ('accepted','delivered')
          AND provider_msg_id IS NOT NULL AND provider_msg_id<>''
          AND created_at > NOW() - INTERVAL 7 DAY
        ORDER BY id DESC LIMIT 200
    """)
    rows = cur.fetchall()
    changed = 0
    for r in rows:
        acc = WHATSAPP_ACCOUNTS.get(r["recipient"]) or {}
        inst, token = acc.get("instance_id", ""), acc.get("token", "")
        if not inst or not token or not r["chat_id"]:
            continue
        try:
            resp = requests.get(
                f"https://api.ultramsg.com/{inst}/chats/messages",
                params={"token": token, "chatId": r["chat_id"], "limit": 200},
                timeout=30)
            if resp.status_code != 200:
                continue
            msgs = resp.json()
            msgs = msgs if isinstance(msgs, list) else msgs.get("messages", [])
            hit = next((m for m in msgs if str(m.get("id") or "") == str(r["provider_msg_id"])), None)
            if not hit:
                continue
            ack = str(hit.get("ack") or "").lower()
            new_status = None
            if ack in ("read", "played"):
                new_status = "read"
            elif ack in ("delivered", "device"):
                new_status = "delivered"
            elif ack in ("failed", "error"):
                new_status = "failed"
            if new_status and new_status != r["status"]:
                # never downgrade read -> delivered
                if r["status"] == "read" and new_status == "delivered":
                    continue
                cur.execute("UPDATE outbox_messages SET status=%s WHERE id=%s",
                            (new_status, r["id"]))
                changed += 1
        except Exception as e:
            print("status reconcile error", r["id"], type(e).__name__, e)
    print(f"checked={len(rows)} changed={changed}")
    conn.close()


if __name__ == "__main__":
    main()
