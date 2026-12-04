"""`/agents/outbox_send` 也必须过 AI 闸门（n8n 直调时没有 can_ai）。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import api.myteam as mt  # noqa: E402
import agent_runtime.executor as rt  # noqa: E402
import agent_runtime.outbox_api as obx  # noqa: E402
from api import outbox_send   # noqa: E402


class TestOutboxSendGate(unittest.TestCase):
    def _call(self, to, deny=""):
        calls = {"gate": [], "begin": []}

        async def fake_gate(phone, recipient):
            calls["gate"].append((phone, recipient))
            return deny

        async def fake_begin(*a, **k):
            calls["begin"].append(a)
            return {"proceed": False, "reason": "suppressed", "oid": None}

        with patch.object(obx, "_ai_gate_deny_reason", fake_gate):
            with patch.object(outbox_send, "begin", fake_begin):
                r = asyncio.run(mt.agent_outbox_send(
                    instance="instance180338", to=to, text="hi",
                    source="n8n", action_id=None))
        return r, calls

    def test_customer_message_is_gated(self):
        r, calls = self._call("8619926823167@c.us", deny="takeover")
        self.assertIn("skipped:takeover", str(r.get("info")))
        self.assertEqual(calls["begin"], [], "被拒绝时不应入队")
        self.assertEqual(len(calls["gate"]), 1)

    def test_internal_number_bypasses_gate(self):
        r, calls = self._call("8615818612762@c.us", deny="takeover")
        self.assertEqual(calls["gate"], [])
        self.assertEqual(len(calls["begin"]), 1)

    def test_allowed_message_proceeds(self):
        r, calls = self._call("8619926823167@c.us", deny="")
        self.assertEqual(len(calls["gate"]), 1)
        self.assertEqual(len(calls["begin"]), 1)


if __name__ == "__main__":
    unittest.main()
