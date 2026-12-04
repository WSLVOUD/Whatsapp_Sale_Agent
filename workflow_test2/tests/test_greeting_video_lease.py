"""开场视频调度器：重启后必须等上一个进程的租约过期再接管（不能永久退出）。

锁定的事故（2026-11-27 18:04）：6003 重启后，上一个进程的
`greeting_autovideo` 租约还没过期（TTL 300s），新进程 `if not owner: return`
直接永久退出 → 之后所有「开场白 2 分钟没回复自动发案例视频」全部不再触发。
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


class TestGreetingVideoLease(unittest.TestCase):
    def test_waits_until_lease_is_acquired(self):
        calls = []

        async def fake_acquire():
            calls.append(1)
            return "" if len(calls) < 3 else "owner-ok"

        slept = []

        async def fake_sleep(sec):
            slept.append(sec)

        owner = asyncio.run(gv._ensure_lease(fake_acquire, fake_sleep, retry_seconds=5))
        self.assertEqual(owner, "owner-ok")
        self.assertEqual(len(calls), 3, "前两次抢不到要继续等，不能退出")
        self.assertEqual(slept, [5, 5], "每次等待 5 秒")

    def test_first_try_success_does_not_sleep(self):
        slept = []

        async def fake_acquire():
            return "owner-first"

        async def fake_sleep(sec):
            slept.append(sec)

        owner = asyncio.run(gv._ensure_lease(fake_acquire, fake_sleep))
        self.assertEqual(owner, "owner-first")
        self.assertEqual(slept, [])


if __name__ == "__main__":
    unittest.main()
