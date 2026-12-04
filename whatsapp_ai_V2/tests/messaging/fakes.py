"""In-memory fakes for the 6001 messaging reliability tests.

No MySQL, Redis, HTTP or Provider connection is ever created.  The fake
implements exactly the SQL shapes used by the tested call chain:

    webhook -> claim_msg/msg_seen -> durable_event/inbox_* -> projection
            -> save_to_mysql_async -> chat_history_archive/conversations
            -> frontend read (messages_since / chat_history)
            -> provider_ack_v2 -> outbox_messages

Failure injection:
    db.fail_conn = True               -> get_db_connection() raises
    db.fail_sql("INSERT INTO ...")    -> next matching execute() raises
    db.commit_mode = "fail"|"lost"    -> commit raises (lost = server applied)

Connections emulate transaction rollback on exit for uncommitted writes,
which matches common_func.client_data.get_db_connection (always rollback).
"""
from __future__ import annotations

import asyncio
import copy
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from unittest.mock import patch

from common_func import client_data, durable_worker, legacy_projection, receipt_dedupe
from api import dbchat, durable, provider_ack_v2


def now():
    return datetime.now()


def to_dt(value):
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return value


class FakeDB:
    def __init__(self):
        self.msg_seen = {}
        self.inbox_events = {}
        self.inbox_messages = {}
        self.archive = []
        self.conversations = []
        self.customers = []
        self.customer_contacts = set()
        self.outbox = {}
        self.receipts = {}
        self._seq = 0
        self.fail_conn = False
        self.commit_mode = "ok"
        self._fail_rules = []
        self.sql_log = []
        self.lock = asyncio.Lock()
        self.archive_unique_enabled = False

    # -------- test helpers --------
    def next_id(self):
        self._seq += 1
        return self._seq

    def fail_sql(self, needle, times=1, exc=None):
        self._fail_rules.append([needle, times, exc or RuntimeError("injected sql failure")])

    def clear_failures(self):
        self._fail_rules.clear()

    def table(self, name):
        return getattr(self, name)

    def set_table(self, name, value):
        setattr(self, name, value)

    def _check_failure(self, sql):
        for rule in self._fail_rules:
            needle, remaining, exc = rule
            if remaining != 0 and needle in sql:
                if remaining > 0:
                    rule[1] = remaining - 1
                raise exc


class FakeRequest:
    def __init__(self, payload):
        self._payload = payload

    async def json(self):
        return self._payload


class FakeConn:
    def __init__(self, db):
        self.db = db
        self.committed = False
        self._saved = {}

    async def __aenter__(self):
        if self.db.fail_conn:
            raise RuntimeError("db unavailable")
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if not self.committed:
            self._rollback()
        return False

    def cursor(self, *args, **kwargs):
        return FakeCursor(self, bool(args and args[0]))

    async def begin(self):
        return None

    def before_write(self, table):
        if table not in self._saved:
            self._saved[table] = copy.deepcopy(self.db.table(table))

    async def commit(self):
        mode = self.db.commit_mode
        if mode == "fail":
            self._rollback()
            self.committed = True
            raise RuntimeError("commit failed")
        if mode == "lost":
            # Server applied the transaction, client never saw the ACK.
            self.committed = True
            self._saved.clear()
            raise RuntimeError("commit ack lost")
        self.committed = True
        self._saved.clear()

    async def rollback(self):
        self._rollback()

    def _rollback(self):
        for name, saved in self._saved.items():
            self.db.set_table(name, saved)
        self._saved.clear()


class FakeCursor:
    def __init__(self, conn, dict_mode):
        self.conn = conn
        self.db = conn.db
        self.dict_mode = dict_mode
        self.rowcount = 0
        self.lastrowid = None
        self._row = None
        self._rows = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, sql, args=None):
        text = " ".join(str(sql).split())
        params = tuple(args or ())
        async with self.db.lock:
            self.db._check_failure(text)
            self.db.sql_log.append(text)
            self.rowcount = 0
            self.lastrowid = None
            self._row = None
            self._rows = []
            self._dispatch(text, params)

    async def fetchone(self):
        if isinstance(self._row, dict):
            return copy.deepcopy(self._row)
        return self._row

    async def fetchall(self):
        return copy.deepcopy(self._rows)

    # ------------------------------------------------------------------
    def _write(self, table):
        self.conn.before_write(table)

    def _insert_archive(self, row):
        self._write("archive")
        row["message_time"] = to_dt(row.get("message_time"))
        row["id"] = self.db.next_id()
        self.db.archive.append(row)
        self.rowcount = 1
        self.lastrowid = row["id"]
        return row

    def _row_of(self, row):
        return copy.deepcopy(row) if self.dict_mode else tuple(row.values())

    def _dispatch(self, text, p):
        db = self.db

        # ---------------- schema / session no-ops ----------------
        if text.startswith("CREATE TABLE IF NOT EXISTS") or text.startswith("SET "):
            return
        if text.startswith("SELECT NOW(3)"):
            self._row = {"n": now()}
            return

        # ---------------- msg_seen (claim_msg) ----------------
        if text.startswith("INSERT IGNORE INTO msg_seen"):
            key, instance = p[0], p[1]
            if key in db.msg_seen:
                self.rowcount = 0
            else:
                self._write("msg_seen")
                db.msg_seen[key] = {
                    "msgid": key, "instance": instance, "state": "received",
                    "confirmed": 0, "attempts": 0, "claim_version": 0,
                    "lease_until": None, "last_error": None,
                    "created_at": now(),
                }
                self.rowcount = 1
            return
        if text.startswith("UPDATE msg_seen SET state='processing'"):
            self._write("msg_seen")
            if "claim_version=%s" in text:
                lease, key, version = p[0], p[1], p[2]
                row = db.msg_seen.get(key)
                if row and int(row["claim_version"]) == int(version):
                    row.update(state="processing", attempts=row["attempts"] + 1,
                               claim_version=version + 1, lease_until=lease,
                               last_error=None)
                    self.rowcount = 1
                else:
                    self.rowcount = 0
            else:
                lease, key = p[0], p[1]
                row = db.msg_seen.get(key)
                if row:
                    row.update(state="processing", attempts=row["attempts"] + 1,
                               claim_version=row["claim_version"] + 1,
                               lease_until=lease)
                    self.rowcount = 1
                else:
                    self.rowcount = 0
            return
        if text.startswith("SELECT claim_version FROM msg_seen"):
            row = db.msg_seen.get(p[0])
            self._row = {"claim_version": row["claim_version"]} if row else None
            return
        if text.startswith("SELECT claim_version, state, confirmed, lease_until"):
            row = db.msg_seen.get(p[0])
            self._row = None if row is None else dict(row)
            return
        if text.startswith("SELECT state, confirmed, lease_until"):
            row = db.msg_seen.get(p[0])
            self._row = None if row is None else dict(row)
            return
        if text.startswith("UPDATE msg_seen SET state='failed'"):
            self._write("msg_seen")
            row = db.msg_seen.get(p[0])
            if row:
                row.update(state="failed", lease_until=None, last_error="max_attempts")
                self.rowcount = 1
            return
        if text.startswith("UPDATE msg_seen SET confirmed=1"):
            self._write("msg_seen")
            if "SUBSTRING_INDEX" in text:
                msgid = p[0]
                for key, row in db.msg_seen.items():
                    if key == msgid or key.split(":", 1)[-1] == msgid:
                        row.update(confirmed=1, state="processed", lease_until=None)
                        self.rowcount += 1
            else:
                row = db.msg_seen.get(p[0])
                if row:
                    row.update(confirmed=1, state="processed", lease_until=None)
                    self.rowcount = 1
            return

        # ---------------- inbox_events / inbox_messages ----------------
        if text.startswith("INSERT IGNORE INTO inbox_events"):
            key = p[0]
            if key in db.inbox_events:
                self.rowcount = 0
            else:
                self._write("inbox_events")
                row = {
                    "id": db.next_id(), "event_key": key, "event_type": p[1],
                    "instance": p[2], "provider_msg_id": p[3], "chat_id": p[4],
                    "correlation_id": p[5], "payload": p[6], "status": "received",
                    "attempts": 0, "lease_until": None, "last_error": None,
                    "worker_id": None, "created_at": now(),
                }
                db.inbox_events[key] = row
                self.rowcount = 1
                self.lastrowid = row["id"]
            return
        if text.startswith("SELECT id, status FROM inbox_events"):
            row = db.inbox_events.get(p[0])
            self._row = None if row is None else {"id": row["id"], "status": row["status"]}
            return
        if text.startswith("SELECT id, event_key") and "FROM inbox_events" in text:
            max_attempts = int(p[0])
            for row in sorted(db.inbox_events.values(), key=lambda r: r["id"]):
                if int(row["attempts"]) >= max_attempts:
                    continue
                row.setdefault("claim_version", 0)
                row.setdefault("next_attempt_at", None)
                status = row["status"]
                expired = (status == "processing"
                           and row["lease_until"] is not None
                           and row["lease_until"] < now())
                retry_due = (status == "failed"
                             and (row["next_attempt_at"] is None
                                  or row["next_attempt_at"] <= now()))
                if status == "received" or expired or retry_due:
                    # Emulate SELECT ... FOR UPDATE: the row is reserved by the
                    # transaction before the worker's follow-up UPDATE runs.
                    self._write("inbox_events")
                    row.update(status="processing", attempts=row["attempts"] + 1,
                               lease_until=now() + timedelta(seconds=durable_worker.LEASE_SECONDS),
                               _reserved=True)
                    self._row = dict(row)
                    return
            self._row = None
            return
        if text.startswith("UPDATE inbox_events") and "SET status='processing'" in text:
            self._write("inbox_events")
            worker_id, lease_seconds, event_id = p[0], p[1], p[2]
            old_version = int(p[3]) if len(p) > 3 else 0
            row = next((r for r in db.inbox_events.values() if r["id"] == event_id), None)
            if row:
                if int(row.get("claim_version") or 0) != old_version:
                    self.rowcount = 0
                    return
                if row.pop("_reserved", False):
                    row.update(worker_id=worker_id,
                               lease_until=now() + timedelta(seconds=int(lease_seconds)),
                               claim_version=old_version + 1,
                               next_attempt_at=None)
                else:
                    row.update(status="processing", attempts=row["attempts"] + 1,
                               worker_id=worker_id,
                               lease_until=now() + timedelta(seconds=int(lease_seconds)),
                               claim_version=old_version + 1,
                               next_attempt_at=None)
                self.rowcount = 1
            return
        if text.startswith("UPDATE inbox_events") and "status='processed'" in text:
            self._write("inbox_events")
            row = next((r for r in db.inbox_events.values() if r["id"] == p[0]), None)
            token = int(p[1]) if len(p) > 1 else None
            if row:
                if token is not None and int(row.get("claim_version") or 0) != token:
                    self.rowcount = 0
                    return
                row.update(status="processed", lease_until=None, last_error=None,
                           next_attempt_at=None)
                self.rowcount = 1
            return
        if text.startswith("UPDATE inbox_events SET status='received'"):
            self._write("inbox_events")
            row = next((r for r in db.inbox_events.values() if r["id"] == p[0]), None)
            if row and row["status"] == "dlq":
                row.update(status="received", attempts=0, lease_until=None,
                           next_attempt_at=None, last_error=None)
                self.rowcount = 1
            return
        if text.startswith("SELECT attempts FROM inbox_events"):
            row = next((r for r in db.inbox_events.values() if r["id"] == p[0]), None)
            if row is not None and len(p) > 1 and int(row.get("claim_version") or 0) != int(p[1]):
                row = None
            self._row = (int(row["attempts"]),) if row else (0,)
            return
        if text.startswith("UPDATE inbox_events SET status=%s"):
            self._write("inbox_events")
            status, error = p[0], p[1]
            idx = 2
            if "next_attempt_at=DATE_ADD" in text:
                delay = int(p[idx])
                idx += 1
            else:
                delay = None
            event_id = p[idx]
            idx += 1
            token = int(p[idx]) if len(p) > idx else None
            row = next((r for r in db.inbox_events.values() if r["id"] == event_id), None)
            if row:
                if token is not None and int(row.get("claim_version") or 0) != token:
                    self.rowcount = 0
                    return
                row.update(status=status, last_error=error, lease_until=None)
                if delay is not None:
                    row["next_attempt_at"] = now() + timedelta(seconds=delay)
                self.rowcount = 1
            return
        if text.startswith("INSERT INTO inbox_messages"):
            self._write("inbox_messages")
            instance, pid = p[0], p[1]
            key = (instance, pid)
            new = {
                "instance": instance, "provider_msg_id": pid, "chat_id": p[2],
                "recipient": p[3], "direction": p[4], "message_type": p[5],
                "content": p[6], "media_url": p[7],
                "provider_timestamp": p[8], "raw_payload": p[9],
            }
            old = db.inbox_messages.get(key)
            if old is None:
                new["id"] = db.next_id()
                new["created_at"] = now()
                db.inbox_messages[key] = new
                self.rowcount = 1
                self.lastrowid = new["id"]
            else:
                old.update({
                    "chat_id": new["chat_id"],
                    "recipient": new["recipient"] or old["recipient"],
                    "direction": old["direction"] if new["direction"] == "unknown" else new["direction"],
                    "message_type": old["message_type"] if new["message_type"] == "unknown" else new["message_type"],
                    "content": new["content"] or old["content"],
                    "media_url": new["media_url"] or old["media_url"],
                    "provider_timestamp": new["provider_timestamp"] or old["provider_timestamp"],
                })
                self.rowcount = 2
                self.lastrowid = old["id"]
            return
        if text.startswith("SELECT id FROM inbox_messages WHERE instance=%s"):
            row = db.inbox_messages.get((p[0], p[1]))
            self._row = None if row is None else {"id": row["id"]}
            return
        if text.startswith("SELECT chat_id, recipient") and "FROM inbox_messages" in text:
            row = None
            for (instance, pid), candidate in db.inbox_messages.items():
                if pid == p[2] and instance in (p[0], p[1]):
                    row = candidate
                    break
            self._row = None if row is None else dict(row)
            return

        # ---------------- chat_history_archive ----------------
        if text.startswith("SELECT id FROM chat_history_archive WHERE msgid=%s") or \
                text.startswith("SELECT 1 FROM chat_history_archive WHERE msgid"):
            if getattr(db, "archive_skip_precheck", False):
                self._row = None
                return
            msgid = p[0]
            for row in db.archive:
                if row.get("msgid") != msgid:
                    continue
                idx = 1
                if "AND instance = %s" in text or "AND instance=%s" in text:
                    if (row.get("instance") or "") != (p[idx] or ""):
                        idx += 1
                        continue
                    idx += 1
                if "AND conversation_id = %s" in text:
                    if row.get("conversation_id") != p[idx]:
                        idx += 1
                        continue
                    idx += 1
                if "AND phone_number=%s" in text and row.get("phone_number") != p[idx]:
                    continue
                self._row = {"id": row["id"]} if text.startswith("SELECT id") else (1,)
                return
            self._row = None
            return
        if text.startswith("SELECT id FROM chat_history_archive") and "%s IS NOT NULL AND msgid=%s" in text:
            mid, phone, recipient = p[0], p[2], p[3]
            chat, ts = p[4], p[5]
            for row in db.archive:
                if mid is not None and row.get("msgid") == mid:
                    self._row = {"id": row["id"]}
                    return
                row_ts = row.get("message_time")
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and row.get("chat") == chat and row_ts is not None
                        and abs((row_ts - ts).total_seconds()) <= 600):
                    self._row = {"id": row["id"]}
                    return
            self._row = None
            return
        if text.startswith("SELECT id FROM chat_history_archive") and "filename IS NOT NULL" in text:
            phone, recipient, ts = p[0], p[1], p[2]
            for row in db.archive:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and (row.get("filename") or "") != ""
                        and row.get("message_time") is not None
                        and abs((row["message_time"] - ts).total_seconds()) <= 30):
                    self._row = {"id": row["id"]}
                    return
            self._row = None
            return
        if text.startswith("SELECT id FROM chat_history_archive") and "msgid IS NULL" in text:
            phone, recipient, chat, ts = p[0], p[1], p[2], p[3]
            best = None
            for row in db.archive:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and row.get("role") != "user" and row.get("chat") == chat
                        and row.get("msgid") is None and row.get("message_time") is not None
                        and abs((row["message_time"] - ts).total_seconds()) <= 30):
                    if best is None or row["message_time"] > best["message_time"]:
                        best = row
            self._row = None if best is None else {"id": best["id"]}
            return
        if text.startswith("DELETE FROM chat_history_archive"):
            self._write("archive")
            phone, recipient, ts = p[0], p[1], p[2]
            keep = []
            removed = 0
            for row in db.archive:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and "ultramsgmedia" in str(row.get("chat") or "")
                        and not (row.get("filename") or "")
                        and row.get("message_time") is not None
                        and abs((row["message_time"] - ts).total_seconds()) <= 30):
                    removed += 1
                    continue
                keep.append(row)
            db.archive = keep
            self.rowcount = removed
            return
        if text.startswith("UPDATE chat_history_archive SET msgid=%s"):
            self._write("archive")
            sql_set = text.split(" WHERE ", 1)[0]
            args = list(p)
            row_id = args[-1]
            instance_val = args[-2] if "instance=COALESCE" in sql_set else None
            msgid, sender_name, filename, quoted_sender, quoted_text = args[:5]
            for row in db.archive:
                if row["id"] == row_id and row.get("msgid") is None:
                    row.update(msgid=msgid)
                    for key, value in (("sender_name", sender_name), ("filename", filename),
                                       ("quoted_sender", quoted_sender),
                                       ("quoted_text", quoted_text)):
                        if value is not None:
                            row[key] = value
                    if instance_val and not row.get("instance"):
                        row["instance"] = instance_val
                    self.rowcount = 1
            return
        if text.startswith("INSERT INTO chat_history_archive"):
            cols_part = text.split("(", 1)[1].split(")", 1)[0]
            cols = [c.strip() for c in cols_part.split(",")]
            if len(cols) != len(p):
                raise AssertionError(f"archive insert columns/params mismatch: {cols} vs {p}")
            row = dict(zip(cols, p))
            identity_row = {
                "msgid": row.get("msgid"), "conversation_id": row.get("conversation_id"),
                "phone_number": row.get("phone_number"), "recipient": row.get("recipient"),
                "chat": row.get("chat"), "role": row.get("role"),
                "message_time": row.get("message_time"),
                "sender_name": row.get("sender_name"), "filename": row.get("filename"),
                "quoted_sender": row.get("quoted_sender"),
                "quoted_text": row.get("quoted_text"), "origin": row.get("origin"),
            }
            if "instance" in cols:
                identity_row["instance"] = row.get("instance")
            if getattr(db, "archive_unique_enabled", False):
                identity = (identity_row["instance"], identity_row["conversation_id"],
                            identity_row["msgid"])
                if identity_row["instance"] and identity_row["msgid"]:
                    for existing in db.archive:
                        if (existing.get("instance"), existing.get("conversation_id"),
                                existing.get("msgid")) == identity:
                            raise RuntimeError(1062, "Duplicate entry for archive identity")
            self._insert_archive(identity_row)
            return
        if text.startswith("SELECT id, msgid, phone_number") and "conversation_id = %s" in text:
            rows = [dict(r) for r in db.archive
                    if r.get("conversation_id") == p[0]]
            rows.sort(key=lambda r: (r.get("message_time") or now(), r["id"]))
            self._rows = rows
            return
        if text.startswith("SELECT id, phone_number, recipient, role, chat, filename") and \
                "FROM chat_history_archive WHERE id > %s" in text:
            after_id = p[0]
            idx = 1
            phone = recipient = None
            sql_tail = text.split("FROM chat_history_archive", 1)[1]
            if "AND phone_number=%s" in sql_tail:
                phone = p[idx]
                idx += 1
            if "AND recipient=%s" in sql_tail:
                recipient = p[idx]
                idx += 1
            limit = int(p[-1])
            rows = [dict(r) for r in db.archive if r["id"] > after_id]
            if phone:
                rows = [r for r in rows if r.get("phone_number") == phone]
            if recipient:
                rows = [r for r in rows if r.get("recipient") == recipient]
            rows.sort(key=lambda r: r["id"])
            self._rows = rows[:limit]
            return

        # ---------------- conversations ----------------
        if "AS recent_chats" in text:
            phone = p[0]
            idx = 1
            recipient = None
            if "AND recipient = %s" in text:
                recipient = p[idx]
                idx += 1
            limit = int(p[idx])
            rows = [dict(r) for r in db.conversations
                    if r.get("phone_number") == phone
                    and (recipient is None or r.get("recipient") == recipient)]
            rows.sort(key=lambda r: (r.get("time") or now(), r.get("id") or 0), reverse=True)
            rows = rows[:limit]
            rows.sort(key=lambda r: (r.get("id") or 0))
            self._rows = rows
            return
        if text.startswith("SELECT id FROM conversations") and "role = %s" in text:
            phone, recipient, role, chat, ts = p[:5]
            for row in db.conversations:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and row.get("role") == role and row.get("chat") == chat
                        and row.get("time") == ts):
                    self._row = {"id": row["id"]}
                    return
            self._row = None
            return
        if text.startswith("SELECT id FROM conversations") and "role='ai'" in text:
            phone, recipient, chat, ts = p[0], p[1], p[2], p[3]
            for row in db.conversations:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and row.get("role") == "ai" and row.get("chat") == chat
                        and row.get("time") is not None
                        and abs((row["time"] - ts).total_seconds()) <= 30):
                    self._row = {"id": row["id"]}
                    return
            self._row = None
            return
        if text.startswith("SELECT id FROM conversations") and "time BETWEEN" in text:
            phone, recipient, chat, ts = p[0], p[1], p[2], p[3]
            for row in db.conversations:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and row.get("chat") == chat and row.get("time") is not None
                        and abs((row["time"] - ts).total_seconds()) <= 180):
                    self._row = {"id": row["id"]}
                    return
            self._row = None
            return
        if text.startswith("INSERT INTO conversations"):
            self._write("conversations")
            if len(p) == 10:
                row = {"phone_number": p[0], "chat": p[1], "time": p[2], "role": p[3],
                       "recipient": p[4], "sender_name": p[5], "filename": p[6],
                       "quoted_sender": p[7], "quoted_text": p[8], "origin": p[9]}
            elif len(p) == 6:
                row = {"phone_number": p[0], "chat": p[1], "time": p[2], "role": p[3],
                       "recipient": p[4], "sender_name": p[5], "filename": None,
                       "quoted_sender": None, "quoted_text": None, "origin": None}
            else:
                row = {"phone_number": p[0], "chat": p[1], "time": p[2], "role": p[3],
                       "recipient": p[4], "sender_name": None, "filename": None,
                       "quoted_sender": None, "quoted_text": None, "origin": None}
            row["id"] = db.next_id()
            row["time"] = to_dt(row.get("time"))
            db.conversations.append(row)
            self.rowcount = 1
            self.lastrowid = row["id"]
            return

        # ---------------- customers / contacts ----------------
        if text.startswith("INSERT IGNORE INTO customer_contacts"):
            self._write("customer_contacts")
            key = (p[0], p[1])
            if key in db.customer_contacts:
                self.rowcount = 0
            else:
                db.customer_contacts.add(key)
                self.rowcount = 1
            return
        if text.startswith("SELECT recipient FROM customers"):
            row = next((c for c in db.customers if c.get("phone_number") == p[0]), None)
            self._row = None if row is None else {"recipient": row.get("recipient")}
            return
        if text.startswith("SELECT pushname FROM customers"):
            row = next((c for c in db.customers if c.get("phone_number") == p[0]), None)
            self._row = None if row is None else {"pushname": row.get("pushname")}
            return
        if text.startswith("SELECT id, email, company FROM customers"):
            row = next((c for c in db.customers if c.get("phone_number") == p[0]), None)
            self._row = None if row is None else dict(row)
            return
        if text.startswith("SELECT id FROM customers"):
            row = next((c for c in db.customers if c.get("phone_number") == p[0]), None)
            self._row = None if row is None else {"id": row.get("id")}
            return
        if text.startswith("UPDATE customers SET"):
            # only used by _auto_capture_contact; not exercised with plain text
            self._write("customers")
            self.rowcount = 1
            return

        # ---------------- provider receipts / outbox ----------------
        if text.startswith("DELETE FROM provider_receipt_events"):
            self._write("receipts")
            if p[0] in db.receipts:
                del db.receipts[p[0]]
                self.rowcount = 1
            else:
                self.rowcount = 0
            return
        if text.startswith("SELECT id FROM outbox_messages WHERE provider_msg_id=%s"):
            row = next((r for r in db.outbox.values()
                        if r.get("provider_msg_id") == p[0]), None)
            self._row = None if row is None else {"id": row["id"]}
            return
        if text.startswith("INSERT IGNORE INTO provider_receipt_events"):
            key = p[0]
            if key in db.receipts:
                self.rowcount = 0
            else:
                self._write("receipts")
                db.receipts[key] = {
                    "event_key": key, "instance": p[1],
                    "provider_msg_id": p[2], "event_type": p[3],
                }
                self.rowcount = 1
            return
        if text.startswith("UPDATE outbox_messages"):
            self._write("outbox")
            self._update_outbox(text, p)
            return

        raise AssertionError(f"unhandled SQL in FakeDB: {text[:160]}")

    # ------------------------------------------------------------------
    def _update_outbox(self, text, p):
        db = self.db
        if "SET status=%s, provider_status=%s" in text:
            target, msg_id = p[0], p[2]
            allowed = None
            if "status IN (%s" in text:
                allowed = set(p[3:])
            elif "status IN ('accepted','delivered','read')" in text:
                allowed = {"accepted", "delivered", "read"}
            affected = 0
            for row in db.outbox.values():
                if row.get("provider_msg_id") != msg_id:
                    continue
                if allowed is not None and row.get("status") not in allowed:
                    continue
                row.update(status=target, provider_status=target,
                           last_provider_check_at=now())
                affected += 1
            self.rowcount = affected
            return
        if "SET provider_status=%s" in text:
            target, msg_id = p[0], p[1]
            affected = 0
            for row in db.outbox.values():
                if row.get("provider_msg_id") == msg_id:
                    row.update(provider_status=target, last_provider_check_at=now())
                    affected += 1
            self.rowcount = affected
            return
        raise AssertionError(f"unhandled outbox update: {text[:160]}")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _connection_factory(db):
    def factory():
        return FakeConn(db)
    return factory


@contextmanager
def patch_connections(db):
    """Patch every DB entry point used by the 6001 message chain."""
    targets = [dbchat, durable, provider_ack_v2, durable_worker,
               legacy_projection, receipt_dedupe, client_data]
    with ExitStack() as stack:
        for module in targets:
            stack.enter_context(
                patch.object(module, "get_db_connection", _connection_factory(db)))
        stack.enter_context(patch.object(client_data, "_kick_profile_analyze",
                                         lambda phone: None))
        # outbound_origin lookup is only on the create_redis_chat path; keep it offline
        from common_func import outbound_origin
        async def _no_origin(msgid):
            return ""
        stack.enter_context(patch.object(outbound_origin, "resolve", _no_origin))
        yield


def inbound_payload(msgid="false_abc", instance="instance163251",
                    sender="8613@c.us", body="hello", event_type="message_received",
                    timestamp=1794456196):
    return {
        "body": {
            "event_type": event_type,
            "instance": instance,
            "ChatID": sender,
            "data": {
                "id": msgid, "fromMe": False, "type": "chat", "body": body,
                "from": sender, "to": "16179729035344@lid",
                "timestamp": timestamp,
            },
        }
    }


def legacy_message(norm, recipient="ethan.dai", role="user", text=None):
    return {
        "msg_id": norm["provider_msg_id"],
        "phone_number": norm["chat_id"],
        "chat": norm["content"] if text is None else text,
        "role": role,
        "time": now().isoformat(),
        "conversation_id": f'{norm["chat_id"]}+{recipient}',
        "recipient": recipient,
        "sender_name": "",
        "filename": None,
        "quoted_sender": None,
        "quoted_text": None,
        "origin": "customer" if role == "user" else "ai",
    }


def seed_outbox(db, provider_msg_id="true_p1", status="accepted"):
    oid = db.next_id()
    db.outbox[oid] = {
        "id": oid, "provider_msg_id": provider_msg_id, "status": status,
        "provider_status": status, "attempts": 1, "claim_version": 1,
    }
    return oid
