"""Phase 25 · CP7m alert tools extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import alert_tools, sale_tool  # noqa: E402


class TestAlertTools(unittest.TestCase):
    def test_reexports(self):
        for name in ("create_ai_alert", "get_ai_alerts", "resolve_ai_alert"):
            self.assertIs(getattr(sale_tool, name), getattr(alert_tools, name))


if __name__ == "__main__":
    unittest.main()
