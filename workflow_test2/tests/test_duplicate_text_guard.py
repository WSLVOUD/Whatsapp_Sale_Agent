"""同一客户 120 秒内重复推同一段文本 → 只发一次。

锁定的事故（2026-11-29 01:26，Danola）：客户连发几条消息，n8n 并行跑了几条分支，
视频有幂等键（`/agents/video` 抑制了重复），但 “Here are the videos…” 这句说明
没有键，20 秒内被发了 3 条。
"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")

from services import unified_send_service as us  # noqa: E402


class _Cur:
    def __init__(self, hit):
        self.hit = hit
        self.queries = []

    async def execute(self, sql, params):
        self.queries.append((sql, params))

    async def fetchone(self):
        return {"hit": 1} if self.hit else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, hit):
        self.cur = _Cur(hit)

    def cursor(self, *a, **kw):
        return self.cur

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class TestDuplicateTextGuard(unittest.TestCase):
    def test_returns_true_when_same_text_found(self):
        conn = _Conn(hit=True)
        with mock.patch.object(us, "get_db_connection", lambda: conn):
            got = asyncio.run(us._recent_identical_outbound("861@c.us", "hello", 120))
        self.assertTrue(got)
        sql, params = conn.cur.queries[0]
        self.assertIn("chat_history_archive", sql)
        self.assertEqual(params[0], "861@c.us")
        self.assertEqual(params[1], "hello")

    def test_returns_false_when_nothing_found(self):
        conn = _Conn(hit=False)
        with mock.patch.object(us, "get_db_connection", lambda: conn):
            self.assertFalse(asyncio.run(us._recent_identical_outbound("861@c.us", "hello", 120)))

    def test_fails_open_on_db_error(self):
        class _Boom:
            def __call__(self):
                raise RuntimeError("db down")

        with mock.patch.object(us, "get_db_connection", _Boom()):
            self.assertFalse(asyncio.run(us._recent_identical_outbound("861@c.us", "hello", 120)),
                             "查询失败必须放行，不能把消息卡住")

    def test_human_sources_are_exempt(self):
        self.assertIn("crm_manual", us.HUMAN_SOURCES)
        self.assertIn("human", us.HUMAN_SOURCES)
        self.assertGreaterEqual(us.DUP_TEXT_WINDOW_SEC, 60)


if __name__ == "__main__":
    unittest.main()
