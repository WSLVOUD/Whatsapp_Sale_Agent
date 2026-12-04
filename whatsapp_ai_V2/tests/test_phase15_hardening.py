"""Phase 15.6 / 15.7 加固与修复的离线测试（不连数据库）。

覆盖：
  * `/db/chat_history` limit 上限（0 / 负数 / 超大 / 非法 → 1..1000）；
  * `table=sales` 必须提供 recipient，禁止跨负责人读取；
  * `set_takeover` 恢复“保首次”语义（COALESCE），且 UPDATE 不改 ai_state；
  * `insert_customer_record` 捕获 1062 视为已存在，其它异常仍 rollback + 抛出。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

import aiomysql

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from repositories import crm_write_repository as write_repo          # noqa: E402
from repositories import customer_state_repository as state_repo     # noqa: E402
from repositories.messaging import message_history_repository as history_repo  # noqa: E402
from repositories.messaging.message_history_repository import (      # noqa: E402
    MessageHistoryRepository,
)


def _run(coro):
    return asyncio.run(coro)


class FakeCursor:
    def __init__(self, rows=None, raise_on_insert=None):
        self.executed = []
        self._rows = list(rows or [])
        self._raise_on_insert = raise_on_insert
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self._raise_on_insert is not None and "INSERT" in sql.upper():
            raise self._raise_on_insert
        head = sql.lstrip().upper()
        self.rowcount = 0 if head.startswith("SELECT") else 1
        return self.rowcount

    async def fetchall(self):
        return self._rows

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


class FakeCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _patch_module(module, cursor):
    conn = FakeConnection(cursor)
    return patch.object(module, "get_db_connection", lambda: FakeCM(conn)), conn


class TestHistoryLimit(unittest.TestCase):
    def _limit(self, limit):
        cur = FakeCursor(rows=[])
        p, _ = _patch_module(history_repo, cur)
        with p:
            _run(MessageHistoryRepository().get_recent_history(
                "conversations", "861@c.us", "sam", limit))
        return cur.executed[0][1][-1]

    def test_zero_and_negative_become_one(self):
        self.assertEqual(self._limit(0), 1)
        self.assertEqual(self._limit(-5), 1)

    def test_huge_limit_is_capped(self):
        self.assertEqual(self._limit(10 ** 9), 1000)

    def test_valid_limit_is_kept(self):
        self.assertEqual(self._limit(30), 30)

    def test_invalid_limit_falls_back_to_default(self):
        self.assertEqual(self._limit(None), 30)
        self.assertEqual(self._limit("oops"), 30)


class TestSalesRecipientGuard(unittest.TestCase):
    def test_sales_without_recipient_is_rejected_before_sql(self):
        cur = FakeCursor(rows=[])
        p, _ = _patch_module(history_repo, cur)
        with p:
            with self.assertRaises(ValueError):
                _run(MessageHistoryRepository().get_recent_history(
                    "sales", "861@c.us", "", 15))
        self.assertEqual(cur.executed, [])

    def test_sales_with_recipient_filters_sql(self):
        cur = FakeCursor(rows=[{"chat": "hi"}])
        p, _ = _patch_module(history_repo, cur)
        with p:
            rows = _run(MessageHistoryRepository().get_recent_history(
                "sales", "861@c.us", "sam", 15))
        self.assertEqual(rows, [{"chat": "hi"}])
        sql, params = cur.executed[0]
        self.assertIn("FROM sales", sql)
        self.assertIn("AND recipient = %s", sql)
        self.assertEqual(params, ("861@c.us", "sam", 15))


class TestSetTakeoverFirstWins(unittest.TestCase):
    def _run_set(self, by="johnny", reason="manual"):
        cur = FakeCursor()
        p, conn = _patch_module(state_repo.db_infra, cur)
        with p:
            ok = _run(state_repo.set_takeover(
                "861@c.us", "johnny", by=by, reason=reason))
        return ok, cur, conn

    def test_existing_row_keeps_first_takeover_fields(self):
        ok, cur, conn = self._run_set(by="johnny", reason="human_message")
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("takeover_at=COALESCE(takeover_at, NOW())", sql)
        self.assertIn("takeover_by=COALESCE(takeover_by, %s)", sql)
        self.assertIn("takeover_reason=COALESCE(takeover_reason, %s)", sql)
        self.assertEqual(params, ("861@c.us", "johnny", "johnny",
                                  "human_message", "johnny", "human_message"))
        self.assertEqual(conn.commits, 1)

    def test_update_branch_does_not_change_ai_state(self):
        _ok, cur, _conn = self._run_set()
        sql, _params = cur.executed[0]
        update = sql.split("ON DUPLICATE KEY UPDATE", 1)[1]
        self.assertNotIn("ai_state", update)


class TestInsertCustomerRecordDuplicate(unittest.TestCase):
    def test_1062_is_treated_as_already_exists(self):
        cur = FakeCursor(rows=[],
                         raise_on_insert=aiomysql.IntegrityError(1062, "dup"))
        p, conn = _patch_module(write_repo, cur)
        with p:
            ok = _run(write_repo.insert_customer_record("861", "sam"))
        self.assertTrue(ok)
        self.assertEqual(conn.rollbacks, 0)
        self.assertEqual(conn.commits, 0)

    def test_other_integrity_error_still_rolls_back_and_raises(self):
        cur = FakeCursor(rows=[],
                         raise_on_insert=aiomysql.IntegrityError(1048, "bad"))
        p, conn = _patch_module(write_repo, cur)
        with p:
            with self.assertRaises(aiomysql.IntegrityError):
                _run(write_repo.insert_customer_record("861", "sam"))
        self.assertEqual(conn.rollbacks, 1)
        self.assertEqual(conn.commits, 0)


if __name__ == "__main__":
    unittest.main()


class TestApiGuards(unittest.TestCase):
    """Phase 15.6 API 层：limit 收敛与 sales 必须带 recipient。"""

    def test_sales_without_recipient_rejected(self):
        from api import dbchat
        import asyncio
        out = asyncio.run(dbchat.get_dbchat_history("861@c.us", "sales"))
        self.assertEqual(out["status"], "failed")
        self.assertIn("sales", out["message"])

    def test_limit_clamped(self):
        from api import dbchat
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        from unittest.mock import patch
        import asyncio
        seen = {}

        async def fake(self, table, phone, recipient, limit):
            seen["limit"] = limit
            return []

        with patch.object(MessageHistoryRepository, "get_recent_history", fake):
            asyncio.run(dbchat.get_dbchat_history("861@c.us", "conversations",
                                                  recipient="sam", limit=99999))
            self.assertEqual(seen["limit"], 1000)
            asyncio.run(dbchat.get_dbchat_history("861@c.us", "conversations",
                                                  recipient="sam", limit=0))
            self.assertEqual(seen["limit"], 1)
