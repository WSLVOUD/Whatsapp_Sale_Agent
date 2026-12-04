"""Phase 15.2 · 6003 出站正常链路与重复（纯离线）。

链路：
    Agent/业务动作 -> outbox_service.begin（发送任务落 outbox_messages）
    -> outbox_worker._claim（claim_version/租约）
    -> FakeProvider 发送成功（accepted + provider_msg_id）
    -> outbox.mark 写回 accepted
    -> /message/status 前端可读
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox           # noqa: E402
from dbmysql import outbox_worker as worker  # noqa: E402
from services import outbox_service  # noqa: E402
from api import message_send         # noqa: E402

from . import fakes                  # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


class OutboundTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.provider = fakes.FakeProvider()
        self._patcher = fakes.patch_outbox(self.db, self.provider)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def enqueue(self, text="hello", action="biz-1", dispatch="worker"):
        return await outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": text, "source": "crm_manual"},
            business_action_id=action, dispatch=dispatch)


class TestNormalOutboundChain(OutboundTestBase):
    async def test_send_task_claim_provider_accept_status_read(self):
        prep = await self.enqueue()
        self.assertFalse(prep["proceed"], "worker 模式只入队，不在请求内直发")
        self.assertEqual(prep["reason"], "queued_for_worker")
        oid = prep["oid"]
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_PENDING)
        self.assertEqual(self.provider.calls, [])

        self.assertTrue(await worker.process_once())
        row = self.db.outbox[oid]
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(row["provider_msg_id"], "true_p1")
        self.assertEqual(row["provider_status"], "accepted")
        self.assertIsNone(row["lease_until"])
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(self.provider.calls[0]["text"], "hello")

        status = await message_send.status(oid)
        self.assertTrue(status["ok"])
        self.assertEqual(status["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(status["provider_msg_id"], "true_p1")

        counts = await message_send.counts()
        self.assertEqual(counts["counts"][outbox.STATUS_ACCEPTED], 1)

    async def test_inline_send_writes_accept_back(self):
        prep = await self.enqueue(dispatch="inline")
        self.assertTrue(prep["proceed"])
        oid = prep["oid"]
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_INLINE_SENDING)

        # 真实发送由调用方完成，这里复用同一个 FakeProvider
        result = self.provider.send(RECIPIENT, CHAT, "hello")
        await outbox_service.end(oid, result["outcome"], result["provider_id"],
                                 result["error"])
        self.assertEqual(self.db.outbox[oid]["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(self.db.outbox[oid]["provider_msg_id"], "true_p1")

    async def test_missing_business_action_still_tracked_with_random_key(self):
        prep = await outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"}, dispatch="worker")
        self.assertIsNotNone(prep["oid"])
        await worker.process_once()
        self.assertEqual(self.db.outbox[prep["oid"]]["status"], outbox.STATUS_ACCEPTED)

    async def test_outbox_transient_failure_blocks_send(self):
        """登记失败时不得直发（Phase 27 fail-closed）。"""
        self.db.fail_conn = True
        prep = await outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"}, dispatch="inline")
        self.assertFalse(prep["proceed"])
        self.assertIsNone(prep["oid"])
        self.assertIn(prep["reason"], ("no_oid", "track_failed", "track_unknown_inline"))
        self.assertEqual(len(self.provider.calls), 0)


class TestDuplicateSendActions(OutboundTestBase):
    async def test_same_action_enqueues_once(self):
        first = await self.enqueue(action="biz-1")
        second = await self.enqueue(action="biz-1")
        self.assertEqual(first["oid"], second["oid"])
        self.assertEqual(len(self.db.outbox), 1)
        await worker.process_once()
        await worker.process_once()
        self.assertEqual(len(self.provider.calls), 1, "同一业务动作只能发一次")
        self.assertEqual(len(self.db.archive), 1, "重复执行不能产生多条发送记录")
        self.assertEqual(len(self.db.conversations), 1)

    async def test_same_content_different_action_sends_twice(self):
        a = await self.enqueue(text="same", action="biz-a")
        b = await self.enqueue(text="same", action="biz-b")
        self.assertNotEqual(a["oid"], b["oid"])
        await worker.process_once()
        await worker.process_once()
        self.assertEqual(len(self.provider.calls), 2, "相同正文的两条合法消息不能合并")

    async def test_same_action_different_instance_isolated(self):
        a = await outbox_service.begin(
            "unified_text", "instance111", RECIPIENT, CHAT, "text",
            {"text": "hi", "source": "crm_manual"},
            business_action_id="biz-1", dispatch="worker")
        b = await outbox_service.begin(
            "unified_text", "instance222", RECIPIENT, CHAT, "text",
            {"text": "hi", "source": "crm_manual"},
            business_action_id="biz-1", dispatch="worker")
        self.assertNotEqual(a["oid"], b["oid"])
        self.assertEqual(len(self.db.outbox), 2)

    async def test_concurrent_same_action_enqueues_once(self):
        results = await asyncio.gather(*[
            self.enqueue(action="biz-concurrent") for _ in range(8)
        ])
        self.assertEqual(len({r["oid"] for r in results}), 1)
        self.assertEqual(len(self.db.outbox), 1)

    async def test_suppression_skips_already_accepted_action(self):
        first = await self.enqueue(action="biz-once", dispatch="inline")
        await outbox_service.end(first["oid"], "accepted", "true_p1")
        self.assertEqual(self.db.outbox[first["oid"]]["status"], outbox.STATUS_ACCEPTED)

        with patch.object(outbox_service, "SUPPRESS_DUPLICATES", True):
            again = await self.enqueue(action="biz-once", dispatch="inline")
        self.assertFalse(again["proceed"])
        self.assertIn("duplicate", again["reason"])
        self.assertEqual(len(self.provider.calls), 0)

    async def test_retry_after_retryable_does_not_duplicate_accepted(self):
        self.provider.result = {"ok": False, "outcome": "retryable",
                                "provider_id": "", "error": "HTTP 429",
                                "http_status": 429}
        prep = await self.enqueue(action="biz-retry")
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_RETRY_WAIT)
        self.assertEqual(row["attempts"], 1)

        # 未到点不能重领
        self.assertFalse(await worker.process_once())
        # 到点后重试成功，只允许一次最终发送
        row["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        self.provider.result = {"ok": True, "outcome": "accepted",
                                "provider_id": "true_p2", "error": "",
                                "http_status": 200}
        self.assertTrue(await worker.process_once())
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(len(self.provider.calls), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
