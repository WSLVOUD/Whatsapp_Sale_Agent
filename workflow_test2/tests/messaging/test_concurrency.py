"""Phase 15.2/15.3 · 6003 Outbox 并发消费与 fencing（纯离线）。

Fake DB 在 `_claim` 的 SELECT 内原子占用行，近似
`SELECT ... FOR UPDATE SKIP LOCKED`；状态写回按 claim_version 做 fencing。
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox           # noqa: E402
from dbmysql import outbox_worker as worker  # noqa: E402
from services import outbox_service  # noqa: E402

from . import fakes                  # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


async def enqueue(text="hello", action="biz-1"):
    return await outbox_service.begin(
        "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
        {"text": text, "source": "crm_manual"},
        business_action_id=action, dispatch="worker")


class ConcurrencyTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.provider = fakes.FakeProvider()
        self._patcher = fakes.patch_outbox(self.db, self.provider)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)


class TestOutboxClaimConcurrency(ConcurrencyTestBase):
    async def test_two_workers_cannot_claim_same_row(self):
        await enqueue()
        results = await asyncio.gather(*[worker._claim() for _ in range(5)])
        claimed = [r for r in results if r is not None]
        self.assertEqual(len(claimed), 1, "同一行只能被一个 worker 领取")
        self.assertEqual(claimed[0]["id"], 1)

    async def test_concurrent_process_once_sends_once(self):
        await enqueue()
        results = await asyncio.gather(*[worker.process_once() for _ in range(5)])
        self.assertEqual(results.count(True), 1)
        self.assertEqual(len(self.provider.calls), 1)

    async def test_concurrent_multiple_rows_all_accepted(self):
        for i in range(5):
            await enqueue(text=f"m{i}", action=f"biz-{i}")
        results = await asyncio.gather(*[worker.process_once() for _ in range(5)])
        self.assertEqual(results.count(True), 5)
        self.assertEqual(len(self.provider.calls), 5)
        self.assertEqual({r["status"] for r in self.db.outbox.values()},
                         {outbox.STATUS_ACCEPTED})
        self.assertEqual(len({r["provider_msg_id"] for r in self.db.outbox.values()}), 1,
                         "FakeProvider 固定返回同一 id；这里只验证每条都被写回")

    async def test_duplicate_claim_while_sending_is_rejected(self):
        await enqueue()
        self.assertIsNotNone(await worker._claim())
        self.assertIsNone(await worker._claim())


class TestOutboxFencing(ConcurrencyTestBase):
    async def test_stale_worker_cannot_overwrite_after_retry(self):
        prep = await enqueue()
        oid = prep["oid"]
        first = await worker._claim()
        token1 = int(first["claim_version"])
        self.assertTrue(await outbox.mark_retry_wait(oid, 30, "HTTP 429",
                                                     claim_version=token1))
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_RETRY_WAIT)

        self.db.outbox[oid]["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        second = await worker._claim()
        token2 = int(second["claim_version"])
        self.assertEqual(token2, token1 + 1, "每次领取 claim_version 必须递增")

        stale = await outbox.mark(oid, outbox.STATUS_ACCEPTED, "stale-pid",
                                  claim_version=token1)
        self.assertFalse(stale, "旧 worker 的写回必须被 fencing 拒绝")
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_SENDING)

        fresh = await outbox.mark(oid, outbox.STATUS_ACCEPTED, "fresh-pid",
                                  claim_version=token2)
        self.assertTrue(fresh)
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(self.db.outbox[oid]["provider_msg_id"], "fresh-pid")

    async def test_stale_worker_cannot_overwrite_after_reaper(self):
        prep = await enqueue()
        oid = prep["oid"]
        claimed = await worker._claim()
        token = int(claimed["claim_version"])
        self.db.outbox[oid]["lease_until"] = datetime.now() - timedelta(
            seconds=worker.REAPER_GRACE_SECONDS + 1)
        self.assertEqual(await worker.reap_expired(), 1)
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_UNKNOWN)

        ok = await outbox.mark(oid, outbox.STATUS_ACCEPTED, "late-pid",
                               claim_version=token)
        self.assertFalse(ok)
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_UNKNOWN)
        self.assertIsNone(await worker._claim(), "UNKNOWN 不允许被自动重领")

    async def test_retry_wait_respects_next_attempt_at(self):
        prep = await enqueue()
        oid = prep["oid"]
        first = await worker._claim()
        await outbox.mark_retry_wait(oid, 60, "503",
                                     claim_version=int(first["claim_version"]))
        self.assertIsNone(await worker._claim(), "退避未到点不能领取")

        self.db.outbox[oid]["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        second = await worker._claim()
        self.assertIsNotNone(second)
        self.assertEqual(self.db.outbox[oid]["attempts"], 2)

    async def test_max_attempts_blocks_claim(self):
        row = self.db.add_outbox(status=outbox.STATUS_PENDING,
                                 attempts=worker.MAX_ATTEMPTS)
        self.assertIsNone(await worker._claim())
        self.assertEqual(row["status"], outbox.STATUS_PENDING)

    async def test_mark_without_token_keeps_legacy_inline_behavior(self):
        prep = await enqueue()
        oid = prep["oid"]
        self.assertTrue(await outbox.mark(oid, outbox.STATUS_ACCEPTED, "pid",
                                          provider_status="accepted"))
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_ACCEPTED)


if __name__ == "__main__":
    unittest.main(verbosity=2)
