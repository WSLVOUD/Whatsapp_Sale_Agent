"""阶段九：负责业务员只读接口测试（不连数据库）。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import follow_system as fs  # noqa: E402
from dbmysql import caozuo           # noqa: E402
from dbmysql.repositories import customer_owner_repository as owner_repo  # noqa: E402


class Cursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0

    async def execute(self, sql, args=None):
        self.state["sql"].append((" ".join(str(sql).split()), args))

    async def fetchall(self):
        return self.state.get("rows", [])

    async def fetchone(self):
        return None


class Ctx:
    def __init__(self, c):
        self.c = c

    async def __aenter__(self):
        return self.c

    async def __aexit__(self, *a):
        return False


class Conn:
    def __init__(self, state):
        self.state = state

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return Ctx(Cursor(self.state))


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise RuntimeError("db down")
        return Conn(state)
    return _f


class TestReadOwner(unittest.TestCase):
    def _run(self, rows=None, raise_=False, takeover=None):
        state = {"sql": [], "rows": rows or [], "raise": raise_}

        async def fake_takeover(phone, recipient):
            return takeover

        with patch.object(owner_repo, "get_db_connection", factory(state)):
            with patch.object(caozuo, "get_takeover", fake_takeover):
                return asyncio.run(fs.read_owner(phone="861@c.us"))

    def test_single_owner(self):
        r = self._run([("johnny",)])
        self.assertEqual(r["state"], "success")
        self.assertEqual(r["recipient"], "johnny")
        self.assertEqual(r["recipients"], ["johnny"])

    def test_multiple_owners_not_guessed(self):
        r = self._run([("johnny",), ("elian.zhu",)])
        self.assertEqual(r["recipient"], "")
        self.assertEqual(r["recipients"], ["johnny", "elian.zhu"])

    def test_no_owner(self):
        r = self._run([])
        self.assertEqual(r["recipient"], "")
        self.assertEqual(r["recipients"], [])

    def test_db_error_returns_failed(self):
        r = self._run(raise_=True)
        self.assertEqual(r["state"], "failed")

    def test_query_is_read_only(self):
        state = {"sql": [], "rows": [("johnny",)], "raise": False}

        async def fake_takeover(phone, recipient):
            return {}

        with patch.object(owner_repo, "get_db_connection", factory(state)):
            with patch.object(caozuo, "get_takeover", fake_takeover):
                asyncio.run(fs.read_owner(phone="861@c.us"))
        sql = state["sql"][0][0]
        self.assertTrue(sql.startswith("SELECT"))
        self.assertIn("DISTINCT recipient", sql)

    def test_single_owner_takeover_exposed(self):
        r = self._run([("johnny",)],
                      takeover={"by": "johnny", "at": "2026-11-13 10:00:00",
                                "reason": "human_initiated"})
        self.assertEqual(r["takeover"]["by"], "johnny")
        self.assertEqual(r["takeovers"]["johnny"]["reason"], "human_initiated")

    def test_no_takeover_is_null(self):
        r = self._run([("johnny",)], takeover={})
        self.assertIsNone(r["takeover"])
        self.assertEqual(r["takeovers"], {})

    def test_multi_owner_takeover_map(self):
        r = self._run([("johnny",), ("elian.zhu",)],
                      takeover={"by": "johnny", "at": "", "reason": ""})
        self.assertIsNone(r["takeover"], "多负责人时不挑单个")
        self.assertIn("johnny", r["takeovers"])


if __name__ == "__main__":
    unittest.main()
