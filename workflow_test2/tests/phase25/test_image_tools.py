"""Phase 25 · CP7n image tools extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import image_tools, sale_tool  # noqa: E402


class TestImageTools(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(sale_tool._account_by_instance,
                      image_tools._account_by_instance)
        self.assertIs(sale_tool.send_image_to_customer,
                      image_tools.send_image_to_customer)


if __name__ == "__main__":
    unittest.main()
