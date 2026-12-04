"""阶段四：人工接管状态与发送来源登记测试（不连数据库）。

对应实施计划 §5.2 / §5.3：
  * 接管状态持久化、按 (phone, recipient) 隔离、幂等、可审计
  * 接管与 AI 开关解耦
  * 读失败必须返回 None，不能当成"未接管"
  * 发送来源只信登记，不猜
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

# api.dbchat 在模块级读取邮件配置；本地 .env 不可用时需要兜底，避免导入失败。
os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

from common_func import takeover as tk                  # noqa: E402
from common_func import outbound_origin as oo           # noqa: E402
from common_func import message_origin as mo            # noqa: E402
import api.dbchat as dbchat                             # noqa: E402


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0
        self._row = None

    async def execute(self, sql, args=None):
        s = " ".join(str(sql).split())
        self.state["sql"].append((s, args))
        handler = self.state.get("on_execute")
        if handler:
            handler(s, args, self)

    async def fetchone(self):
        return self._row


class FakeCursorCtx:
    def __init__(self, cursor):
        self.cursor = cursor

    async def __aenter__(self):
        return self.cursor

    async def __aexit__(self, *a):
        return False


class FakeConn:
    def __init__(self, state):
        self.state = state
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self):
        return FakeCursorCtx(FakeCursor(self.state))

    async def commit(self):
        self.committed = True
        self.state["committed"] = True


def make_factory(state):
    def factory():
        if state.get("raise"):
            raise RuntimeError("db down")
        return FakeConn(state)
    return factory


def new_state(on_execute=None, raise_=False):
    return {"sql": [], "on_execute": on_execute, "raise": raise_, "committed": False}


class TestSetTakeover(unittest.TestCase):
    def test_creates_row_with_ai_off_and_sets_fields(self):
        state = new_state()

        def handler(sql, args, cur):
            cur.rowcount = 1

        state["on_execute"] = handler
        with patch.object(tk, "get_db_connection", make_factory(state)):
            ok = asyncio.run(tk.set_takeover("861@c.us", "Johnny", by="johnny", reason="human_initiated"))
        self.assertTrue(ok)
        joined = " | ".join(s for s, _ in state["sql"])
        self.assertIn("INSERT INTO customer_contact_states", joined)
        self.assertIn("ai_state", joined)
        self.assertIn("takeover_by = COALESCE", joined)
        self.assertIn("takeover_at = COALESCE", joined)
        self.assertTrue(state["committed"])

    def test_does_not_touch_ai_state_on_update(self):
        """接管不等于关 AI：UPDATE 语句里不能出现 ai_state。"""
        state = new_state()
        with patch.object(tk, "get_db_connection", make_factory(state)):
            asyncio.run(tk.set_takeover("861@c.us", "johnny", by="johnny"))
        updates = [s for s, _ in state["sql"] if s.startswith("UPDATE")]
        self.assertEqual(len(updates), 1)
        self.assertNotIn("ai_state", updates[0])

    def test_requires_phone_and_recipient(self):
        for phone, rec in (("", "johnny"), ("861@c.us", ""), ("", "")):
            self.assertFalse(asyncio.run(tk.set_takeover(phone, rec)))

    def test_db_failure_returns_false(self):
        state = new_state(raise_=True)
        with patch.object(tk, "get_db_connection", make_factory(state)):
            self.assertFalse(asyncio.run(tk.set_takeover("861@c.us", "johnny")))

    def test_recipient_is_canonicalized(self):
        state = new_state()
        with patch.object(tk, "get_db_connection", make_factory(state)):
            asyncio.run(tk.set_takeover("861@c.us", "  Johnny  "))
        update = [a for s, a in state["sql"] if s.startswith("UPDATE")][0]
        self.assertEqual(update[-1], "johnny")


class TestClearTakeover(unittest.TestCase):
    def test_clears_fields(self):
        state = new_state(on_execute=lambda s, a, c: setattr(c, "rowcount", 1))
        with patch.object(tk, "get_db_connection", make_factory(state)):
            self.assertTrue(asyncio.run(tk.clear_takeover("861@c.us", "johnny")))
        sql = [s for s, _ in state["sql"] if s.startswith("UPDATE")][0]
        for col in ("takeover_by = NULL", "takeover_at = NULL", "takeover_reason = NULL"):
            self.assertIn(col, sql)

    def test_no_row_returns_false(self):
        state = new_state(on_execute=lambda s, a, c: setattr(c, "rowcount", 0))
        with patch.object(tk, "get_db_connection", make_factory(state)):
            self.assertFalse(asyncio.run(tk.clear_takeover("861@c.us", "johnny")))

    def test_db_failure_returns_false(self):
        state = new_state(raise_=True)
        with patch.object(tk, "get_db_connection", make_factory(state)):
            self.assertFalse(asyncio.run(tk.clear_takeover("861@c.us", "johnny")))


class TestGetTakeover(unittest.TestCase):
    def _run(self, row, raise_=False):
        state = new_state(raise_=raise_)
        if row is not None:
            def handler(sql, args, cur):
                cur._row = row
            state["on_execute"] = handler
        with patch.object(tk, "get_db_connection", make_factory(state)):
            return asyncio.run(tk.get_takeover("861@c.us", "johnny"))

    def test_no_row_is_empty_dict(self):
        self.assertEqual(self._run(None), {})

    def test_dict_row(self):
        r = self._run({"takeover_by": "johnny", "takeover_at": "2026-11-13 10:00:00",
                       "takeover_reason": "human_initiated"})
        self.assertEqual(r["by"], "johnny")
        self.assertEqual(r["reason"], "human_initiated")

    def test_tuple_row(self):
        r = self._run(("johnny", "2026-11-13 10:00:00", None))
        self.assertEqual(r["by"], "johnny")
        self.assertEqual(r["reason"], "")

    def test_row_without_by_is_empty(self):
        self.assertEqual(self._run({"takeover_by": None}), {})

    def test_db_error_returns_none(self):
        self.assertIsNone(self._run(None, raise_=True))

    def test_is_taken_over_three_states(self):
        with patch.object(tk, "get_takeover", lambda *a, **k: _async({"by": "johnny"})):
            self.assertTrue(asyncio.run(tk.is_taken_over("861@c.us", "johnny")))
        with patch.object(tk, "get_takeover", lambda *a, **k: _async({})):
            self.assertFalse(asyncio.run(tk.is_taken_over("861@c.us", "johnny")))
        with patch.object(tk, "get_takeover", lambda *a, **k: _async(None)):
            self.assertIsNone(asyncio.run(tk.is_taken_over("861@c.us", "johnny")))


async def _async(value):
    return value


class TestOutboundOrigin(unittest.TestCase):
    def test_record_rejects_invalid_origin(self):
        for bad in ("", "banana", None):
            self.assertFalse(asyncio.run(oo.record("m1", "861@c.us", "johnny", bad)))

    def test_record_requires_msgid(self):
        self.assertFalse(asyncio.run(oo.record("", "861@c.us", "johnny", "ai")))

    def test_record_uses_on_duplicate_not_values(self):
        """MySQL 8 已弃用 VALUES() 写法，必须用参数。"""
        state = new_state()
        with patch.object(oo, "get_db_connection", make_factory(state)):
            self.assertTrue(asyncio.run(oo.record("m1", "861@c.us", "Johnny", "AI")))
        sql, args = state["sql"][0]
        self.assertIn("ON DUPLICATE KEY UPDATE origin = %s", sql)
        self.assertNotIn("VALUES(origin)", sql)
        self.assertEqual(args[-1], mo.AI)
        self.assertEqual(args[1], "861@c.us")
        self.assertEqual(args[2], "johnny")

    def test_record_truncates_long_msgid(self):
        state = new_state()
        with patch.object(oo, "get_db_connection", make_factory(state)):
            asyncio.run(oo.record("x" * 300, "861@c.us", "johnny", "ai"))
        self.assertEqual(len(state["sql"][0][1][0]), oo.MAX_MSGID_LEN)

    def test_record_db_failure_returns_false(self):
        state = new_state(raise_=True)
        with patch.object(oo, "get_db_connection", make_factory(state)):
            self.assertFalse(asyncio.run(oo.record("m1", "861@c.us", "johnny", "ai")))

    def test_resolve_returns_origin(self):
        state = new_state()
        with patch.object(oo, "get_db_connection", make_factory(state)):
            with patch.object(oo, "get_db_connection", make_factory(state)):
                # 先设置 handler
                state["on_execute"] = lambda s, a, c: setattr(c, "_row", {"origin": "ai"})
                self.assertEqual(asyncio.run(oo.resolve("m1")), mo.AI)

    def test_resolve_unknown_returns_empty(self):
        state = new_state()
        with patch.object(oo, "get_db_connection", make_factory(state)):
            self.assertEqual(asyncio.run(oo.resolve("nope")), "")

    def test_resolve_error_returns_empty(self):
        state = new_state(raise_=True)
        with patch.object(oo, "get_db_connection", make_factory(state)):
            self.assertEqual(asyncio.run(oo.resolve("m1")), "")


class TestMaybeMarkTakeover(unittest.TestCase):
    """入库入口只在来源明确为 human 时写接管标记。"""

    def _run(self, origin, phone="861@c.us", recipient="johnny", result=True):
        calls = []

        async def fake_set(phone, recipient, *, by="", reason=""):
            calls.append({"phone": phone, "recipient": recipient,
                          "by": by, "reason": reason})
            return result

        with patch.object(tk, "set_takeover", fake_set):
            ok = asyncio.run(dbchat._maybe_mark_takeover(origin, phone, recipient))
        return ok, calls

    def test_human_marks_takeover(self):
        ok, calls = self._run(mo.HUMAN)
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["reason"], tk.REASON_HUMAN_MESSAGE)
        self.assertEqual(calls[0]["by"], "Johnny")

    def test_ai_does_not_mark(self):
        for origin in (mo.AI, mo.OUTBOUND_UNRESOLVED, mo.UNRESOLVED,
                       mo.CUSTOMER, mo.SYSTEM, ""):
            ok, calls = self._run(origin)
            self.assertFalse(ok, f"{origin} 不应写接管")
            self.assertEqual(calls, [], f"{origin} 不应写接管")

    def test_missing_keys_do_not_mark(self):
        for phone, rec in (("", "johnny"), ("861@c.us", "")):
            ok, calls = self._run(mo.HUMAN, phone=phone, recipient=rec)
            self.assertFalse(ok)
            self.assertEqual(calls, [])

    def test_failure_propagates_false(self):
        ok, calls = self._run(mo.HUMAN, result=False)
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
