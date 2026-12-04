"""Phase 35 · 发送方稳定身份（client_id）贯穿写库与推送。"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import sent_notification, sent_record_service  # noqa: E402


class TestNotifyPayloadHasClientId(unittest.TestCase):
    def _broadcast(self, **kw):
        seen = {}

        class FakeManager:
            async def broadcast_to_recipient(self, recipient, payload):
                seen["recipient"] = recipient
                seen["payload"] = payload

        with mock.patch("services.websocket_manager.manager", FakeManager()):
            asyncio.run(sent_notification.notify_sent(
                "861@c.us", "sam", "hello", "Sam",
                __import__("datetime").datetime(2026, 11, 27, 13, 37), **kw))
        return seen

    def test_payload_carries_client_id(self):
        seen = self._broadcast(client_id="unified_text:abc#1")
        self.assertEqual(seen["payload"]["client_id"], "unified_text:abc#1")
        self.assertEqual(seen["payload"]["msg_id"], "")

    def test_payload_defaults_to_empty(self):
        seen = self._broadcast()
        self.assertEqual(seen["payload"]["client_id"], "")


class TestSaveSentPassesClientId(unittest.TestCase):
    def test_client_id_reaches_record_and_notify(self):
        calls = {}

        class FakeConn:
            def close(self):
                calls["closed"] = True

        async def fake_db():
            return FakeConn()

        async def fake_record(conn, chat_id, recipient, text, now, role_name, conv_id,
                              client_id="", quoted_msgid=""):
            calls["record"] = client_id
            calls["record_quoted"] = quoted_msgid

        async def fake_notify(chat_id, recipient, text, role_name, when,
                              client_id="", quoted_msgid=""):
            calls["notify"] = client_id
            calls["notify_quoted"] = quoted_msgid

        with mock.patch.object(sent_record_service, "_db", fake_db), \
                mock.patch("dbmysql.repositories.sent_record_repository.record_sent",
                           fake_record, create=True), \
                mock.patch.object(sent_notification, "notify_sent", fake_notify):
            asyncio.run(sent_record_service.save_sent(
                "861@c.us", "sam", "hello", client_id="unified_text:abc#1",
                quoted_msgid="true_quoted_1"))

        self.assertEqual(calls["record"], "unified_text:abc#1", "必须写进 archive")
        self.assertEqual(calls["notify"], "unified_text:abc#1", "推送必须带同一个身份")
        self.assertEqual(calls["record_quoted"], "true_quoted_1",
                         "被引用消息 id 必须随发送落库")
        self.assertEqual(calls["notify_quoted"], "true_quoted_1",
                         "推送必须带 quoted_msgid，前端本地行才能精确跳转")


if __name__ == "__main__":
    unittest.main()
