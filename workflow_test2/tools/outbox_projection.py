"""Project accepted Outbox sends into legacy chat tables.

The sender still writes archive immediately. This is the safety net for the
case where the provider accepted the message but the archive write failed:
after a delay (so provider echo has time to arrive), create the missing
archive/conversations row from the Outbox record.

Read-only for Outbox; never sends messages.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta

import pymysql
from dotenv import load_dotenv


APPLY = "--apply" in sys.argv
DELAY_MINUTES = int(os.getenv("OUTBOX_PROJECTION_DELAY_MINUTES", "10"))
MAX_ROWS = int(os.getenv("OUTBOX_PROJECTION_MAX_ROWS", "200"))
LOOKBACK_HOURS = int(os.getenv("OUTBOX_PROJECTION_LOOKBACK_HOURS", "168"))

DB = dict(
    host=os.environ["WORKFLOW_DB_HOST"],
    port=int(os.environ["WORKFLOW_DB_PORT"]),
    user=os.environ["WORKFLOW_DB_USER"],
    password=os.environ["WORKFLOW_DB_PASSWORD"],
    database=os.environ["WORKFLOW_DB_NAME"],
    charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
    autocommit=True,
)


def payload_text(row):
    try:
        p = json.loads(row.get("payload") or "{}")
    except Exception:
        return "", ""
    mt = row.get("message_type")
    if mt == "text":
        return str(p.get("text") or "").strip(), ""
    if mt == "image":
        return str(p.get("image") or "").strip(), str(p.get("filename") or "").strip()
    if mt == "document":
        return str(p.get("document") or "").strip(), str(p.get("filename") or "").strip()
    if mt == "video":
        return str(p.get("video") or "").strip(), str(p.get("filename") or "").strip()
    return "", ""


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, chat_id, recipient, message_type, provider_msg_id, payload, created_at
        FROM outbox_messages
        WHERE status='accepted'
          AND provider_msg_id IS NOT NULL AND provider_msg_id<>''
          AND recipient IS NOT NULL AND recipient<>''
          AND created_at < NOW() - INTERVAL %s MINUTE
          AND created_at > NOW() - INTERVAL %s HOUR
        ORDER BY id ASC LIMIT %s
        """,
        (DELAY_MINUTES, LOOKBACK_HOURS, MAX_ROWS),
    )
    rows = cur.fetchall()
    print(f"outbox projection candidates={len(rows)} apply={APPLY}")
    projected = skipped = 0
    for row in rows:
        chat, filename = payload_text(row)
        if not chat:
            skipped += 1
            continue
        created = row["created_at"]
        start = created - timedelta(minutes=10)
        end = created + timedelta(minutes=10)
        cur.execute(
            """
            SELECT id FROM chat_history_archive
            WHERE msgid=%s
               OR (phone_number=%s AND recipient=%s AND chat=%s
                   AND message_time BETWEEN %s AND %s)
               OR (%s<>'' AND filename=%s AND phone_number=%s AND recipient=%s
                   AND message_time BETWEEN %s AND %s)
            LIMIT 1
            """,
            (row["provider_msg_id"], row["chat_id"], row["recipient"], chat,
             start, end, filename, filename, row["chat_id"], row["recipient"],
             start, end),
        )
        existing = cur.fetchone()
        if existing:
            skipped += 1
            continue
        if not APPLY:
            print("would project", row["id"], row["chat_id"], row["recipient"], chat[:80])
            projected += 1
            continue
        conv_id = f"{row['chat_id']}+{row['recipient']}"
        cur.execute(
            "INSERT INTO chat_history_archive "
            "(conversation_id, phone_number, recipient, chat, role, message_time, msgid, filename) "
            "VALUES (%s,%s,%s,%s,'ai',%s,%s,%s)",
            (conv_id, row["chat_id"], row["recipient"], chat, created,
             row["provider_msg_id"], filename or None),
        )
        cur.execute(
            "SELECT id FROM conversations WHERE phone_number=%s AND recipient=%s "
            "AND chat=%s AND time BETWEEN %s AND %s LIMIT 1",
            (row["chat_id"], row["recipient"], chat, start, end),
        )
        if not cur.fetchone():
            cur.execute(
                "INSERT INTO conversations (phone_number, chat, time, role, filename, recipient) "
                "VALUES (%s,%s,%s,'ai',%s,%s)",
                (row["chat_id"], chat, created, filename or None, row["recipient"]),
            )
        projected += 1
        print("projected", row["id"], row["chat_id"], row["recipient"], chat[:80])
    conn.close()
    print(f"projected={projected} skipped={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
