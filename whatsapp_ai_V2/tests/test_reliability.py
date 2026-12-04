import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common_func.reliability import normalize_event


def payload(event_type, msgid, from_me=False, body="x", status=None, ts=1794456196):
    data = {
        "id": msgid, "fromMe": from_me, "type": "chat", "body": body,
        "from": "85295901462@c.us", "to": "16179729035344@lid", "timestamp": ts,
    }
    if status:
        data["status"] = status
    return {"body": {"event_type": event_type, "instance": "i1", "ChatID": "85295901462@c.us", "data": data}}


class ReliabilityNormalizeTest(unittest.TestCase):
    def test_inbound(self):
        n = normalize_event(payload("message_received", "m1"))
        self.assertEqual(n["direction"], "inbound")
        self.assertEqual(n["chat_id"], "85295901462@c.us")

    def test_outbound_uses_to(self):
        n = normalize_event(payload("message_create", "m2", from_me=True))
        self.assertEqual(n["direction"], "outbound")
        self.assertEqual(n["chat_id"], "85295901462@c.us")

    def test_event_type_separate(self):
        a = normalize_event(payload("message_received", "same"))
        b = normalize_event(payload("message_create", "same", from_me=True))
        self.assertNotEqual(a["event_key"], b["event_key"])

    def test_duplicate_event_same_key(self):
        a = normalize_event(payload("message_received", "same"))
        b = normalize_event(payload("message_received", "same"))
        self.assertEqual(a["event_key"], b["event_key"])

    def test_missing_msgid_has_synthetic(self):
        n = normalize_event(payload("message_received", ""))
        self.assertTrue(n["provider_msg_id"].startswith("unknown:"))


if __name__ == "__main__":
    unittest.main()
