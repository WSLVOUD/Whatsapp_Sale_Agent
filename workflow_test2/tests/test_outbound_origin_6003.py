"""阶段八：6003 发送来源登记测试（不连数据库）。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbound_origin as oo  # noqa: E402


class Cursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0

    async def execute(self, sql, args=None):
        self.state["sql"].append((" ".join(str(sql).split()), args))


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

    async def commit(self):
        self.state["committed"] = True


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise RuntimeError("db down")
        return Conn(state)
    return _f


def new_state():
    return {"sql": [], "committed": False}


class TestRecord(unittest.TestCase):
    def _run(self, *args, raise_=False):
        state = new_state()
        state["raise"] = raise_
        with patch.object(oo, "get_db_connection", factory(state)):
            ok = asyncio.run(oo.record(*args))
        return ok, state

    def test_records_ai(self):
        ok, state = self._run("m1", "861@c.us", "Johnny", "ai")
        self.assertTrue(ok)
        sql, args = state["sql"][0]
        self.assertIn("ON DUPLICATE KEY UPDATE origin = %s", sql)
        self.assertEqual(args[0], "m1")
        self.assertEqual(args[2], "johnny")
        self.assertEqual(args[3], "ai")
        self.assertTrue(state["committed"])

    def test_rejects_customer_origin(self):
        ok, state = self._run("m1", "861@c.us", "johnny", "customer")
        self.assertFalse(ok)
        self.assertEqual(state["sql"], [])

    def test_requires_msgid(self):
        ok, _ = self._run("", "861@c.us", "johnny", "ai")
        self.assertFalse(ok)

    def test_truncates_long_msgid(self):
        ok, state = self._run("x" * 300, "861@c.us", "johnny", "ai")
        self.assertTrue(ok)
        self.assertEqual(len(state["sql"][0][1][0]), oo.MAX_MSGID_LEN)

    def test_db_failure_is_non_fatal(self):
        ok, _ = self._run("m1", "861@c.us", "johnny", "ai", raise_=True)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
