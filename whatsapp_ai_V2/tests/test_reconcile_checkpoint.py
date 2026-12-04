"""对账检查点行为测试（离线，假 HTTP + 假 DB）。

覆盖计划 Phase 3 的门槛：
  * 拉取失败时检查点不前移；
  * 满页时保存页号，下一轮续查；
  * Provider 忽略 page 参数（重复页）时结束本窗口；
  * 短页时推进时间边界。
"""
import hashlib
import os
import sys
import unittest
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import msg_reconcile as mr  # noqa: E402


class _FakeCursor:
    async def execute(self, *a, **k):
        return None

    async def fetchall(self):
        return []

    async def fetchone(self):
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _FakeConn:
    def cursor(self, *a, **k):
        return _FakeCursor()

    async def commit(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _msgs(n, start=1, ts0=1_760_000_000):
    return [{"id": f"m{start + i}", "timestamp": ts0 + (start + i) * 60,
             "body": f"t{start + i}", "type": "chat", "fromMe": False}
            for i in range(n)]


class TestScanConversation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = []
        self.reconciled = []
        self.http_result = []
        self.local = set()

        async def fake_http(session, url, params):
            return self.http_result

        async def fake_save(instance, conversation_id, phone, recipient, **kw):
            self.saved.append(kw)

        async def fake_reconcile(session, cursor, recipient, phone, msgs, stats,
                                 not_before=None):
            self.reconciled.append([m["id"] for m in msgs])
            stats["inserted"] += len(msgs)

        async def fake_local_ids(cursor, phone, recipient, ids):
            return self.local

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def fake_conn():
            yield _FakeConn()

        self._orig = (mr._http_get, mr._save_checkpoint, mr._reconcile_chat,
                      mr._local_ids, mr.get_db_connection, mr.RATE_SLEEP)
        mr._http_get = fake_http
        mr._save_checkpoint = fake_save
        mr._reconcile_chat = fake_reconcile
        mr._local_ids = fake_local_ids
        mr.get_db_connection = fake_conn
        mr.RATE_SLEEP = 0
        self.stats = {"pages": 0, "scanned": 0, "inserted": 0, "gaps_found": 0}

    def tearDown(self):
        (mr._http_get, mr._save_checkpoint, mr._reconcile_chat,
         mr._local_ids, mr.get_db_connection, mr.RATE_SLEEP) = self._orig

    async def _run(self, checkpoint=None, page_no=1):
        cp = dict(checkpoint or {})
        if page_no > 1 and "page_no" not in cp:
            cp["page_no"] = page_no - 1
        return await mr._scan_conversation(
            None, "ethan.dai", "instance163251", "tok", "8613@c.us",
            cp, None, self.stats)

    async def test_fetch_failure_does_not_advance(self):
        self.http_result = None  # 模拟 HTTP 失败
        done = await self._run(page_no=3)
        self.assertFalse(done)
        self.assertTrue(self.saved)
        self.assertEqual(self.saved[-1]["page_no"], 2, "失败时页号必须停在上一次")
        self.assertFalse(self.saved[-1]["success"])
        self.assertEqual(self.reconciled, [])

    async def test_full_page_saves_page_for_continuation(self):
        self.http_result = _msgs(mr.LIMIT)
        done = await self._run(page_no=1)
        self.assertFalse(done, "满页说明还没扫完")
        self.assertEqual(self.saved[-1]["page_no"], 1)
        self.assertIsNotNone(self.saved[-1].get("fingerprint"))
        self.assertTrue(self.saved[-1]["success"])

    async def test_short_page_completes_window(self):
        self.http_result = _msgs(3)
        done = await self._run(page_no=1)
        self.assertTrue(done)
        self.assertEqual(self.saved[-1]["page_no"], 0)
        self.assertIsNotNone(self.saved[-1]["cursor_ts"], "完成后必须推进时间边界")

    async def test_repeated_page_means_provider_ignores_page(self):
        msgs = _msgs(10)
        fp = hashlib.sha1(
            "|".join(m["id"] for m in msgs).encode("utf-8")).hexdigest()[:40]
        done = await self._run(
            checkpoint={"page_no": 1, "last_page_fingerprint": fp}, page_no=2)
        self.assertTrue(done, "重复页应判定为已扫完，不能无限翻页")
        self.assertEqual(self.saved[-1]["page_no"], 0)

    async def test_store_failure_does_not_advance(self):
        # 写库失败（_reconcile_chat 抛错）→ 检查点不前移
        async def broken(*a, **k):
            raise RuntimeError("db down")

        mr._reconcile_chat = broken
        self.http_result = _msgs(3)
        done = await self._run(page_no=2)
        self.assertFalse(done)
        self.assertEqual(self.saved[-1]["page_no"], 1)
        self.assertFalse(self.saved[-1]["success"])

    async def test_gap_detection_counts_missing_ids(self):
        self.http_result = _msgs(5)
        self.local = {"m1", "m2", "m4"}  # 缺 m3/m5
        await self._run(page_no=1)
        self.assertEqual(self.stats["gaps_found"], 2)


class TestPauseSwitch(unittest.TestCase):
    def test_paused_by_env(self):
        old = os.environ.get("MSG_RECONCILE_PAUSED")
        try:
            os.environ["MSG_RECONCILE_PAUSED"] = "1"
            self.assertTrue(mr._paused())
            os.environ["MSG_RECONCILE_PAUSED"] = "0"
            self.assertFalse(mr._paused())
        finally:
            if old is None:
                os.environ.pop("MSG_RECONCILE_PAUSED", None)
            else:
                os.environ["MSG_RECONCILE_PAUSED"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
