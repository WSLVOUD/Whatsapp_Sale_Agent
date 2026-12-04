"""Phase 25 · CP7ap auto start extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import auto_start, executor  # noqa: E402


class TestAutoStart(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(executor._post_deal_auto_start,
                      auto_start._post_deal_auto_start)


if __name__ == "__main__":
    unittest.main()
