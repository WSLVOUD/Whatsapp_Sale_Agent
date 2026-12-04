"""阶段七前置：/client/can_ai 闸门接口测试（不连数据库）。

这个接口是 n8n 调用 AI 前唯一需要的新节点。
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

import api.client as client  # noqa: E402
import api.dbchat as dbchat   # noqa: E402
from common_func import gate_stats  # noqa: E402


def run(phone="861@c.us", recipient="johnny", ai_state=1, taken=False):
    async def fake_ai_state(p, r):
        return ai_state

    async def fake_taken(p, r):
        return taken

    with patch.object(client, "get_ai_state", fake_ai_state):
        with patch.object(client, "_is_taken_over", fake_taken):
            return asyncio.run(client.can_ai(phone_number=phone, recipient=recipient))


class TestCanAi(unittest.TestCase):
    def test_allows_when_open_and_not_taken_over(self):
        r = run()
        self.assertTrue(r["allow"])
        self.assertEqual(r["reason"], "ok")

    def test_denies_without_recipient(self):
        r = run(recipient="")
        self.assertFalse(r["allow"])
        self.assertEqual(r["reason"], "no_recipient")

    def test_missing_params_return_deny_not_422(self):
        """缺参数必须返回 allow=false，不能 422——否则 n8n 工作流会中断。"""
        r = run(phone="", recipient="")
        self.assertFalse(r["allow"])
        self.assertIn(r["reason"], ("no_identity", "no_recipient"))

    def test_denies_without_phone(self):
        r = run(phone="")
        self.assertFalse(r["allow"])
        self.assertIn(r["reason"], ("no_identity", "no_recipient"))

    def test_denies_when_ai_off(self):
        r = run(ai_state=0)
        self.assertFalse(r["allow"])
        self.assertEqual(r["reason"], "ai_state_off")
        self.assertEqual(r["ai_state"], 0)

    def test_denies_when_taken_over(self):
        r = run(taken=True)
        self.assertFalse(r["allow"])
        self.assertEqual(r["reason"], "takeover")

    def test_denies_when_takeover_unknown(self):
        r = run(taken=None)
        self.assertFalse(r["allow"])
        self.assertEqual(r["reason"], "takeover_unknown")

    def test_recipient_is_normalized(self):
        r = run(recipient="  Johnny ")
        self.assertEqual(r["recipient"], "johnny")
        self.assertTrue(r["allow"])


class TestGateStats(unittest.TestCase):
    def setUp(self):
        gate_stats.reset()

    def tearDown(self):
        gate_stats.reset()

    def test_records_allow_and_deny(self):
        run()                    # allow
        run(ai_state=0)          # ai_state_off
        run(taken=True)          # takeover
        snap = gate_stats.snapshot()
        self.assertEqual(snap["total"], 3)
        self.assertEqual(snap["allowed"], 1)
        self.assertEqual(snap["denied"], 2)
        self.assertEqual(snap["counts"]["ok"], 1)
        self.assertEqual(snap["counts"]["ai_state_off"], 1)
        self.assertEqual(snap["counts"]["takeover"], 1)

    def test_endpoint_returns_snapshot(self):
        run()
        snap = asyncio.run(client.ai_stats())
        self.assertEqual(snap["total"], 1)
        self.assertEqual(snap["allowed"], 1)


class TestOutboundOriginEndpoint(unittest.TestCase):
    """n8n 登记 AI/人工发送来源的入口。"""

    def _run(self, **kw):
        calls = []

        async def fake_record(msgid, phone, recipient, origin):
            calls.append((msgid, phone, recipient, origin))
            return True

        from common_func import outbound_origin as oo
        with patch.object(oo, "record", fake_record):
            r = asyncio.run(dbchat.record_outbound_origin(**kw))
        return r, calls

    def test_accepts_ai(self):
        r, calls = self._run(msgid="m1", phone="861@c.us", recipient="johnny", origin="ai")
        self.assertTrue(r["ok"])
        self.assertEqual(calls, [("m1", "861@c.us", "johnny", "ai")])

    def test_rejects_customer_origin(self):
        for bad in ("customer", "system", "", "banana"):
            r, calls = self._run(msgid="m1", phone="861@c.us", recipient="johnny", origin=bad)
            self.assertFalse(r["ok"])
            self.assertEqual(r["reason"], "invalid_origin")
            self.assertEqual(calls, [])

    def test_requires_all_params(self):
        for kw in ({"phone": "861@c.us", "recipient": "johnny", "origin": "ai"},
                   {"msgid": "m1", "recipient": "johnny", "origin": "ai"},
                   {"msgid": "m1", "phone": "861@c.us", "origin": "ai"}):
            r, calls = self._run(**kw)
            self.assertFalse(r["ok"])
            self.assertEqual(r["reason"], "missing_param")
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
