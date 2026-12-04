"""Phase 36 · 工作台客户列表：公海状态必须压过「按业务员」的旧状态。

背景：列表状态取 `COALESCE(cs.state_follow, c.state_follow)`。客户掉进公海后，
自动掉落脚本/历史数据可能留下 `cs.state_follow`，导致客户仍留在原业务员页签里，
点「掉落公海」看起来不成功。这里锁定 SQL 的读取守卫。
"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.repositories import customer_repository as repo  # noqa: E402

GUARD = "CASE WHEN c.state_follow = 4 THEN NULL ELSE cs.state_follow END"


class FakeCursor:
    def __init__(self):
        self.executed = []
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        return 0

    async def fetchall(self):
        return []

    async def fetchone(self):
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self, *a, **k):
        return self._cursor


class FakeCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


class TestPublicSeaWinsOverRecipientState(unittest.TestCase):
    def _run(self, state):
        cur = FakeCursor()
        cm = FakeCM(FakeConn(cur))
        with mock.patch.object(repo, "db", lambda: cm):
            asyncio.run(repo.get_customer_by_sales("ethan.dai", state))
        return cur.executed

    def test_state_tab_query_guards_public_sea(self):
        executed = self._run(1)
        sql = executed[0][0]
        self.assertEqual(sql.count(GUARD), 2,
                         "SELECT 和 WHERE 都必须让公海状态优先")
        self.assertIn("COALESCE(" + GUARD + ", c.state_follow) = %s", sql)

    def test_public_sea_query_also_returns_guarded_state(self):
        executed = self._run(4)
        self.assertIn(GUARD, executed[0][0])


if __name__ == "__main__":
    unittest.main()
