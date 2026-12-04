"""Phase 16.4 · 6003 端到端离线发送链路（Outbox → Worker → Provider → 记录）。

链路：send_via_unified / begin -> outbox 入队 -> worker 领取（fencing）
     -> FakeProvider -> accepted/unknown/retryable -> 写 archive/conversations
     -> 崩溃/租约/reaper -> 重启恢复。

ACK 侧（6001 provider_ack / provider_ack_v2）由
`whatsapp_ai_V2/tests/messaging/test_e2e_phase16.py` 覆盖；两段共同对应计划 §7。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox                     # noqa: E402
from dbmysql import outbox_worker as worker    # noqa: E402
from services import unified_send_service      # noqa: E402

from . import fakes                            # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"


class TestOutboundEndToEnd(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.provider = fakes.FakeProvider()
        self.db.customers.append({"phone_number": CHAT, "recipient": RECIPIENT})
        self._patcher = fakes.patch_outbox(self.db, self.provider)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def test_unified_fallback_then_worker_send(self):
        # 真实生产默认 inline；这里走 worker 路径验证 end→begin 串联
        from services import outbox_service
        prep = await outbox_service.begin(
            "unified_text", "instance163251", RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"},
            business_action_id="e2e-1", dispatch="worker")
        self.assertFalse(prep["proceed"])
        self.assertTrue(await worker.process_once())
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(row["provider_msg_id"], "true_p1")
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(self.db.archive[0]["chat"], "hello")
        self.assertEqual(len(self.db.conversations), 1)
        self.assertEqual(len(self.provider.calls), 1)

    async def test_provider_unknown_stops_without_resend(self):
        from services import outbox_service
        prep = await outbox_service.begin(
            "unified_text", "instance163251", RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"},
            business_action_id="e2e-2", dispatch="worker")
        self.provider.result = {"ok": False, "outcome": "unknown",
                                "provider_id": "", "error": "timeout",
                                "http_status": 0}
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertEqual(self.db.archive, [], "结果未知不能写已发送气泡")
        # UNKNOWN 不会被自动重发
        self.assertFalse(await worker.process_once())
        self.assertEqual(len(self.provider.calls), 1)

    async def test_retryable_backoff_then_success(self):
        from services import outbox_service
        prep = await outbox_service.begin(
            "unified_text", "instance163251", RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"},
            business_action_id="e2e-3", dispatch="worker")
        self.provider.result = {"ok": False, "outcome": "retryable",
                                "provider_id": "", "error": "HTTP 503",
                                "http_status": 503}
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_RETRY_WAIT)
        self.assertGreater(row["next_attempt_at"], fakes.now())
        self.assertFalse(await worker.process_once())

        from datetime import timedelta
        row["next_attempt_at"] = fakes.now() - timedelta(seconds=1)
        self.provider.result = {"ok": True, "outcome": "accepted",
                                "provider_id": "true_p3", "error": "",
                                "http_status": 200}
        self.assertTrue(await worker.process_once())
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(len(self.provider.calls), 2)
        self.assertEqual(len(self.db.archive), 1, "最终只写一条聊天记录")


if __name__ == "__main__":
    unittest.main()
