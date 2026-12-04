"""Phase 25 · CP7v follow data access extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_data_access, follow_system_service  # noqa: E402


class TestFollowDataAccess(unittest.TestCase):
    def test_reexports(self):
        for name in ("get_client_by_phone", "get_customer_by_sales",
                     "update_state_by_phone", "get_followup_flags",
                     "set_followup_state", "get_agent_mode", "set_pinned"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_data_access, name))


if __name__ == "__main__":
    unittest.main()
