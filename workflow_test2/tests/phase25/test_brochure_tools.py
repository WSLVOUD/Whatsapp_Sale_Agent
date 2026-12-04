"""Phase 25 · CP7h brochure tool extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import brochure_tools, sale_tool  # noqa: E402


class TestBrochureTool(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(sale_tool.send_brochure, brochure_tools.send_brochure)


if __name__ == "__main__":
    unittest.main()
