"""Phase 25 · CP8 send_mode contract."""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import send_mode  # noqa: E402


class TestSendMode(unittest.TestCase):
    def test_default_dry_run(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MESSAGE_MODE", None)
            self.assertEqual(send_mode.message_mode(), "DRY_RUN")
            self.assertTrue(send_mode.is_dry_run())

    def test_explicit_dry_run(self):
        with patch.dict(os.environ, {"MESSAGE_MODE": "dry_run"}):
            self.assertEqual(send_mode.message_mode(), "DRY_RUN")
            self.assertTrue(send_mode.is_dry_run())

    def test_unknown_falls_back_dry_run(self):
        with patch.dict(os.environ, {"MESSAGE_MODE": "weird"}):
            self.assertEqual(send_mode.message_mode(), "DRY_RUN")


if __name__ == "__main__":
    unittest.main()
