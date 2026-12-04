"""Phase 25 · CP7p notify tools extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import notify_tools, sale_tool  # noqa: E402


class TestNotifyTools(unittest.TestCase):
    def test_reexports(self):
        for name in ("notify_human", "_latest_customer_message",
                     "ensure_price_alert", "notify_pdf_sent"):
            self.assertIs(getattr(sale_tool, name), getattr(notify_tools, name))


if __name__ == "__main__":
    unittest.main()
