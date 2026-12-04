"""Phase 25 · CP7as outbox API extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, outbox_api  # noqa: E402


class TestOutboxApi(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(executor.impl_agent_outbox_send,
                      outbox_api.impl_agent_outbox_send)


if __name__ == "__main__":
    unittest.main()
