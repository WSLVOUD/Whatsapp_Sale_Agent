"""Phase 27 · CP27-8 错误码测试。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import error_codes as ec  # noqa: E402


class TestErrorCodes(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(ec.classify("dry_run"), ec.DRY_RUN)
        self.assertEqual(ec.classify("approval:approval_consumed"), ec.APPROVAL_CONSUMED)
        self.assertEqual(ec.classify("outbox_blocked:track_failed"), ec.OUTBOX_BLOCKED)
        self.assertEqual(ec.classify("weird"), ec.UNKNOWN)

    def test_values_are_stable(self):
        self.assertEqual(ec.RECIPIENT_NOT_WHITELISTED, "RECIPIENT_NOT_WHITELISTED")
        self.assertEqual(ec.TASK_LEASE_LOST, "TASK_LEASE_LOST")


if __name__ == "__main__":
    unittest.main()
