"""Phase 25 · CP7ad follow agent mode extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_agent_mode, follow_system_service  # noqa: E402


class TestFollowAgentMode(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(follow_system_service.impl_read_agent_mode,
                      follow_agent_mode.impl_read_agent_mode)
        self.assertIs(follow_system_service.impl_write_agent_mode,
                      follow_agent_mode.impl_write_agent_mode)


if __name__ == "__main__":
    unittest.main()
