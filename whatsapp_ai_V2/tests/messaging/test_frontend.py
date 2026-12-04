"""Phase 15.2 · 6001 前端展示契约（纯离线）。

前端实际读取的两条后端通道：
  * GET /db/messages_since   （游标增量，断线重连/补历史）
  * GET /db/chat_history     （最近 N 条，气泡展示）
"""
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, durable  # noqa: E402
from common_func import client_data  # noqa: E402
from common_func.reliability import normalize_event  # noqa: E402

from . import fakes  # noqa: E402

PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"


def _archive(db, *, msgid="false_x", chat="hello", phone=PHONE, recipient=RECIPIENT,
             role="user", time=None, row_id=None):
    if row_id is None:
        row_id = db.next_id()
    else:
        db._seq = max(db._seq, row_id)
    row = {
        "id": row_id, "msgid": msgid, "conversation_id": f"{phone}+{recipient}",
        "phone_number": phone, "recipient": recipient, "chat": chat, "role": role,
        "message_time": time or datetime.now(), "sender_name": None,
        "filename": None, "quoted_sender": None, "quoted_text": None, "origin": None,
    }
    db.archive.append(row)
    return row


def _conversation(db, *, chat, phone=PHONE, recipient=RECIPIENT, role="user",
                  time=None, filename=None):
    row = {
        "id": db.next_id(), "phone_number": phone, "recipient": recipient,
        "chat": chat, "role": role, "time": time or datetime.now(),
        "sender_name": None, "filename": filename, "quoted_sender": None,
        "quoted_text": None, "origin": None,
    }
    db.conversations.append(row)
    return row


class FrontendTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)


class TestMessagesSinceCursor(FrontendTestBase):
    async def test_cursor_returns_ascending_and_advances(self):
        for i in range(3):
            _archive(self.db, msgid=f"false_{i}", chat=f"m{i}",
                     time=datetime.now() + timedelta(seconds=i))
        first = await durable.messages_since(after_id=0, phone=PHONE,
                                             recipient=RECIPIENT, limit=2)
        self.assertTrue(first["ok"])
        self.assertEqual([m["chat"] for m in first["messages"]], ["m0", "m1"])
        self.assertEqual(first["next_cursor"], first["messages"][-1]["id"])

        second = await durable.messages_since(after_id=first["next_cursor"],
                                              phone=PHONE, recipient=RECIPIENT, limit=10)
        self.assertEqual([m["chat"] for m in second["messages"]], ["m2"])

    async def test_cursor_survives_missing_ids(self):
        _archive(self.db, msgid="false_1", chat="m1", row_id=1)
        _archive(self.db, msgid="false_5", chat="m5", row_id=5)
        res = await durable.messages_since(after_id=2, phone=PHONE,
                                           recipient=RECIPIENT, limit=10)
        self.assertEqual([m["chat"] for m in res["messages"]], ["m5"],
                         "中间缺号不能阻塞后续消息")
        self.assertEqual(res["next_cursor"], res["messages"][-1]["id"])

    async def test_cursor_past_end_returns_empty_and_keeps_cursor(self):
        row = _archive(self.db, msgid="false_1")
        res = await durable.messages_since(after_id=row["id"] + 10, phone=PHONE,
                                           recipient=RECIPIENT, limit=10)
        self.assertEqual(res["messages"], [])
        self.assertEqual(res["next_cursor"], row["id"] + 10)

    async def test_cursor_filters_by_phone_and_recipient(self):
        _archive(self.db, msgid="false_a", chat="mine")
        _archive(self.db, msgid="false_b", chat="other-phone", phone="9999@c.us")
        _archive(self.db, msgid="false_c", chat="other-recipient", recipient="johnny")
        res = await durable.messages_since(after_id=0, phone=PHONE,
                                           recipient=RECIPIENT, limit=50)
        self.assertEqual([m["chat"] for m in res["messages"]], ["mine"])

    async def test_history_missing_is_reported_as_empty_not_error(self):
        res = await durable.messages_since(after_id=0, phone="0000@c.us",
                                           recipient=RECIPIENT, limit=50)
        self.assertTrue(res["ok"])
        self.assertEqual(res["messages"], [])
        history = await dbchat.get_dbchat_history("0000@c.us", "conversations",
                                                  list_data=True, recipient=RECIPIENT)
        self.assertEqual(history["status"], "success")
        self.assertEqual(history["list_data"], [])


class TestChatHistoryDisplay(FrontendTestBase):
    async def test_recent_limit_keeps_latest_and_orders_ascending(self):
        base = datetime.now()
        for i in range(5):
            _conversation(self.db, chat=f"user: m{i}", time=base + timedelta(seconds=i))
        history = await dbchat.get_dbchat_history(PHONE, "conversations",
                                                  list_data=True, limit=3,
                                                  recipient=RECIPIENT)
        self.assertEqual([m["chat"] for m in history["list_data"]],
                         ["user: m2", "user: m3", "user: m4"],
                         "取最近 3 条且按时间正序展示")

    async def test_same_text_different_msgid_both_displayed(self):
        """正文相同的两条合法消息不能被当成重复吞掉。"""
        p1 = fakes.inbound_payload(msgid="false_a", body="ok")
        p2 = fakes.inbound_payload(msgid="false_b", body="ok")
        base = datetime.now()
        for index, payload in enumerate((p1, p2)):
            norm = normalize_event(payload)
            message = fakes.legacy_message(norm)
            # 两条消息的发送时间不同（同一微秒会被 conversations 精确时间去重）
            message["time"] = (base - timedelta(seconds=2 - index)).isoformat()
            self.assertIs(await client_data.save_to_mysql_async(message), True)
        history = await dbchat.get_dbchat_history(PHONE, "conversations",
                                                  list_data=True, recipient=RECIPIENT)
        self.assertEqual(len(history["list_data"]), 2)
        self.assertEqual([m["chat"] for m in history["list_data"]],
                         ["user: ok", "user: ok"])

    async def test_media_echo_pair_is_collapsed_on_read(self):
        """UltraMsg 媒体回显（无后缀）与真正记录（带后缀）只展示一条。"""
        base = datetime.now()
        _conversation(self.db, chat="https://s3.example/ultramsgmedia/abc",
                      time=base, filename=None)
        _conversation(self.db, chat="https://cdn.example/video/abc.png",
                      time=base + timedelta(seconds=5), filename=None)
        history = await dbchat.get_dbchat_history(PHONE, "conversations",
                                                  list_data=True, recipient=RECIPIENT)
        chats = [m["chat"] for m in history["list_data"]]
        self.assertEqual(len(chats), 1)
        self.assertIn("abc.png", chats[0], "必须保留带扩展名的那条")

    async def test_media_echo_outside_window_is_kept(self):
        base = datetime.now()
        _conversation(self.db, chat="https://s3.example/ultramsgmedia/old",
                      time=base - timedelta(minutes=5))
        _conversation(self.db, chat="https://cdn.example/new.png",
                      time=base)
        history = await dbchat.get_dbchat_history(PHONE, "conversations",
                                                  list_data=True, recipient=RECIPIENT)
        self.assertEqual(len(history["list_data"]), 2)

    async def test_sent_echo_is_visible_with_salesperson_role(self):
        """已发送回显：archive 写入业务员显示名，前端读取能看到。"""
        norm = normalize_event(fakes.inbound_payload(
            msgid="true_sent", event_type="message_create"))
        message = fakes.legacy_message(norm, role="Ethan", text="on the way")
        self.assertIs(await client_data.save_to_mysql_async(message), True)
        history = await dbchat.get_dbchat_history(PHONE, "conversations",
                                                  list_data=True, recipient=RECIPIENT)
        self.assertEqual(len(history["list_data"]), 1)
        self.assertEqual(history["list_data"][0]["chat"], "ai: on the way")

    async def test_conversations_requires_recipient(self):
        res = await dbchat.get_dbchat_history(PHONE, "conversations", list_data=True)
        self.assertEqual(res["status"], "failed")

    async def test_unknown_table_is_rejected(self):
        res = await dbchat.get_dbchat_history(PHONE, "users; DROP TABLE x",
                                              list_data=True, recipient=RECIPIENT)
        self.assertEqual(res["status"], "failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
