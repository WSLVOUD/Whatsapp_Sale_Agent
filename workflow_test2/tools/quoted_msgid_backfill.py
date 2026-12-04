"""Backfill chat_history_archive.quoted_msgid from durable raw payloads.

UltraMsg puts the quoted message id in raw_payload.data.quotedMsg.id. n8n
currently stores quoted_text but not the id; this makes quote jumps exact.
Read-only for sends; only updates the new nullable quoted_msgid column.
"""
from __future__ import annotations

import json
import os

import pymysql
from dotenv import load_dotenv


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


def quote_id(raw: str) -> str:
    try:
        d = json.loads(raw or "{}")
    except Exception:
        return ""
    for obj in (d.get("data") or {}, d):
        q = obj.get("quotedMsg") or {}
        if isinstance(q, dict) and q.get("id"):
            return str(q["id"])
    return ""


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT a.id, a.msgid, m.raw_payload
        FROM chat_history_archive a
        JOIN inbox_messages m
          ON m.provider_msg_id COLLATE utf8mb4_unicode_ci =
             a.msgid COLLATE utf8mb4_unicode_ci
        WHERE a.quoted_msgid IS NULL
          AND a.msgid IS NOT NULL AND a.msgid<>''
          AND a.message_time > NOW() - INTERVAL 30 DAY
        ORDER BY a.id DESC
        LIMIT 2000
        """
    )
    rows = cur.fetchall()
    updated = 0
    for r in rows:
        qid = quote_id(r.get("raw_payload") or "")
        if not qid:
            continue
        cur.execute(
            "UPDATE chat_history_archive SET quoted_msgid=%s "
            "WHERE id=%s AND (quoted_msgid IS NULL OR quoted_msgid='')",
            (qid[:191], r["id"]),
        )
        updated += cur.rowcount
    print(f"scanned={len(rows)} updated={updated}")
    conn.close()


if __name__ == "__main__":
    main()
