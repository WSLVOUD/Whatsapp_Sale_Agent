"""媒体/开场视频发送前的闸门。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import api.myteam as mt                      # noqa: E402
import agent_runtime.executor as rt
import agent_runtime.media as rmedia          # noqa: E402
import api.greeting_autovideo as ga          # noqa: E402
from dbmysql import caozuo                   # noqa: E402
from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS  # noqa: E402


class TestMediaGate(unittest.TestCase):
    def test_gate_media_deny_returns_skipped(self):
        async def fake_deny(phone, recipient):
            return "takeover"

        with patch.object(rmedia, "_ai_gate_deny_reason", fake_deny):
            r = asyncio.run(rmedia._gate_media("861@c.us", "johnny"))
        self.assertEqual(r["state"], "skipped")
        self.assertEqual(r["reason"], "takeover")

    def test_gate_media_allow_returns_none(self):
        async def fake_deny(phone, recipient):
            return ""

        with patch.object(rmedia, "_ai_gate_deny_reason", fake_deny):
            self.assertIsNone(asyncio.run(rmedia._gate_media("861@c.us", "johnny")))

    def test_unknown_recipient_fails_open(self):
        """归属解析不到时放行：不能因为映射缺失把正常消息卡死。"""
        async def boom(phone, recipient):
            raise AssertionError("归属未知时不应查状态")

        with patch.object(rmedia, "_ai_gate_deny_reason", boom):
            self.assertIsNone(asyncio.run(rmedia._gate_media("861@c.us", "")))
            self.assertIsNone(asyncio.run(rmedia._gate_media("861@c.us", "", "inst-unknown")))

    def test_video_endpoint_stops_on_takeover(self):
        inst = next(iter(CASE_VIDEO_ACCOUNTS.values()))["instance_id"]

        async def fake_deny(phone, recipient):
            return "takeover"

        def boom(*a, **k):
            raise AssertionError("被接管时不应发送视频")

        with patch.object(rmedia, "_ai_gate_deny_reason", fake_deny), \
                patch.object(rmedia, "MessageSendService", boom):
            r = asyncio.run(rmedia.impl_send_case_video("861@c.us", inst, "token"))
        self.assertEqual(r["state"], "skipped")


class FakeCur:
    async def execute(self, sql, args=None):
        self._sql = str(sql)

    async def fetchone(self):
        if "FROM customers" in self._sql:
            return {"recipient": "johnny"}
        return None

    async def fetchall(self):
        return []


class Ctx:
    def __init__(self, c):
        self.c = c

    async def __aenter__(self):
        return self.c

    async def __aexit__(self, *a):
        return False


class Conn:
    def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return Ctx(FakeCur())


class TestGreetingGate(unittest.TestCase):
    def test_skips_when_ai_off(self):
        async def fake_state(phone, recipient):
            return 0

        def boom(*a, **k):
            raise AssertionError("AI 关闭时不应发送开场视频")

        with patch.object(ga, "get_db_connection", lambda: Conn()), \
                patch.object(caozuo, "get_ai_state", fake_state), \
                patch.object(ga, "_account", boom):
            asyncio.run(ga._handle("861@c.us", __import__("datetime").datetime.now()))
        self.assertNotIn("861@c.us", ga._inflight)


if __name__ == "__main__":
    unittest.main()
