"""6003 `/follower/manual_send`：CRM 手动发送必须停 AI + 写接管。"""
import asyncio
import contextlib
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

import wa_send                                  # noqa: E402
import api.follow_system as fs
from services import follow_system_service as fsr                  # noqa: E402
from services import follow_customer_ops as fco                   # noqa: E402


def setUpModule():
    # Phase 27: this suite tests manual-send side effects, not approval issuance.
    global _GUARD
    _GUARD = patch("services.send_guard.check_real_send",
                   lambda *a, **k: (True, "allowed"))
    _GUARD.start()


def tearDownModule():
    _GUARD.stop()
from dbmysql import caozuo                      # noqa: E402
from dbmysql import outbound_origin as oo       # noqa: E402


class TestManualSend(unittest.TestCase):
    def setUp(self):
        self.calls = {"ai": [], "takeover": [], "origin": []}

    @contextlib.contextmanager
    def _env(self, outcome="accepted", recipients=None):
        calls = self.calls

        async def fake_set_ai(phone, enabled, recipient=None):
            calls["ai"].append((phone, enabled, recipient))
            return True

        async def fake_takeover(phone, recipient, by="", reason=""):
            calls["takeover"].append((phone, recipient, reason))
            return True

        async def fake_record(msgid, phone, recipient, origin):
            calls["origin"].append((msgid, phone, recipient, origin))
            return True

        def fake_send(recipient, phone, text, quoted="", action_id=""):
            return {"ok": outcome == "accepted", "outcome": outcome,
                    "provider_id": "999" if outcome == "accepted" else "",
                    "error": "" if outcome == "accepted" else "boom"}

        async def fake_owner(phone):
            return {"state": "success", "recipients": recipients or ["johnny"]}

        from services import outbox_service as obs

        async def fake_begin(*a, **k):
            return {"oid": 1, "proceed": True, "reason": "ok", "mode": "inline"}

        async def fake_end(*a, **k):
            return True

        with patch.object(fco, "set_ai_state", fake_set_ai), \
                patch.object(fco, "set_takeover", fake_takeover), \
                patch.object(oo, "record", fake_record), \
                patch.object(wa_send, "send_whatsapp_text_detailed", fake_send), \
                patch.object(obs, "begin", fake_begin), \
                patch.object(obs, "end", fake_end), \
                patch.object(fsr, "read_owner", fake_owner):
            yield

    def _send(self, body="hello", recipient="johnny"):
        return asyncio.run(fs.manual_send(
            phone="861@c.us", body=body, recipient=recipient, quoted_msg_id=""))

    def test_success_pauses_ai_and_marks_takeover(self):
        with self._env():
            r = self._send()
        self.assertEqual(r["state"], "success")
        self.assertEqual(self.calls["ai"], [("861@c.us", 0, "johnny")])
        self.assertEqual(self.calls["takeover"],
                         [("861@c.us", "johnny", "human_message")])
        self.assertEqual(self.calls["origin"],
                         [("999", "861@c.us", "johnny", "human")])

    def test_send_failure_changes_nothing(self):
        with self._env(outcome="failed"):
            r = self._send()
        self.assertEqual(r["state"], "failed")
        self.assertEqual(self.calls["ai"], [])
        self.assertEqual(self.calls["takeover"], [])

    def test_empty_body_rejected(self):
        with self._env():
            r = self._send(body="  ")
        self.assertEqual(r["state"], "failed")
        self.assertEqual(self.calls["ai"], [])

    def test_multi_owner_without_recipient_refused(self):
        with self._env(recipients=["a", "b"]):
            r = self._send(recipient="")
        self.assertEqual(r["state"], "failed")
        self.assertEqual(self.calls["ai"], [])


class TestMarkHumanSent(unittest.TestCase):
    """文本与文件共用的"人工发送后"副作用。"""

    def _run(self, recipient="johnny"):
        calls = {"ai": [], "takeover": []}

        async def fake_set_ai(phone, enabled, recipient=None):
            calls["ai"].append((phone, enabled, recipient))
            return True

        async def fake_takeover(phone, rec, by="", reason=""):
            calls["takeover"].append((phone, rec, reason))
            return True

        with patch.object(fco, "set_ai_state", fake_set_ai), \
                patch.object(fco, "set_takeover", fake_takeover):
            r = asyncio.run(fs.mark_human_sent("861@c.us", recipient))
        return r, calls

    def test_marks_ai_off_and_takeover(self):
        r, calls = self._run()
        self.assertTrue(r)
        self.assertEqual(calls["ai"], [("861@c.us", 0, "johnny")])
        self.assertEqual(calls["takeover"], [("861@c.us", "johnny", "human_message")])

    def test_empty_recipient_skips(self):
        r, calls = self._run(recipient="")
        self.assertFalse(r)
        self.assertEqual(calls["ai"], [])


if __name__ == "__main__":
    unittest.main()
