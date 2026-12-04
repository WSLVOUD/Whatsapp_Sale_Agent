"""Phase 26/27 · 6001 one-time send guard tests."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import send_guard  # noqa: E402
from config.phase27_approval import issue  # noqa: E402


class TestSix001SendGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.env = patch.dict(os.environ, {
            "PHASE27_APPROVAL_FILE": self.tmp.name}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        for p in (self.tmp.name, self.tmp.name + ".lock"):
            try:
                os.unlink(p)
            except OSError:
                pass

    def test_default_dry_run(self):
        allowed, reason = send_guard.check_real_send(
            "8619926823167", {"body": "x"}, "text", {})
        self.assertFalse(allowed)
        self.assertEqual(reason, "dry_run")

    def test_non_whitelist_in_live(self):
        allowed, reason = send_guard.check_real_send(
            "8613800000001", {"body": "x"}, "text", {"MESSAGE_MODE": "LIVE"})
        self.assertFalse(allowed)
        self.assertEqual(reason, "recipient_not_whitelisted")

    def test_whitelist_without_approval(self):
        allowed, reason = send_guard.check_real_send(
            "8619926823167", {"body": "x"}, "text", {"MESSAGE_MODE": "LIVE"})
        self.assertFalse(allowed)
        self.assertIn(reason, ("approval_missing", "approval_context_missing"))

    def test_one_time_approval(self):
        issue("8619926823167", "text", "hello", ttl_seconds=60, action_id="act-1")
        env = {"MESSAGE_MODE": "LIVE"}
        ok, reason = send_guard.check_real_send(
            "8619926823167@c.us", {"body": "hello"}, "text", env,
            action_id="act-1")
        self.assertTrue(ok, reason)
        ok2, reason2 = send_guard.check_real_send(
            "8619926823167@c.us", {"body": "hello"}, "text", env,
            action_id="act-1")
        self.assertFalse(ok2)
        self.assertEqual(reason2, "approval_consumed")


if __name__ == "__main__":
    unittest.main()
