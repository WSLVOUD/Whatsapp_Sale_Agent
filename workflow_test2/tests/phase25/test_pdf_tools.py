"""Phase 25 · CP7i IFP PDF tool extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import pdf_tools, sale_tool  # noqa: E402


class TestPdfTool(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(sale_tool.send_ifp_pdf, pdf_tools.send_ifp_pdf)
        self.assertIs(sale_tool._resolve_ifp_pdf, pdf_tools._resolve_ifp_pdf)


if __name__ == "__main__":
    unittest.main()
