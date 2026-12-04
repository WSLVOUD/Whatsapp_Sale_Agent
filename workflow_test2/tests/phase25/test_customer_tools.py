"""Phase 25 · CP7j customer tools extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import customer_tools, sale_tool  # noqa: E402


class TestCustomerTools(unittest.TestCase):
    def test_reexports(self):
        for name in ("get_client_by_phone", "query_customers", "get_card",
                     "update_client_info", "update_client_business_card",
                     "update_client_images_by_phone", "_norm_product_type",
                     "_product_type_matches"):
            self.assertIs(getattr(sale_tool, name), getattr(customer_tools, name))

    def test_product_match(self):
        self.assertTrue(customer_tools._product_type_matches(
            "Film LED", "LED Film Screen"))
        self.assertFalse(customer_tools._product_type_matches("", "LED"))


if __name__ == "__main__":
    unittest.main()
