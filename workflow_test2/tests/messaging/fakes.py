"""In-memory fakes for the 6003 outbound reliability tests.

Implements the SQL used by:
    dbmysql.outbox.enqueue_ex / mark / mark_retry_wait / get / count_by_status
    dbmysql.outbox_worker._claim / reap_expired / process_once
    services.sent_record_service.save_sent
    services.unified_send_service (recipient lookup only)

No MySQL / Redis / Provider HTTP is created.  Provider calls are replaced by
FakeProvider.  `_claim` emulates `SELECT ... FOR UPDATE SKIP LOCKED` by
reserving the row inside execute(), so two concurrent workers cannot claim the
same row.
"""
from __future__ import annotations

import asyncio
import copy
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from unittest.mock import patch

from dbmysql import outbox, outbox_worker, outbound_origin
from services import sent_record_service, unified_send_service

INLINE_LEASE_DEFAULT = 600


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
        self.outbox = {}
        self.archive = []
        self.conversations = []
        self.customers = []
        self.customer_contacts = set()
        self.outbound_origin = {}
        self._seq = 0
        self.fail_conn = False
        self.commit_mode = "ok"
        self._fail_rules = []
        self.sql_log = []
        self.lock = asyncio.Lock()

    # -------- helpers --------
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

    def add_outbox(self, **fields):
        row = {
            "id": self.next_id(), "idempotency_key": "legacy-key",
            "instance": "instance163251", "recipient": "ethan.dai",
            "chat_id": "8613@c.us", "message_type": "text", "payload": "{}",
            "status": outbox.STATUS_PENDING, "attempts": 0, "claim_version": 0,
            "lease_until": None, "last_error": None, "provider_msg_id": None,
            "provider_status": None, "unknown_since": None,
            "resolution_reason": None, "next_attempt_at": None,
            "worker_id": None, "business_action_id": None, "part_index": 0,
            "last_provider_check_at": None, "created_at": now(),
        }
        row.update(fields)
        self.outbox[row["id"]] = row
        return row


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
            self.committed = True
            self._saved.clear()
            raise RuntimeError("commit ack lost")
        self.committed = True
        self._saved.clear()

    async def rollback(self):
        self._rollback()

    def close(self):
        if not self.committed:
            self._rollback()

    async def ensure_closed(self):
        return None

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

    def _dispatch(self, text, p):
        db = self.db

        if text.startswith("CREATE TABLE") or text.startswith("SET "):
            return

        # ---------------- outbox producer ----------------
        if text.startswith("INSERT INTO outbox_messages"):
            key = p[0]
            existing = next((r for r in db.outbox.values()
                             if r["idempotency_key"] == key), None)
            if existing is not None:
                self.rowcount = 0
                return
            self._write("outbox")
            dispatch = p[9]
            inline_lease = int(p[10] or INLINE_LEASE_DEFAULT) if len(p) > 10 else INLINE_LEASE_DEFAULT
            row = db.add_outbox(
                idempotency_key=key, instance=p[1], recipient=p[2], chat_id=p[3],
                message_type=p[4], payload=p[5], status=p[6],
                business_action_id=p[7], part_index=int(p[8] or 0),
                lease_until=(now() + timedelta(seconds=inline_lease)
                             if dispatch == "inline" else None),
            )
            self.rowcount = 1
            self.lastrowid = row["id"]
            return
        if text.startswith("SELECT id FROM outbox_messages WHERE idempotency_key=%s"):
            row = next((r for r in db.outbox.values()
                        if r["idempotency_key"] == p[0]), None)
            self._row = None if row is None else {"id": row["id"]}
            return
        if text.startswith("SELECT id, status, provider_msg_id") and "idempotency_key=%s" in text:
            row = next((r for r in db.outbox.values()
                        if r["idempotency_key"] == p[0]), None)
            self._row = None if row is None else {
                "id": row["id"], "status": row["status"],
                "provider_msg_id": row["provider_msg_id"],
                "business_action_id": row["business_action_id"],
                "attempts": row["attempts"],
            }
            return

        # ---------------- worker claim ----------------
        if text.startswith("SELECT id, instance, recipient") and "FOR UPDATE SKIP LOCKED" in text:
            max_attempts = int(p[0])
            candidates = []
            for row in sorted(db.outbox.values(), key=lambda r: r["id"]):
                if int(row["attempts"]) >= max_attempts:
                    continue
                if row["status"] == outbox.STATUS_PENDING:
                    candidates.append(row)
                elif row["status"] == outbox.STATUS_RETRY_WAIT and (
                        row["next_attempt_at"] is None or row["next_attempt_at"] <= now()):
                    candidates.append(row)
            if not candidates:
                self._row = None
                return
            chosen = candidates[0]
            self._write("outbox")
            reserved = copy.deepcopy(chosen)
            chosen.update(status=outbox.STATUS_SENDING,
                          attempts=chosen["attempts"] + 1,
                          claim_version=chosen["claim_version"] + 1,
                          _reserved=True)
            self._row = reserved
            return
        if text.startswith("UPDATE outbox_messages") and "claim_version=claim_version+1" in text:
            self._write("outbox")
            status, worker_id, lease_seconds, oid = p[0], p[1], p[2], p[3]
            row = db.outbox.get(oid)
            if row:
                if row.pop("_reserved", False):
                    row.update(worker_id=worker_id,
                               lease_until=now() + timedelta(seconds=int(lease_seconds)))
                else:
                    row.update(status=status, attempts=row["attempts"] + 1,
                               claim_version=row["claim_version"] + 1,
                               worker_id=worker_id,
                               lease_until=now() + timedelta(seconds=int(lease_seconds)))
                self.rowcount = 1
            return

        # ---------------- worker reaper ----------------
        if text.startswith("UPDATE outbox_messages") and "resolution_reason='lease_expired'" in text:
            self._write("outbox")
            target, grace = p[0], int(p[1])
            cutoff = now() - timedelta(seconds=grace)
            affected = 0
            for row in db.outbox.values():
                if (row["status"] in (outbox.STATUS_SENDING, outbox.STATUS_INLINE_SENDING)
                        and row.get("lease_until") is not None
                        and row["lease_until"] < cutoff):
                    row.update(status=target,
                               unknown_since=row.get("unknown_since") or now(),
                               resolution_reason="lease_expired", lease_until=None,
                               last_error=(row.get("last_error") or "") + " [reaper] lease expired")
                    affected += 1
            self.rowcount = affected
            return

        # ---------------- retry_wait ----------------
        if text.startswith("UPDATE outbox_messages") and "next_attempt_at=DATE_ADD" in text:
            self._write("outbox")
            set_clause = text.split(" WHERE ", 1)[0]
            status, error, delay, reason = p[0], p[1], int(p[2]), p[3]
            idx = 4
            claim_version = None
            if "claim_version=%s" in set_clause:
                claim_version = int(p[idx])
                idx += 1
            oid = p[idx]
            idx += 1
            filter_version = filter_status = None
            if "AND claim_version=%s" in text:
                filter_version = int(p[idx])
                filter_status = p[idx + 1]
            row = db.outbox.get(oid)
            if row is None:
                self.rowcount = 0
                return
            if filter_version is not None and (
                    int(row["claim_version"]) != filter_version
                    or row["status"] != filter_status):
                self.rowcount = 0
                return
            row.update(status=status, last_error=error,
                       next_attempt_at=now() + timedelta(seconds=delay),
                       lease_until=None, resolution_reason=reason)
            if claim_version is not None:
                row["claim_version"] = claim_version
            self.rowcount = 1
            return

        # ---------------- sent-record failure marker ----------------
        if text.startswith("UPDATE outbox_messages SET resolution_reason='sent_record_failed'"):
            self._write("outbox")
            error, oid, wanted = p[0], p[1], p[2]
            row = db.outbox.get(oid)
            if row and row["status"] == wanted:
                row["resolution_reason"] = "sent_record_failed"
                row["last_error"] = error
                self.rowcount = 1
            else:
                self.rowcount = 0
            return

        # ---------------- generic status mark ----------------
        if text.startswith("UPDATE outbox_messages SET status=%s"):
            self._write("outbox")
            set_clause = text.split(" WHERE ", 1)[0]
            status, error = p[0], p[1]
            idx = 2
            row_attempts = "attempts=attempts+1" in set_clause
            claim_version = None
            if "claim_version=%s" in set_clause:
                claim_version = int(p[idx])
                idx += 1
            unknown = "unknown_since=COALESCE" in set_clause
            resolution_reason = None
            if "resolution_reason=%s" in set_clause:
                resolution_reason = p[idx]
                idx += 1
            provider_status = None
            if "provider_status=%s" in set_clause:
                provider_status = p[idx]
                idx += 1
            provider_msg_id = None
            if "provider_msg_id=%s" in set_clause:
                provider_msg_id = p[idx]
                idx += 1
            oid = p[idx]
            idx += 1
            filter_version = filter_status = None
            if "AND claim_version=%s" in text:
                filter_version = int(p[idx])
                filter_status = p[idx + 1]
            row = db.outbox.get(oid)
            if row is None:
                self.rowcount = 0
                return
            if "status NOT IN ('delivered','read')" in text and \
                    row["status"] in (outbox.STATUS_DELIVERED, outbox.STATUS_READ):
                self.rowcount = 0
                return
            if filter_version is not None and (
                    int(row["claim_version"]) != filter_version
                    or row["status"] != filter_status):
                self.rowcount = 0
                return
            row["status"] = status
            row["last_error"] = error
            if row_attempts:
                row["attempts"] += 1
            if claim_version is not None:
                row["claim_version"] = claim_version
            if claim_version is not None or status in (outbox.STATUS_ACCEPTED,
                                                      outbox.STATUS_DELIVERED,
                                                      outbox.STATUS_READ,
                                                      outbox.STATUS_FAILED,
                                                      outbox.STATUS_UNKNOWN):
                row["lease_until"] = None
            if unknown:
                row["unknown_since"] = row.get("unknown_since") or now()
            if resolution_reason is not None:
                row["resolution_reason"] = resolution_reason
            if provider_status is not None:
                row["provider_status"] = provider_status
            if provider_msg_id:
                row["provider_msg_id"] = provider_msg_id
            self.rowcount = 1
            return

        if text.startswith("SELECT id, status, provider_msg_id"):
            row = db.outbox.get(p[0])
            self._row = None if row is None else {
                "id": row["id"], "status": row["status"],
                "provider_msg_id": row["provider_msg_id"],
                "business_action_id": row["business_action_id"],
                "attempts": row["attempts"],
            }
            return
        if text.startswith("SELECT status, COUNT(*) AS n FROM outbox_messages"):
            counts = {}
            for row in db.outbox.values():
                counts[row["status"]] = counts.get(row["status"], 0) + 1
            self._rows = [{"status": k, "n": v} for k, v in counts.items()]
            return

        # ---------------- sent record (frontend echo) ----------------
        if text.startswith("SELECT id FROM chat_history_archive") and "role<>'user'" in text:
            phone, recipient, chat, ts = p[0], p[1], p[2], p[3]
            best = None
            for row in db.archive:
                if (row.get("phone_number") == phone and row.get("recipient") == recipient
                        and row.get("role") != "user" and row.get("chat") == chat
                        and row.get("message_time") is not None
                        and abs((row["message_time"] - ts).total_seconds()) <= 30):
                    if best is None or row["message_time"] > best["message_time"]:
                        best = row
            self._row = None if best is None else {"id": best["id"]}
            return
        if text.startswith("UPDATE chat_history_archive SET role=%s"):
            self._write("archive")
            for row in db.archive:
                if row["id"] == p[1]:
                    row["role"] = p[0]
                    self.rowcount = 1
            return
        if text.startswith("INSERT INTO chat_history_archive"):
            self._write("archive")
            row = {
                "id": db.next_id(), "msgid": p[0], "conversation_id": p[1],
                "phone_number": p[2], "recipient": p[3], "chat": p[4],
                "role": p[5], "message_time": to_dt(p[6]),
                "sender_name": None, "filename": None,
                "quoted_sender": None, "quoted_text": None,
            }
            db.archive.append(row)
            self.rowcount = 1
            self.lastrowid = row["id"]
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
        if text.startswith("INSERT INTO conversations"):
            self._write("conversations")
            row = {
                "id": db.next_id(), "phone_number": p[0], "chat": p[1],
                "time": to_dt(p[2]), "role": p[3], "recipient": p[4],
                "sender_name": None, "filename": None,
            }
            db.conversations.append(row)
            self.rowcount = 1
            self.lastrowid = row["id"]
            return
        if text.startswith("INSERT IGNORE INTO customer_contacts"):
            self._write("customer_contacts")
            self.db.customer_contacts.add((p[0], p[1]))
            self.rowcount = 1
            return

        # ---------------- recipient lookup (send_via_unified) ----------------
        if text.startswith("SELECT c.recipient FROM customers c"):
            phone, recipient = p[0], p[1]
            for customer in db.customers:
                if customer.get("phone_number") == phone and (
                        customer.get("recipient") == recipient
                        or (phone, recipient) in db.customer_contacts):
                    self._row = {"recipient": customer.get("recipient")}
                    return
            self._row = None
            return
        if text.startswith("SELECT recipient FROM customers WHERE phone_number=%s"):
            for customer in db.customers:
                if customer.get("phone_number") == p[0]:
                    self._row = {"recipient": customer.get("recipient")}
                    return
            self._row = None
            return
        if text.startswith("SELECT phone_number FROM chat_history_archive WHERE msgid LIKE"):
            self._row = None
            return

        # ---------------- outbound origin ----------------
        if text.startswith("INSERT INTO outbound_origin"):
            self._write("outbound_origin")
            key = (p[0], p[1], p[2])
            db.outbound_origin[key] = p[3]
            self.rowcount = 1
            return

        raise AssertionError(f"unhandled SQL in outbox FakeDB: {text[:160]}")


class FakeProvider:
    """Deterministic Provider stand-in for wa_send.send_whatsapp_text_detailed."""

    def __init__(self, result=None):
        self.calls = []
        self.result = result or {
            "ok": True, "outcome": "accepted", "provider_id": "true_p1",
            "error": "", "http_status": 200,
        }

    def send(self, recipient, phone, text, quoted_msg_id="", action_id=""):
        self.calls.append({"recipient": recipient, "phone": phone, "text": text})
        if isinstance(self.result, Exception):
            raise self.result
        return dict(self.result)


class FakeAutocommitConn(FakeConn):
    """sent_record_service opens its own autocommit connection."""

    def close(self):
        self.committed = True
        self._saved.clear()


def _connection_factory(db):
    def factory():
        return FakeConn(db)
    return factory


async def _sent_connection(db):
    return FakeAutocommitConn(db)


@contextmanager
def patch_outbox(db, provider=None):
    """Route all outbox/worker/sent-record DB access to the fake."""
    async def _no_metric(name, amount=1):
        return None

    with ExitStack() as stack:
        for module in (outbox, outbox_worker, outbound_origin,
                       unified_send_service):
            stack.enter_context(
                patch.object(module, "get_db_connection", _connection_factory(db)))
        stack.enter_context(patch.object(outbox, "_bump_metric", _no_metric))
        stack.enter_context(patch.object(outbox, "_bump_metric_sync", lambda *a, **k: None))
        stack.enter_context(patch.object(
            sent_record_service, "_db", lambda: _sent_connection(db)))
        if provider is not None:
            import wa_send
            stack.enter_context(
                patch.object(wa_send, "send_whatsapp_text_detailed", provider.send))
        # Phase 26: these tests exercise the provider chain with a fake
        # provider, so explicitly open the guard for the in-memory path.
        from services import send_guard, send_mode
        stack.enter_context(patch.object(send_mode, "is_dry_run", lambda: False))
        stack.enter_context(patch.object(
            send_guard, "check_real_send", lambda *a, **k: (True, "allowed")))
        yield