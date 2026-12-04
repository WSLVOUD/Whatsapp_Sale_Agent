"""Phase 25 · CP7t sale action tools extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import sale_actions, sale_tool  # noqa: E402


class TestSaleActions(unittest.TestCase):
    def test_reexports(self):
        for name in ("update_info", "text2img", "hand_off"):
            self.assertIs(getattr(sale_tool, name), getattr(sale_actions, name))


if __name__ == "__main__":
    unittest.main()
