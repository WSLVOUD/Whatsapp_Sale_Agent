"""Phase 25 · CP7o research tool extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import research_tools, sale_tool  # noqa: E402


class TestResearchTool(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(sale_tool.search_company, research_tools.search_company)


if __name__ == "__main__":
    unittest.main()
