"""Phase 35 · 首次建联负责人不再因 customers 尚未同步而为空。"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.repositories import agent_repository  # noqa: E402


class _Cur:
    def __init__(self, results):
        self._results = list(results)
        self.sql = []

    async def execute(self, sql, params):
        self.sql.append(sql)

    async def fetchone(self):
        return self._results.pop(0) if self._results else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, results):
        self.cur = _Cur(results)

    def cursor(self, *a, **kw):
        return self.cur

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class TestCustomerRecipientFallback(unittest.TestCase):
    def _run(self, results):
        conn = _Conn(results)

        def fake_get_db():
            return conn

        with mock.patch.object(agent_repository, "get_db_connection", fake_get_db):
            return asyncio.run(agent_repository.customer_recipient("1@lid")), conn

    def test_customers_first(self):
        who, conn = self._run([{"recipient": "elian.zhu"}])
        self.assertEqual(who, "elian.zhu")

    def test_falls_back_to_archive_when_customers_missing(self):
        who, conn = self._run([None, {"recipient": "sam"}])
        self.assertEqual(who, "sam")
        self.assertTrue(any("chat_history_archive" in s for s in conn.cur.sql))

    def test_falls_back_to_conversations(self):
        who, conn = self._run([None, None, {"recipient": "sam"}])
        self.assertEqual(who, "sam")
        self.assertTrue(any("conversations" in s for s in conn.cur.sql))


if __name__ == "__main__":
    unittest.main()
