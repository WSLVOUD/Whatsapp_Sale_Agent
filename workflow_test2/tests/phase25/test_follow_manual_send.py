"""Phase 25 · CP7ak manual send extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_manual_send, follow_system_service  # noqa: E402


class TestManualSendExtraction(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(follow_system_service.impl_manual_send,
                      follow_manual_send.impl_manual_send)


if __name__ == "__main__":
    unittest.main()
