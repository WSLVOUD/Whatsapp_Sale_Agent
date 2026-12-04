"""6001 `/client/ai` 自身也必须过闸门（不能只靠 n8n）。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

import api.client as client  # noqa: E402


def make_request(instance="instance165793"):
    return client.AIRequest(ChatID="8619926823167@c.us", name="Elian",
                            type="chat", content="hi", instance=instance,
                            token="t")


class TestCallAiGate(unittest.TestCase):
    def _run(self, allow, reason="ok"):
        async def fake_can_ai(phone_number="", recipient=""):
            return {"allow": allow, "reason": reason}

        with patch.object(client, "_is_dup_ai_call", lambda *a, **k: False):
            with patch.object(client, "can_ai", fake_can_ai):
                return asyncio.run(client.call_ai(make_request()))

    def test_takeover_blocks_direct_call(self):
        r = self._run(False, "takeover")
        self.assertEqual(r["state"], "skipped")
        self.assertEqual(r["reason"], "takeover")

    def test_ai_off_blocks_direct_call(self):
        r = self._run(False, "ai_state_off")
        self.assertEqual(r["reason"], "ai_state_off")

    def test_unknown_instance_still_gated_by_recipient_map(self):
        # 未知 instance 映射不到 recipient 时，不额外拦截（交给下游 can_ai）
        r = self._run(True)
        self.assertNotEqual(r.get("state"), "skipped")


if __name__ == "__main__":
    unittest.main()
