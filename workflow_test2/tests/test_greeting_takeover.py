"""「业务员接手」判断：AI 自己发的开场后续不能算接手（IFP 客户因此永远收不到视频）。

锁定的事故（2026-11-29 17:13，IFP 客户 9779807973579）：
  开场白 17:10:46 → 第二句 "OMNIAI is a manufacturer…" 17:11:07（AI 发的）
  判断只看文案白名单，`I am `/名片/视频说明 都不匹配 → 判成“业务员已接手” → 跳过。
"""
import asyncio
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")

from api import greeting_autovideo as gv  # noqa: E402


class _Cur:
    def __init__(self, outbound, ai_origin_hit):
        self.outbound = outbound
        self.ai_origin_hit = ai_origin_hit
        self.calls = []

    async def execute(self, sql, params):
        self.calls.append((sql, params))

    async def fetchall(self):
        return self.outbound

    async def fetchone(self):
        return {"hit": 1} if self.ai_origin_hit else None


class TestHumanTakeover(unittest.TestCase):
    def test_ai_generated_second_line_is_not_takeover(self):
        """IFP 的第二句由模型生成，白名单匹配不到，但 outbound_origin 记着 origin='ai'。"""
        cur = _Cur(
            outbound=[{"chat": "OMNIAI is a manufacturer based in China, with our own factory…",
                       "message_time": "2026-11-29 17:11:07"}],
            ai_origin_hit=True)
        got = asyncio.run(gv._human_takeover(cur, "977@c.us", "2026-11-29 17:10:46"))
        self.assertEqual(got, "", "AI 发的开场后续不能被当成业务员接手")

    def test_unknown_message_without_ai_origin_is_takeover(self):
        cur = _Cur(
            outbound=[{"chat": "let me check the price for you", "message_time": "2026-11-29 17:11:30"}],
            ai_origin_hit=False)
        got = asyncio.run(gv._human_takeover(cur, "977@c.us", "2026-11-29 17:10:46"))
        self.assertEqual(got, "业务员已接手")

    def test_known_script_lines_are_skipped(self):
        cur = _Cur(
            outbound=[
                {"chat": "I am Sam. May I know your name?", "message_time": "x"},
                {"chat": "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/1/a.jpg", "message_time": "x"},
                {"chat": "Here are the videos to show you what we're all about", "message_time": "x"},
            ],
            ai_origin_hit=False)
        self.assertEqual(asyncio.run(gv._human_takeover(cur, "977@c.us", "2026-11-29 17:10:46")), "")

    def test_origin_query_failure_counts_as_takeover(self):
        class _Boom(_Cur):
            async def execute(self, sql, params):
                if "outbound_origin" in sql:
                    raise RuntimeError("no table")
                self.calls.append((sql, params))

        cur = _Boom(outbound=[{"chat": "some random line", "message_time": "x"}],
                    ai_origin_hit=False)
        self.assertEqual(asyncio.run(gv._human_takeover(cur, "977@c.us", "2026-11-29 17:10:46")),
                         "业务员已接手")


if __name__ == "__main__":
    unittest.main()
