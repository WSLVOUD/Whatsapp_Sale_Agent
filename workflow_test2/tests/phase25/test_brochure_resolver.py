"""Phase 25 · brochure resolver contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import brochure_resolver, sale_tool  # noqa: E402


class TestBrochureResolver(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(sale_tool._compact, brochure_resolver._compact)
        self.assertIs(sale_tool.resolve_brochure,
                      brochure_resolver.resolve_brochure)

    def test_known_series(self):
        self.assertTrue(brochure_resolver.resolve_brochure(
            "LED", "TW11-3216", "indoor", "fixed").lower().endswith(".pdf"))
        self.assertEqual(brochure_resolver.resolve_brochure("LCD", "unknown"), "")


if __name__ == "__main__":
    unittest.main()
