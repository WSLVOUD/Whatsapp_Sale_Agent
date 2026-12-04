"""Phase 15.2 · 6003 前端展示/已发送回显契约（纯离线）。

6003 侧前端可见的两部分：
  * 发送成功后的聊天记录写入（sent_record_service.save_sent）
  * 发送状态查询（/message/status）+ WebSocket 推送
"""
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox                       # noqa: E402
from api import message_send                     # noqa: E402
from services import message_status_service as status  # noqa: E402
from services import sent_record_service         # noqa: E402
from services import websocket_manager           # noqa: E402

from . import fakes                              # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"


class SentRecordTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.broadcasts = []
        self._patcher = fakes.patch_outbox(self.db)
        self._patcher.__enter__()

        async def fake_broadcast(recipient, message):
            self.broadcasts.append((recipient, message))

        self._broadcast_patcher = patch.object(
            websocket_manager.manager, "broadcast_to_recipient", fake_broadcast)
        self._broadcast_patcher.start()

    def tearDown(self):
        self._broadcast_patcher.stop()
        self._patcher.__exit__(None, None, None)

    def add_echo(self, *, role="user", chat="hello", time=None):
        row = {
            "id": self.db.next_id(), "msgid": None,
            "conversation_id": f"{CHAT}+{RECIPIENT}", "phone_number": CHAT,
            "recipient": RECIPIENT, "chat": chat, "role": role,
            "message_time": time or datetime.now(), "sender_name": None,
            "filename": None, "quoted_sender": None, "quoted_text": None,
        }
        self.db.archive.append(row)
        return row


class TestSentRecordEcho(SentRecordTestBase):
    async def test_history_missing_inserts_archive_and_broadcasts(self):
        await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")

        self.assertEqual(len(self.db.archive), 1)
        row = self.db.archive[0]
        self.assertEqual(row["chat"], "hello")
        self.assertEqual(row["role"], "Ethan")
        self.assertIsNone(row["msgid"])
        self.assertEqual(len(self.db.conversations), 1)
        self.assertEqual(self.db.conversations[0]["chat"], "ai: hello")
        self.assertIn((CHAT, RECIPIENT), self.db.customer_contacts)

        self.assertEqual(len(self.broadcasts), 1)
        recipient, message = self.broadcasts[0]
        self.assertEqual(recipient, RECIPIENT)
        self.assertEqual(message["type"], "new_message")
        self.assertEqual(message["phone"], CHAT)
        self.assertEqual(message["chat"], "hello")
        self.assertEqual(message["role"], "Ethan")

    async def test_echo_already_in_archive_updates_instead_of_duplicating(self):
        echo = self.add_echo(role="ai", chat="hello")
        await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")

        self.assertEqual(len(self.db.archive), 1, "已发送回显必须绑定原行，不能新增气泡")
        self.assertEqual(self.db.archive[0]["id"], echo["id"])
        self.assertEqual(self.db.archive[0]["role"], "Ethan")

    async def test_conversation_echo_not_duplicated(self):
        self.add_echo(role="ai", chat="hello")
        self.db.conversations.append({
            "id": self.db.next_id(), "phone_number": CHAT, "recipient": RECIPIENT,
            "chat": "ai: hello", "role": "ai", "time": datetime.now(),
            "sender_name": None, "filename": None,
        })
        await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")
        self.assertEqual(len(self.db.conversations), 1)
        self.assertEqual(len(self.db.archive), 1)

    async def test_repeated_send_keeps_single_archive_row(self):
        await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")
        await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)

    async def test_broadcast_failure_does_not_break_persistence(self):
        async def boom(recipient, message):
            raise RuntimeError("websocket down")

        with patch.object(websocket_manager.manager, "broadcast_to_recipient", boom):
            await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)

    async def test_archive_write_failure_raises_before_broadcast(self):
        self.db.fail_sql("INSERT INTO chat_history_archive")
        with self.assertRaises(RuntimeError):
            await sent_record_service.save_sent(CHAT, RECIPIENT, "hello")
        self.assertEqual(self.broadcasts, [])


class TestStatusExposure(SentRecordTestBase):
    async def test_status_endpoint_reports_each_state(self):
        for state in (outbox.STATUS_PENDING, outbox.STATUS_ACCEPTED,
                      outbox.STATUS_FAILED, outbox.STATUS_UNKNOWN):
            row = self.db.add_outbox(status=state)
            res = await message_send.status(row["id"])
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], state)

    async def test_status_endpoint_not_found(self):
        res = await message_send.status(9999)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "not_found")


class TestStatusMapping(unittest.TestCase):
    def test_provider_outcome_to_logical(self):
        self.assertEqual(status.from_provider_outcome("accepted", "pid"), "sent")
        self.assertEqual(status.from_provider_outcome("accepted", ""), "unknown",
                         "没有 provider id 时不能算 sent")
        self.assertEqual(status.from_provider_outcome("retryable"), "failed")
        self.assertEqual(status.from_provider_outcome("failed"), "failed")
        self.assertEqual(status.from_provider_outcome("unknown"), "unknown")

    def test_logical_to_outbox(self):
        self.assertEqual(status.to_outbox_status("sent"), "accepted")
        self.assertEqual(status.to_outbox_status("queued"), "pending")
        self.assertEqual(status.to_outbox_status("delivered"), "delivered")
        self.assertEqual(status.to_outbox_status("nonsense"), "unknown")

    def test_unknown_never_auto_retries(self):
        self.assertFalse(status.can_auto_retry("unknown"))
        self.assertFalse(status.can_auto_retry("accepted"))
        self.assertFalse(status.can_auto_retry("delivered"))
        self.assertTrue(status.can_auto_retry("retry_wait", attempts=1, max_attempts=5))
        self.assertFalse(status.can_auto_retry("retry_wait", attempts=5, max_attempts=5))

    def test_ack_mapping(self):
        self.assertEqual(status.map_receipt("1"), "accepted")
        self.assertEqual(status.map_receipt("2"), "delivered")
        self.assertEqual(status.map_receipt("3"), "read")
        self.assertEqual(status.map_receipt("-1"), "failed")
        self.assertEqual(status.map_receipt("garbage"), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
