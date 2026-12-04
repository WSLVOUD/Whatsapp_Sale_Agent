"""人工发送的客户地址规范化（@c.us / @lid / @g.us / @newsletter）。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services.phone_identity import canonical_chat_id  # noqa: E402
from services.message_send_service import MessageSendRequest  # noqa: E402


class TestMessageSendIdentity(unittest.TestCase):
    def test_lid_keeps_storage_phone_and_uses_provider_target(self):
        req = MessageSendRequest(phone="160198035554506@lid", recipient="sam",
                                 message_type="text", content="hi")
        self.assertEqual(req.validate(), "")
        self.assertEqual(req.phone, "160198035554506@lid",
                         "归档身份必须保持 @lid")
        self.assertEqual(req.provider_phone, "160198035554506@c.us",
                         "Provider 目标才是 @c.us")


class TestCanonicalChatId(unittest.TestCase):
    def test_phone_with_suffix_is_preserved(self):
        r = canonical_chat_id("8613800000000@c.us")
        self.assertEqual(r["chat_id"], "8613800000000@c.us")
        self.assertEqual(r["provider_to"], "8613800000000")
        self.assertTrue(r["sendable"])

    def test_bare_phone_defaults_to_c_us(self):
        r = canonical_chat_id("+86 138-0000-0000")
        self.assertEqual(r["chat_id"], "8613800000000@c.us")
        self.assertEqual(r["provider_to"], "8613800000000")
        self.assertTrue(r["sendable"])

    def test_lid_keeps_chat_identity_but_provider_is_digits(self):
        r = canonical_chat_id("160198035554506@lid")
        self.assertEqual(r["chat_id"], "160198035554506@lid",
                         "存储身份必须保持 @lid，否则和入站会话分裂")
        self.assertEqual(r["provider_to"], "160198035554506@c.us")
        self.assertTrue(r["sendable"])

    def test_group_keeps_group_id_for_storage_and_send(self):
        r = canonical_chat_id("120363432714716469@g.us")
        self.assertEqual(r["chat_id"], "120363432714716469@g.us")
        self.assertEqual(r["provider_to"], "120363432714716469@g.us")
        self.assertTrue(r["sendable"])

    def test_newsletter_is_read_only(self):
        r = canonical_chat_id("120363161854316501@newsletter")
        self.assertEqual(r["chat_id"], "120363161854316501@newsletter")
        self.assertFalse(r["sendable"])
        self.assertEqual(r["reason"], "newsletter_not_sendable")

    def test_unknown_suffix_fails_closed(self):
        r = canonical_chat_id("123@something")
        self.assertFalse(r["sendable"])
        self.assertEqual(r["reason"], "unsupported_suffix")

    def test_empty_is_rejected(self):
        r = canonical_chat_id("")
        self.assertFalse(r["sendable"])


if __name__ == "__main__":
    unittest.main()
