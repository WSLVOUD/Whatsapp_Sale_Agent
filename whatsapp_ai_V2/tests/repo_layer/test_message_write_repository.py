"""Phase 13 · 消息写入 Repository 离线单元测试。

覆盖 `MessageWriteRepository` 的每个新方法，以及 `MessageHistoryRepository.get_recent_history`：
  - SQL 关键片段与参数顺序；
  - 写方法的 commit 次数与事务边界（成对 DELETE 同一次 commit）；
  - 数据库异常向上抛出、不误 commit。
全部使用 FakeCursor / FakeConnection，不连数据库。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

from pymysql import Error

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

_WRITE_MODULE = "repositories.messaging.message_write_repository"
_HISTORY_MODULE = "repositories.messaging.message_history_repository"


def _run(coro):
    return asyncio.run(coro)


class FakeCursor:
    def __init__(self, rows=None, rowcounts=None, lastrowid=0,
                 fetchone_seq=None, raise_on_execute=False):
        self.executed = []
        self._rows = list(rows or [])
        self._rowcounts = list(rowcounts or [])
        self._fetchone_seq = list(fetchone_seq) if fetchone_seq is not None else None
        self.lastrowid = lastrowid
        self.rowcount = 0
        self._raise = raise_on_execute

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self._raise:
            raise Error("db down")
        if self._rowcounts:
            self.rowcount = self._rowcounts.pop(0)

    async def fetchone(self):
        if self._fetchone_seq is not None:
            return self._fetchone_seq.pop(0) if self._fetchone_seq else None
        return self._rows[0] if self._rows else None

    async def fetchall(self):
        return self._rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0
        self.rolled_back = False

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rolled_back = True


class FakeCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _patch(module, cursor):
    conn = FakeConnection(cursor)
    return patch(f"{module}.get_db_connection", lambda: FakeCM(conn)), conn


class TestFindArchiveFilename(unittest.TestCase):
    def test_sql_and_params(self):
        cur = FakeCursor(rows=[{"filename": "report.pdf"}])
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().find_archive_filename("http://x/a"))
        self.assertEqual(out, "report.pdf")
        sql, params = cur.executed[0]
        self.assertIn("SELECT filename FROM chat_history_archive", sql)
        self.assertIn("filename IS NOT NULL AND filename<>''", sql)
        self.assertIn("CONCAT('%%', %s, '%%')", sql)
        self.assertIn("ORDER BY id DESC LIMIT 1", sql)
        self.assertEqual(params, ("http://x/a",))

    def test_missing_row_returns_none(self):
        cur = FakeCursor(rows=[])
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            self.assertIsNone(_run(MessageWriteRepository().find_archive_filename("u")))

    def test_error_propagates(self):
        cur = FakeCursor(raise_on_execute=True)
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().find_archive_filename("u"))


class TestMediaEcho(unittest.TestCase):
    def test_has_recent_echo_true(self):
        cur = FakeCursor(rows=[{"id": 9}])
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            self.assertTrue(_run(MessageWriteRepository().has_recent_media_echo("861@c.us")))
        sql, params = cur.executed[0]
        self.assertIn("SELECT id FROM chat_history_archive", sql)
        self.assertIn("message_time >= NOW() - INTERVAL 20 SECOND", sql)
        self.assertEqual(params, ("861@c.us",))

    def test_has_recent_echo_false(self):
        cur = FakeCursor(rows=[])
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            self.assertFalse(_run(MessageWriteRepository().has_recent_media_echo("861@c.us")))

    def test_has_recent_echo_error_propagates(self):
        cur = FakeCursor(raise_on_execute=True)
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().has_recent_media_echo("861@c.us"))

    def test_cleanup_two_deletes_one_commit(self):
        cur = FakeCursor(rowcounts=[2, 3])
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().cleanup_media_echo("861@c.us"))
        self.assertEqual(out, (2, 3))
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("DELETE FROM chat_history_archive", cur.executed[0][0])
        self.assertIn("DELETE FROM conversations", cur.executed[1][0])
        self.assertIn("'%%ultramsgmedia%%'", cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ("861@c.us",))
        self.assertEqual(cur.executed[1][1], ("861@c.us",))
        # 两条 DELETE 必须仍在同一次 commit 内
        self.assertEqual(conn.commits, 1)

    def test_cleanup_error_propagates_without_commit(self):
        cur = FakeCursor(raise_on_execute=True)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().cleanup_media_echo("861@c.us"))
        self.assertEqual(conn.commits, 0)


class TestFindArchiveQuote(unittest.TestCase):
    def test_prefers_msgid(self):
        cur = FakeCursor(rows=[{"quoted_sender": "s", "quoted_text": "q"}])
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().find_archive_quote(
                "861@c.us", "m1", "body"))
        self.assertEqual(out["quoted_text"], "q")
        self.assertEqual(len(cur.executed), 1)
        sql, params = cur.executed[0]
        self.assertIn("WHERE msgid=%s", sql)
        self.assertEqual(params, ("m1",))

    def test_falls_back_to_body(self):
        cur = FakeCursor(fetchone_seq=[None, {"quoted_sender": "s", "quoted_text": "q"}])
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().find_archive_quote(
                "861@c.us", "m1", "hello"))
        self.assertEqual(out["quoted_text"], "q")
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("WHERE msgid=%s", cur.executed[0][0])
        sql, params = cur.executed[1]
        self.assertIn("chat LIKE CONCAT(%s, '%%')", sql)
        self.assertEqual(params, ("861@c.us", "hello"))

    def test_no_lookup_when_no_msgid_and_no_body(self):
        cur = FakeCursor()
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().find_archive_quote("861@c.us", "", ""))
        self.assertIsNone(out)
        self.assertEqual(cur.executed, [])

    def test_error_propagates(self):
        cur = FakeCursor(raise_on_execute=True)
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().find_archive_quote(
                    "861@c.us", "m1", "body"))


class TestInsertChat(unittest.TestCase):
    def test_conversations_columns_params_and_commit(self):
        cur = FakeCursor(lastrowid=42)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            record_id = _run(MessageWriteRepository().insert_chat(
                table="conversations", phone_number="861@c.us", chat="hi",
                role="user", recipient="sam", origin="customer",
                sender_name="Bob", filename="a.png",
                quoted_sender="qs", quoted_text="qt", msg_id="m1",
                conversation_id=None))
        self.assertEqual(record_id, 42)
        self.assertEqual(len(cur.executed), 2)
        contacts_sql, contacts_params = cur.executed[0]
        self.assertIn("INSERT IGNORE INTO customer_contacts", contacts_sql)
        self.assertEqual(contacts_params, ("861@c.us", "sam"))
        sql, params = cur.executed[1]
        self.assertIn(
            "INSERT INTO conversations (phone_number, chat, role, recipient, origin, "
            "sender_name, filename, quoted_sender, quoted_text)", sql)
        self.assertEqual(params, ("861@c.us", "hi", "user", "sam", "customer",
                                  "Bob", "a.png", "qs", "qt"))
        self.assertEqual(conn.commits, 1)

    def test_sales_has_no_origin_or_recipient_column(self):
        cur = FakeCursor(lastrowid=7)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            record_id = _run(MessageWriteRepository().insert_chat(
                table="sales", phone_number="861@c.us", chat="hi", role="ai",
                recipient="sam", origin="ai", sender_name=None, filename=None,
                quoted_sender=None, quoted_text=None, msg_id="m1",
                conversation_id=None))
        self.assertEqual(record_id, 7)
        self.assertEqual(len(cur.executed), 1)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO sales (phone_number, chat, role)", sql)
        self.assertNotIn("origin", sql)
        self.assertNotIn("recipient", sql)
        self.assertEqual(params, ("861@c.us", "hi", "ai"))
        self.assertEqual(conn.commits, 1)

    def test_existing_conversation_id_skips_insert_but_commits(self):
        cur = FakeCursor(lastrowid=0)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            record_id = _run(MessageWriteRepository().insert_chat(
                table="conversations", phone_number="861@c.us", chat="hi",
                role="user", recipient="sam", origin="customer",
                sender_name=None, filename=None, quoted_sender=None,
                quoted_text=None, msg_id=None, conversation_id="c1"))
        self.assertEqual(record_id, 0)
        self.assertEqual(cur.executed, [])
        self.assertEqual(conn.commits, 1)

    def test_rejects_unknown_table(self):
        cur = FakeCursor()
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(AssertionError):
                _run(MessageWriteRepository().insert_chat(
                    table="users", phone_number="861@c.us", chat="hi", role="user",
                    recipient=None, origin="", sender_name=None, filename=None,
                    quoted_sender=None, quoted_text=None, msg_id=None,
                    conversation_id=None))
        self.assertEqual(cur.executed, [])

    def test_error_propagates_without_commit(self):
        cur = FakeCursor(raise_on_execute=True)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().insert_chat(
                    table="conversations", phone_number="861@c.us", chat="hi",
                    role="user", recipient="sam", origin="customer",
                    sender_name=None, filename=None, quoted_sender=None,
                    quoted_text=None, msg_id=None, conversation_id=None))
        self.assertEqual(conn.commits, 0)


class TestGetRecentHistory(unittest.TestCase):
    def test_conversations_sql_and_params(self):
        cur = FakeCursor(rows=[{"chat": "a"}, {"chat": "b"}])
        p, _ = _patch(_HISTORY_MODULE, cur)
        with p:
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            rows = _run(MessageHistoryRepository().get_recent_history(
                "conversations", "861@c.us", "sam", 30))
        self.assertEqual(len(rows), 2)
        sql, params = cur.executed[0]
        self.assertIn("SELECT id, chat, time, role, sender_name, filename", sql)
        self.assertIn("FROM conversations", sql)
        self.assertIn("AND recipient = %s", sql)
        self.assertIn("ORDER BY time DESC, id DESC", sql)
        self.assertIn("ORDER BY id ASC", sql)
        self.assertEqual(params, ("861@c.us", "sam", 30))

    def test_sales_sql_and_params(self):
        cur = FakeCursor(rows=[])
        p, _ = _patch(_HISTORY_MODULE, cur)
        with p:
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            rows = _run(MessageHistoryRepository().get_recent_history(
                "sales", "861@c.us", "sam", 15))
        self.assertEqual(rows, [])
        sql, params = cur.executed[0]
        self.assertIn("FROM sales", sql)
        # Phase 15.6：sales 也按 recipient 过滤，禁止跨负责人读取
        self.assertIn("AND recipient = %s", sql)
        self.assertIn("ORDER BY time DESC", sql)
        self.assertIn("ORDER BY time ASC", sql)
        self.assertEqual(params, ("861@c.us", "sam", 15))

    def test_sales_requires_recipient(self):
        cur = FakeCursor()
        p, _ = _patch(_HISTORY_MODULE, cur)
        with p:
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            with self.assertRaises(ValueError):
                _run(MessageHistoryRepository().get_recent_history(
                    "sales", "861@c.us", "", 15))
        self.assertEqual(cur.executed, [])

    def test_rejects_unknown_table(self):
        cur = FakeCursor()
        p, _ = _patch(_HISTORY_MODULE, cur)
        with p:
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            with self.assertRaises(AssertionError):
                _run(MessageHistoryRepository().get_recent_history(
                    "users", "861@c.us", "sam", 30))
        self.assertEqual(cur.executed, [])

    def test_error_propagates(self):
        cur = FakeCursor(raise_on_execute=True)
        p, _ = _patch(_HISTORY_MODULE, cur)
        with p:
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            with self.assertRaises(Error):
                _run(MessageHistoryRepository().get_recent_history(
                    "conversations", "861@c.us", "sam", 30))


if __name__ == "__main__":
    unittest.main()
