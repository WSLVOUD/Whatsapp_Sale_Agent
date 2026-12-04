"""Phase 25 · CP7af followup toggle extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_followup_toggle, follow_system_service  # noqa: E402


class TestFollowupToggle(unittest.TestCase):
    def test_reexports(self):
        for name in ("_reset_followup_plan", "_regenerate_followup",
                     "_on_followup_enabled", "impl_write_followup_state"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_followup_toggle, name))


if __name__ == "__main__":
    unittest.main()
