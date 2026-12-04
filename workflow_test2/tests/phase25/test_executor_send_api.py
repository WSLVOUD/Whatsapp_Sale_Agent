"""Phase 25 · CP7aq executor send API extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, send_api  # noqa: E402


class TestSendApi(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(executor.impl_unified_send, send_api.impl_unified_send)
        self.assertIs(executor.impl_should_send, send_api.impl_should_send)


if __name__ == "__main__":
    unittest.main()
