"""Phase 25 · CP7ao executor lifecycle extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, lifecycle  # noqa: E402


class TestLifecycle(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(executor._record_first_contact,
                      lifecycle._record_first_contact)
        self.assertIs(executor._infer_bought_from_chat,
                      lifecycle._infer_bought_from_chat)


if __name__ == "__main__":
    unittest.main()
