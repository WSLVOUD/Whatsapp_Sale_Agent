"""Phase 15.2 · 6003 统一发送真实链路（纯离线）。

`send_via_unified` 是生产唯一真正调用 UltraMsg 的文本出口；本文件把它
串成完整链路：客户归属查询 -> 发送权限 -> Outbox 登记 -> FakeProvider
-> 状态写回 -> 聊天记录回显 -> WebSocket 推送。
"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox                       # noqa: E402
from services import unified_send_service        # noqa: E402
from services import websocket_manager           # noqa: E402
import llm_system.reply_guard as reply_guard     # noqa: E402
import api.followup_plan as followup_plan        # noqa: E402

from . import fakes                              # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"


class UnifiedSendChainTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.provider = fakes.FakeProvider()
        self.db.customers.append({"phone_number": CHAT, "recipient": RECIPIENT})
        self.broadcasts = []
        self._patcher = fakes.patch_outbox(self.db, self.provider)
        self._patcher.__enter__()

        async def fake_broadcast(recipient, message):
            self.broadcasts.append((recipient, message))

        async def _no_plan(*args, **kwargs):
            return False

        self._extra = [
            patch.object(websocket_manager.manager, "broadcast_to_recipient",
                         fake_broadcast),
            patch.object(reply_guard, "sanitize_reply", lambda text, fallback="": text),
            patch.object(reply_guard, "enforce_sale_identity",
                         lambda text, recipient: text),
            patch.object(followup_plan, "mark_sent_by_content", _no_plan),
            patch.object(followup_plan, "mark_matching_step_sent", _no_plan),
            patch.object(unified_send_service, "SPLIT_GAP_SEC", 0),
        ]
        for patcher in self._extra:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self._extra):
            patcher.stop()
        self._patcher.__exit__(None, None, None)

    async def test_send_success_creates_outbox_echo_and_push(self):
        ok, info = await unified_send_service.send_via_unified(
            CHAT, "hello", source="crm_manual", recipient=RECIPIENT)
        self.assertTrue(ok, info)

        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(len(self.db.outbox), 1)
        row = next(iter(self.db.outbox.values()))
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(row["provider_msg_id"], "true_p1")
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(self.db.archive[0]["chat"], "hello")
        self.assertEqual(self.db.archive[0]["role"], "Ethan")
        self.assertEqual(len(self.broadcasts), 1)
        self.assertEqual(self.broadcasts[0][1]["type"], "new_message")

    async def test_provider_failure_keeps_outbox_unknown_and_no_echo(self):
        self.provider.result = TimeoutError("provider timeout")
        ok, info = await unified_send_service.send_via_unified(
            CHAT, "hello", source="crm_manual", recipient=RECIPIENT)
        self.assertFalse(ok)
        self.assertIn("TimeoutError", info)

        row = next(iter(self.db.outbox.values()))
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertEqual(self.db.archive, [], "未确认发送成功不能写已发送气泡")
        self.assertEqual(self.broadcasts, [])

    async def test_split_message_creates_one_outbox_row_per_part(self):
        ok, info = await unified_send_service.send_via_unified(
            CHAT, "part-a|||part-b", source="crm_manual", recipient=RECIPIENT)
        self.assertTrue(ok, info)
        self.assertEqual(len(self.provider.calls), 2)
        self.assertEqual(len(self.db.outbox), 2)
        self.assertEqual({r["status"] for r in self.db.outbox.values()},
                         {outbox.STATUS_ACCEPTED})
        self.assertEqual([r["chat"] for r in self.db.archive], ["part-a", "part-b"])

    async def test_recipient_mismatch_is_refused_before_provider(self):
        ok, info = await unified_send_service.send_via_unified(
            CHAT, "hello", source="crm_manual", recipient="johnny")
        self.assertFalse(ok)
        self.assertEqual(info, "recipient_not_associated")
        self.assertEqual(self.provider.calls, [])
        self.assertEqual(self.db.outbox, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
