"""阶段八：AI 闸门判定与可观测性测试（不连数据库）。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import ai_gate                                  # noqa: E402
from dbmysql import caozuo                               # noqa: E402
from dbmysql.repositories import customer_repository as _customer_repo  # noqa: E402


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self._row = None
        self.rowcount = 0

    async def execute(self, sql, args=None):
        handler = self.state.get("on_execute")
        if handler:
            handler(sql, args, self)

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return []


class Ctx:
    def __init__(self, cur):
        self.cur = cur

    async def __aenter__(self):
        return self.cur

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
        return Ctx(FakeCursor(self.state))


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise state["raise"]
        return Conn(state)
    return _f


class TestCounters(unittest.TestCase):
    def setUp(self):
        ai_gate.reset()

    def tearDown(self):
        ai_gate.reset()

    def test_record_and_snapshot(self):
        ai_gate.record("ai_state_off", "861@c.us", "johnny")
        ai_gate.record("ai_state_off", "862@c.us", "johnny")
        ai_gate.record("takeover", "861@c.us", "johnny")
        snap = ai_gate.snapshot()
        self.assertEqual(snap["total"], 3)
        self.assertEqual(snap["counts"]["ai_state_off"], 2)
        self.assertEqual(snap["counts"]["takeover"], 1)
        self.assertEqual(snap["last"]["ai_state_off"]["phone"], "862@c.us")

    def test_unknown_reason_bucketed_as_other(self):
        ai_gate.record("something_new")
        self.assertEqual(ai_gate.snapshot()["counts"]["other"], 1)

    def test_reset(self):
        ai_gate.record("takeover")
        ai_gate.reset()
        self.assertEqual(ai_gate.snapshot()["total"], 0)


class TestDenyReason(unittest.TestCase):
    def _run(self, phone="861@c.us", recipient="johnny", ai=1, taken=False, raise_=None):
        async def fake_ai(p, r=None):
            if raise_:
                raise raise_
            return ai

        async def fake_taken(p, r):
            if raise_:
                raise raise_
            return taken

        with patch.object(caozuo, "get_ai_state", fake_ai):
            with patch.object(caozuo, "is_taken_over", fake_taken):
                return asyncio.run(ai_gate.deny_reason(phone, recipient))

    def test_allows_when_open(self):
        self.assertEqual(self._run(), "")

    def test_no_phone(self):
        self.assertEqual(self._run(phone=""), "no_phone")

    def test_ai_off(self):
        self.assertEqual(self._run(ai=0), "ai_state_off")

    def test_ai_error_denies(self):
        self.assertEqual(self._run(raise_=RuntimeError("db")), "ai_state_off")

    def test_taken_over(self):
        self.assertEqual(self._run(taken=True), "takeover")

    def test_takeover_unknown(self):
        self.assertEqual(self._run(taken=None), "takeover_unknown")

    def test_without_recipient_skips_takeover(self):
        self.assertEqual(self._run(recipient="", ai=1), "")


class TestIsTakenOverDb(unittest.TestCase):
    def _run(self, state):
        with patch.object(_customer_repo, "db", factory(state)):
            return asyncio.run(caozuo.is_taken_over("861@c.us", "johnny"))

    def test_no_row_not_taken(self):
        self.assertFalse(self._run({}))

    def test_row_with_by_taken(self):
        self.assertTrue(self._run({
            "on_execute": lambda s, a, c: setattr(c, "_row", {"takeover_by": "johnny"})}))

    def test_row_without_by_not_taken(self):
        self.assertFalse(self._run({
            "on_execute": lambda s, a, c: setattr(c, "_row", {"takeover_by": None})}))

    def test_missing_column_is_treated_as_not_deployed(self):
        """迁移未执行（1054）时不能停掉所有 AI。"""
        self.assertFalse(self._run({"raise": RuntimeError("1054 Unknown column 'takeover_by'")}))

    def test_other_db_error_is_unknown(self):
        """真正的读失败必须返回 None（调用方拒绝）。"""
        self.assertIsNone(self._run({"raise": RuntimeError("connection lost")}))


if __name__ == "__main__":
    unittest.main()
