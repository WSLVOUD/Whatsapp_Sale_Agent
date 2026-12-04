"""「业务员主动发起」判定与标记的测试（不连数据库）。"""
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

import api.client as client    # noqa: E402
import api.dbchat as dbchat     # noqa: E402


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self._row = None

    async def execute(self, sql, args=None):
        self.state["sql"].append((" ".join(str(sql).split()), args))
        if "COUNT(*)" in str(sql):
            self._row = self.state.get("row", (0,))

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


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise RuntimeError("db down")
        return Conn(state)
    return _f


class TestCustomerMsgCount(unittest.TestCase):
    def _run(self, count=0, raise_=False, **kw):
        from repositories.messaging.message_repository import MessageRepository

        async def fake_count(self, phone, recipient=""):
            if raise_:
                raise RuntimeError("db down")
            return count

        with patch.object(MessageRepository, "count_user_messages", fake_count):
            return asyncio.run(dbchat.customer_msg_count(**kw))

    def test_zero_means_human_initiated(self):
        r = self._run(count=0, phone="861@c.us", recipient="johnny")
        self.assertEqual(r["count"], 0)

    def test_nonzero_means_customer_spoke_first(self):
        r = self._run(count=5, phone="861@c.us", recipient="johnny")
        self.assertEqual(r["count"], 5)

    def test_db_error_returns_minus_one_not_zero(self):
        """失败必须返回 -1：返回 0 会把普通会话误判成人工发起。"""
        r = self._run(raise_=True, phone="861@c.us", recipient="johnny")
        self.assertEqual(r["count"], -1)
        self.assertIn("error", r)

    def test_missing_phone(self):
        r = asyncio.run(dbchat.customer_msg_count(phone="", recipient="johnny"))
        self.assertEqual(r["count"], -1)

    def test_query_scoped_by_recipient_and_user_role(self):
        from repositories.messaging.message_repository import MessageRepository
        calls = {}

        async def fake(self, phone, recipient=""):
            calls["args"] = (phone, recipient)
            return 1

        with patch.object(MessageRepository, "count_user_messages", fake):
            asyncio.run(dbchat.customer_msg_count(phone="861@c.us", recipient="johnny"))
        self.assertEqual(calls["args"], ("861@c.us", "johnny"))
        # role='user' 的过滤已迁到 Repository，由 repo_layer 测试覆盖


class TestHumanInitiated(unittest.TestCase):
    def _run(self, ok=True, took=True, recipient="johnny", author="1:2@lid"):
        calls = {"ai": [], "takeover": []}

        async def fake_ai(phone, enabled, recipient=None):
            calls["ai"].append((phone, enabled, recipient))
            return ok

        async def fake_take(phone, rec, *, by="", reason=""):
            calls["takeover"].append((phone, rec, by, reason))
            return took

        with patch.object(client, "set_ai_state", fake_ai):
            with patch.object(client, "_set_takeover", fake_take):
                r = asyncio.run(client.human_initiated(
                    ChatID="861@c.us", recipient=recipient, author=author))
        return r, calls

    def test_marks_ai_off_and_takeover(self):
        r, calls = self._run()
        self.assertEqual(r["state"], "sucess")
        self.assertTrue(r["takeover"])
        self.assertEqual(calls["ai"], [("861@c.us", 0, "johnny")])
        self.assertEqual(len(calls["takeover"]), 1)
        self.assertEqual(calls["takeover"][0][3], "human_initiated")

    def test_failure_does_not_mark_takeover(self):
        r, calls = self._run(ok=False)
        self.assertEqual(r["state"], "failed")
        self.assertFalse(r["takeover"])
        self.assertEqual(calls["takeover"], [])

    def test_without_recipient_no_takeover(self):
        r, calls = self._run(recipient="")
        self.assertFalse(r["takeover"])
        self.assertEqual(calls["takeover"], [])

    def test_without_author_is_skipped(self):
        """自动问候/平台群发也是 API 发送（author 空），不能判成人工发起。"""
        r, calls = self._run(author="")
        self.assertEqual(r["state"], "skipped")
        self.assertEqual(calls["ai"], [])
        self.assertEqual(calls["takeover"], [])


if __name__ == "__main__":
    unittest.main()
