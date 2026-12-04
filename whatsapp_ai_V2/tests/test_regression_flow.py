"""阶段十：跨模块回归（不连数据库）。

覆盖实施计划 §七 中可离线自动化的链路：
  * 业务员主动发起 → 写入接管 → AI 闸门拒绝
  * 解除接管 → 闸门放行
  * AI 关闭 → 拒绝；读接管失败 → 拒绝；迁移未执行 → 放行
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

from common_func import takeover as tk           # noqa: E402
from common_func import message_origin as mo     # noqa: E402
import api.client as client                      # noqa: E402


class FakeCursor:
    """一个极简的内存表：只认 takeover 相关的三条 SQL。"""

    def __init__(self, state):
        self.state = state
        self.rowcount = 0
        self._row = None

    async def execute(self, sql, args=None):
        s = " ".join(str(sql).split())
        args = args or ()
        st = self.state
        if s.startswith("SELECT takeover_by"):
            self._row = dict(st["row"]) if st["row"] else None
            return
        if s.startswith("INSERT INTO customer_contact_states"):
            if st["row"] is None:
                st["row"] = {"takeover_by": None, "takeover_at": None,
                             "takeover_reason": None}
            self.rowcount = 1
            return
        if "takeover_by = COALESCE" in s:
            if st["row"] is None:
                st["row"] = {"takeover_by": None, "takeover_at": None,
                             "takeover_reason": None}
            if not st["row"]["takeover_by"]:
                st["row"]["takeover_by"] = args[0]
                st["row"]["takeover_at"] = "2026-11-13 10:00:00"
                st["row"]["takeover_reason"] = args[1]
            self.rowcount = 1
            return
        if "takeover_by = NULL" in s:
            if st["row"]:
                st["row"] = {"takeover_by": None, "takeover_at": None,
                             "takeover_reason": None}
                self.rowcount = 1
            else:
                self.rowcount = 0
            return
        self.rowcount = 0

    async def fetchone(self):
        return self._row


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
        return Ctx(FakeCursor(self.state))

    async def commit(self):
        pass


def make_factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise state["raise"]
        return Conn(state)
    return _f


class TestTakeoverToGate(unittest.TestCase):
    """从「业务员主动发送」到「AI 闸门拒绝」的完整链路。"""

    def setUp(self):
        self.state = {"row": None, "raise": None}
        self.patches = [
            patch.object(tk, "get_db_connection", make_factory(self.state)),
            patch.object(client, "get_ai_state", self._ai_on),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    @staticmethod
    async def _ai_on(phone, recipient=None):
        return 1

    def _gate(self):
        return asyncio.run(client.can_ai(phone_number="861@c.us", recipient="johnny"))

    def test_human_initiated_blocks_ai(self):
        ok = asyncio.run(tk.set_takeover(
            "861@c.us", "johnny", by="johnny", reason=tk.REASON_HUMAN_INITIATED))
        self.assertTrue(ok)
        r = self._gate()
        self.assertFalse(r["allow"])
        self.assertEqual(r["reason"], "takeover")

    def test_clearing_takeover_reopens_ai(self):
        asyncio.run(tk.set_takeover("861@c.us", "johnny", by="johnny"))
        self.assertEqual(self._gate()["reason"], "takeover")
        asyncio.run(tk.clear_takeover("861@c.us", "johnny"))
        r = self._gate()
        self.assertTrue(r["allow"])
        self.assertEqual(r["reason"], "ok")

    def test_set_takeover_is_idempotent(self):
        asyncio.run(tk.set_takeover("861@c.us", "johnny", by="johnny"))
        first = self.state["row"]["takeover_at"]
        asyncio.run(tk.set_takeover("861@c.us", "johnny", by="someone_else"))
        self.assertEqual(self.state["row"]["takeover_at"], first)
        self.assertEqual(self.state["row"]["takeover_by"], "johnny")

    def test_db_error_denies(self):
        self.state["raise"] = RuntimeError("connection lost")
        r = self._gate()
        self.assertFalse(r["allow"])
        self.assertEqual(r["reason"], "takeover_unknown")

    def test_missing_column_does_not_stop_everyone(self):
        """迁移未执行时（1054）不能把所有 AI 停掉。"""
        self.state["raise"] = RuntimeError("1054 Unknown column 'takeover_by'")
        r = self._gate()
        self.assertTrue(r["allow"])

    def test_ai_off_wins_over_takeover(self):
        asyncio.run(tk.set_takeover("861@c.us", "johnny", by="johnny"))
        with patch.object(client, "get_ai_state", self._ai_off):
            r = self._gate()
        self.assertEqual(r["reason"], "ai_state_off")

    @staticmethod
    async def _ai_off(phone, recipient=None):
        return 0


class TestOriginGuard(unittest.TestCase):
    """人工来源才允许写接管。"""

    def test_customer_never_marks_takeover(self):
        from api import dbchat
        calls = []

        async def fake_set(*a, **k):
            calls.append(a)
            return True

        with patch.object(tk, "set_takeover", fake_set):
            ok = asyncio.run(dbchat._maybe_mark_takeover(
                mo.CUSTOMER, "861@c.us", "johnny"))
        self.assertFalse(ok)
        self.assertEqual(calls, [])

    def test_unresolved_never_marks_takeover(self):
        from api import dbchat

        async def fake_set(*a, **k):
            raise AssertionError("不应调用")

        with patch.object(tk, "set_takeover", fake_set):
            self.assertFalse(asyncio.run(dbchat._maybe_mark_takeover(
                mo.OUTBOUND_UNRESOLVED, "861@c.us", "johnny")))


if __name__ == "__main__":
    unittest.main()
