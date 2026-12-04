"""Phase 25 · CP7ae followup state extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_followup_state, follow_system_service  # noqa: E402


class TestFollowupState(unittest.TestCase):
    def test_reexports(self):
        for name in ("impl_read_followup_state", "impl_confirm_profile",
                     "impl_read_pin", "impl_write_pin"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_followup_state, name))


if __name__ == "__main__":
    unittest.main()
