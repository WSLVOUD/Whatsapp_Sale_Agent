"""Phase 16 · 6003 Outbox 一致性回归（纯离线 FakeDB / FakeProvider）。

覆盖 P0-1（入队结果不确定时回查，不盲目直发）与 P1-5 的
"accepted 不得覆盖 delivered/read" 守卫，以及 P0-3 的 sent_record_failed 标记。
"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox                       # noqa: E402
from services import outbox_service              # noqa: E402

from tests.messaging import fakes                # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


class Phase16OutboxTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.provider = fakes.FakeProvider()
        self._patcher = fakes.patch_outbox(self.db, self.provider)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    def _begin(self, dispatch="inline", action="biz-1"):
        return outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"},
            business_action_id=action, dispatch=dispatch)

    async def test_accepted_mark_does_not_downgrade_delivered(self):
        prep = await self._begin()
        oid = prep["oid"]
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_INLINE_SENDING)
        # 先到达 delivered
        await outbox.mark(oid, outbox.STATUS_DELIVERED, "true_p1",
                          provider_status="delivered")
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_DELIVERED)
        # 迟到的 accepted 写入不能回退
        await outbox.mark(oid, outbox.STATUS_ACCEPTED, "true_p1",
                          provider_status="accepted")
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_DELIVERED)

    async def test_find_by_key_distinguishes_absent_and_error(self):
        self.assertIsNone(await outbox.find_by_key("nope"))
        oid, created = await outbox.enqueue_ex(
            INSTANCE, RECIPIENT, CHAT, "text", {"text": "x"},
            business_action_id="biz-find")
        row = await outbox.find_by_key(
            outbox.derive_key(INSTANCE, RECIPIENT, CHAT, "text",
                              business_action_id="biz-find"))
        self.assertEqual(row["id"], oid)
        self.assertTrue(created)

        self.db.fail_conn = True
        with self.assertRaises(Exception):
            await outbox.find_by_key("whatever")

    async def test_enqueue_ex2_reports_error_and_keeps_legacy_wrapper(self):
        self.db.fail_conn = True
        oid, created, err = await outbox.enqueue_ex2(
            INSTANCE, RECIPIENT, CHAT, "text", {"text": "x"},
            business_action_id="biz-err")
        self.assertIsNone(oid)
        self.assertFalse(created)
        self.assertIsNotNone(err)
        # 旧 API 仍是二元组
        legacy = await outbox.enqueue_ex(
            INSTANCE, RECIPIENT, CHAT, "text", {"text": "x"},
            business_action_id="biz-err")
        self.assertEqual(legacy, (None, False))

    async def test_mark_sent_record_failed_only_for_accepted(self):
        prep = await self._begin()
        oid = prep["oid"]
        self.assertFalse(await outbox.mark_sent_record_failed(oid, "boom"))
        await outbox.mark(oid, outbox.STATUS_ACCEPTED, "true_p1",
                          provider_status="accepted")
        self.assertTrue(await outbox.mark_sent_record_failed(oid, "sent_record_failed: x"))
        row = self.db.outbox[oid]
        self.assertEqual(row["resolution_reason"], "sent_record_failed")
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)

    async def test_worker_mode_commit_lost_does_not_send_inline(self):
        self.db.commit_mode = "lost"
        prep = await self._begin(dispatch="worker")
        self.assertFalse(prep["proceed"])
        self.assertEqual(prep["reason"], "queued_unknown_verified")
        self.assertEqual(len(self.db.outbox), 1)
        self.assertEqual(self.provider.calls, [])
        # worker 只发一次
        from dbmysql import outbox_worker as worker
        self.db.commit_mode = "ok"
        await worker.process_once()
        self.assertEqual(len(self.provider.calls), 1)


if __name__ == "__main__":
    unittest.main()
