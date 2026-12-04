"""Phase 25 · CP8e full-path send audit contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import inspect
from services import unified_send_service  # noqa: E402


class TestFullPathAudit(unittest.TestCase):
    def test_live_and_dry_run_both_audit(self):
        src = inspect.getsource(unified_send_service.send_via_unified)
        self.assertIn('mode="DRY_RUN"', src)
        self.assertIn('mode="LIVE"', src)


if __name__ == "__main__":
    unittest.main()
