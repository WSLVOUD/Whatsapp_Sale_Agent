"""Phase 25 · CP7k product tools extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import product_tools, sale_tool  # noqa: E402


class TestProductTools(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(sale_tool.get_controller, product_tools.get_controller)
        self.assertIs(sale_tool.get_LEDs, product_tools.get_LEDs)
        self.assertIs(sale_tool.get_ifp, product_tools.get_ifp)
        self.assertIs(sale_tool.get_LCDs, product_tools.get_LCDs)


if __name__ == "__main__":
    unittest.main()
